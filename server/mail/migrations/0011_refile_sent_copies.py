"""Move mail we sent out of Inbox.

Sync used to file a message as sent only when its From matched the mailbox address exactly,
so mail pulled from the Sent folder with another From (an alias, a shared sender), and copies
of mail we sent from another mailbox or through Mailgun (mg.example.com), landed in Inbox as received mail.
"""
from email.utils import parseaddr

from django.db import migrations


def refile(apps, schema_editor):
    MailAccount = apps.get_model("mail", "MailAccount")
    Message = apps.get_model("mail", "Message")
    Record = apps.get_model("core", "Record")
    accounts = {a.pk: a for a in MailAccount.objects.all()}
    own = {x.strip().lower() for a in accounts.values() for x in (a.email, a.smtp_username) if x and "@" in x}
    # Sending domains: Mailgun domains (mg.example.com), Mailgun SMTP logins, and subdomains of our mailbox domains.
    domains = {a.mailgun_domain.strip().lower() for a in accounts.values() if a.mailgun_domain}
    domains |= {a.smtp_username.strip().lower().split("@")[1] for a in accounts.values()
                if a.smtp_username and "@" in a.smtp_username and "mailgun" in (a.smtp_host or "").lower()}
    bases = {a.email.strip().lower().split("@")[1] for a in accounts.values() if a.email and "@" in a.email}

    def ours(frm):
        dom = frm.split("@")[-1] if "@" in frm else ""
        return frm in own or (bool(dom) and (dom in domains or any(dom.endswith("." + b) for b in bases)))
    fixed = []
    for m in Message.objects.filter(direction="in", folder__in=["inbox", "archive"], account__isnull=False).only(
            "id", "account_id", "from_addr", "to", "cc", "imap_folder", "folder"):
        a = accounts.get(m.account_id)
        if not a:
            continue
        me = {x.strip().lower() for x in (a.email, a.smtp_username) if x and "@" in x}
        frm = parseaddr(m.from_addr or "")[1].lower()
        named = {parseaddr(x)[1].lower() for x in list(m.to or []) + list(m.cc or [])}
        from_sent = bool(a.sent_folder) and m.imap_folder == a.sent_folder
        if from_sent or frm in me or (ours(frm) and not (named & me)):
            fixed.append(m.id)
    for i in range(0, len(fixed), 500):
        chunk = fixed[i:i + 500]
        Message.objects.filter(id__in=chunk, folder="inbox").update(folder="sent")
        Message.objects.filter(id__in=chunk).update(direction="out", read=True)
        for r in Record.objects.filter(collection="activities", rid__in=[f"em{x}" for x in chunk]):
            if (r.data or {}).get("outcome") == "Received":
                r.data = {**r.data, "outcome": "Sent"}
                r.save(update_fields=["data"])


class Migration(migrations.Migration):

    dependencies = [
        ("mail", "0010_enrollment_source"),
        ("core", "0005_record_updated_index"),
    ]

    operations = [migrations.RunPython(refile, migrations.RunPython.noop)]
