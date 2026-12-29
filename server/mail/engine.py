"""The email engine: sends what's due, runs drips and blasts, and pulls in new mail.

Run by `python manage.py mail_worker` (the `worker` service in docker-compose)."""
import logging
import re
import time
from datetime import timedelta
from email.utils import parseaddr

from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

from core.models import Record, User
from . import providers, render
from .models import Campaign, Enrollment, MailAccount, Message, Suppression

log = logging.getLogger("mail")
DNC_STAGE_TYPES = {"dnc"}


# ---------- leads ----------
def lead_data(lead_id):
    r = Record.objects.filter(collection="leads", rid=lead_id).first()
    return r.data if r else None


def email_index():
    """email address -> lead id, for linking mail to leads."""
    idx = {}
    for rid, data in Record.objects.filter(collection="leads").values_list("rid", "data"):
        for c in (data or {}).get("contacts") or []:
            e = (c.get("email") or "").strip().lower()
            if e and e not in idx:
                idx[e] = rid
        e = ((data or {}).get("email") or "").strip().lower()
        if e and e not in idx:
            idx[e] = rid
    return idx


def is_dnc(lead):
    if not lead:
        return False
    from core.models import Config
    cfg = Config.objects.filter(key="main").first()
    stages = ((cfg.data if cfg else {}) or {}).get("stages") or []
    t = {s.get("k"): s.get("t") for s in stages}
    st = lead.get("stage") or ""
    return st == "dnc" or t.get(st) in DNC_STAGE_TYPES


def log_activity(msg, outcome):
    if not msg.lead_id:
        return
    at = int((msg.date or timezone.now()).timestamp() * 1000)
    text = (msg.subject or "(no subject)") + (("\n" + msg.snippet[:160]) if msg.snippet else "")
    Record.objects.update_or_create(
        collection="activities", rid=f"em{msg.id}",
        defaults={"lead_id": msg.lead_id, "data": {"leadId": msg.lead_id, "type": "email", "text": text, "outcome": outcome,
                                                     "by": str(msg.user_id or ""), "at": at, "emailId": msg.id,
                                                     "campaign": msg.campaign.name if msg.campaign_id else ""}})
    if msg.direction == "out":
        r = Record.objects.filter(collection="leads", rid=msg.lead_id).first()
        if r:
            r.data = {**(r.data or {}), "lastContact": at, "updatedAt": int(time.time() * 1000)}
            r.save(update_fields=["data", "updated_at"])


def mark_opened(msg_id, when=None):
    """Put the open time on the email's timeline entry, so the lead shows when its email was last opened."""
    rec = Record.objects.filter(collection="activities", rid=f"em{msg_id}").first()
    if not rec:
        return
    at = int((when or timezone.now()).timestamp() * 1000)
    data = rec.data or {}
    if (data.get("openedAt") or 0) >= at:
        return
    rec.data = {**data, "openedAt": at, "firstOpenedAt": data.get("firstOpenedAt") or at}
    rec.save(update_fields=["data", "updated_at"])


# ---------- threads ----------
def thread_for(account, message_id, in_reply_to, references):
    ids = [x for x in re.findall(r"<[^>]+>", f"{references} {in_reply_to}")]
    if ids:
        hit = Message.objects.filter(message_id__in=ids).exclude(thread_key="").order_by("date").values_list("thread_key", flat=True).first()
        if hit:
            return hit
        return ids[0]
    return message_id or f"t{time.time_ns()}"


# ---------- sending ----------
def sent_today(account):
    return Message.objects.filter(account=account, direction="out", sent_at__gte=timezone.now() - timedelta(hours=24)).count()


def deliver(msg):
    """Send one Message now. Updates it and returns True on success."""
    acct = msg.account
    if not acct:
        msg.folder, msg.error = "failed", "No email account to send from."
        msg.save(update_fields=["folder", "error"])
        return False
    if sent_today(acct) >= acct.daily_limit:
        msg.error = f"Daily limit of {acct.daily_limit} reached for {acct.email}; will retry later."
        msg.scheduled_at = timezone.now() + timedelta(minutes=30)
        msg.folder = "scheduled" if msg.folder == "scheduled" else "outbox"
        msg.save(update_fields=["error", "scheduled_at", "folder"])
        return False
    headers = {}
    if msg.campaign_id:
        u = render.unsubscribe_url(msg.token)
        headers = {"List-Unsubscribe": f"<{u}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
    html = render.wrap(msg.html)
    if msg.track and msg.direction == "out":
        camp = msg.campaign
        html = render.add_tracking(html, msg.token, opens=not camp or camp.track_opens, clicks=not camp or camp.track_clicks)
    try:
        mid = providers.send(acct, to=msg.to, cc=msg.cc, bcc=msg.bcc, subject=msg.subject, html=html,
                             text=msg.text or render.html_to_text(msg.html), in_reply_to=msg.in_reply_to,
                             references=msg.references, headers=headers, message_id=msg.message_id or None, files=msg.files or None)
    except providers.MailError as e:
        msg.tries += 1
        msg.error = str(e)
        if msg.tries >= 3:
            msg.folder = "failed"
            if msg.enrollment_id:
                Enrollment.objects.filter(pk=msg.enrollment_id).update(status="failed", note=str(e)[:300])
        else:
            msg.scheduled_at = timezone.now() + timedelta(minutes=5 * msg.tries)
        msg.save(update_fields=["tries", "error", "folder", "scheduled_at"])
        return False
    now = timezone.now()
    msg.message_id = mid
    msg.thread_key = msg.thread_key or thread_for(acct, mid, msg.in_reply_to, msg.references)
    msg.folder, msg.sent_at, msg.date, msg.error = "sent", now, now, ""
    msg.save()
    log_activity(msg, f"Sent · {msg.campaign.name}" if msg.campaign_id else "Sent")
    return True


def process_outbox(limit=200):
    now = timezone.now()
    due = Message.objects.filter(folder__in=["scheduled", "outbox"], scheduled_at__lte=now).select_related("account", "campaign")[:limit]
    n = 0
    for msg in due:
        if msg.campaign_id and end_if_stopped(msg.campaign, now):
            continue  # its stop date passed: the campaign's queued mail was just dropped
        with transaction.atomic():
            claimed = Message.objects.filter(pk=msg.pk, folder__in=["scheduled", "outbox"]).update(folder="outbox", scheduled_at=now + timedelta(minutes=10))
        if not claimed:
            continue
        msg.folder = "outbox"
        n += deliver(msg)
    return n


# ---------- campaigns ----------
def pick_account(campaign, lead):
    if campaign.account_id:
        return campaign.account
    owner = str((lead or {}).get("owner") or "")
    for uid in [owner, str(campaign.owner_id or "")]:
        if uid.isdigit():
            a = MailAccount.objects.filter(user_id=int(uid)).exclude(provider="mailgun").order_by("id").first() \
                or MailAccount.objects.filter(user_id=int(uid)).order_by("id").first()
            if a:
                return a
    return None


def sender_breakdown(campaign):
    """For "each lead owner's own mailbox": how many of the campaign's recipients go out from each address.
    Mirrors pick_account. Returns [{email, count}], with email None for leads whose owner has no mailbox."""
    from collections import Counter
    lead_ids = list(Enrollment.objects.filter(campaign=campaign).exclude(lead_id="").values_list("lead_id", flat=True))
    owners = {rid: str((d or {}).get("owner") or "") for rid, d in
              Record.objects.filter(collection="leads", rid__in=lead_ids).values_list("rid", "data")}
    per_owner = Counter(owners.get(lid) or None for lid in lead_ids)
    per_owner[None] += Enrollment.objects.filter(campaign=campaign, lead_id="").count()
    cache, out = {}, Counter()
    for owner_id, n in per_owner.items():
        if not n:
            continue
        if owner_id not in cache:
            cache[owner_id] = pick_account(campaign, {"owner": owner_id or ""})
        a = cache[owner_id]
        out[a.email if a else None] += n
    return [{"email": e, "count": n} for e, n in out.most_common()]


def in_window(campaign, when):
    local = timezone.localtime(when)
    days = campaign.send_days or []
    ok_day = not days or local.weekday() in days
    ok_hour = campaign.send_from_hour <= local.hour < (campaign.send_to_hour or 24)
    return ok_day and ok_hour


def next_window(campaign, when):
    t = timezone.localtime(when).replace(minute=0, second=0, microsecond=0)
    for _ in range(24 * 8):
        t += timedelta(hours=1)
        if in_window(campaign, t):
            return t
    return when + timedelta(hours=1)


def step_delay(step):
    return timedelta(days=float(step.get("wait_days") or 0), hours=float(step.get("wait_hours") or 0))


def render_step(campaign, step, enr, lead, account, token):
    from .models import Template
    subject, html, files = step.get("subject") or "", step.get("html") or "", []
    if step.get("template_id"):
        t = Template.objects.filter(pk=step["template_id"]).first()
        if t:
            subject, html, files = subject or t.subject, html or t.html, t.files or []
    ctx = render.build_ctx(lead=lead, contact=enr.contact or {"name": enr.name, "email": enr.email},
                           sender=account.user if account else None, account=account, token=token)
    merged = render.merge(html, ctx)
    sig, foot = render.snippets_for(step, ctx)
    if step.get("signature"):  # signature on this email: a saved one, or the sending address's own
        merged = render.add_signature(merged, html, account, sig)
    body = render.with_footer(merged, token, html, foot, render.uses_own_address(step, html, foot))
    return render.merge(subject, ctx, html=False), body, files


def queue_step(campaign, enr):
    lead = lead_data(enr.lead_id)
    email = enr.email.lower()
    if Suppression.objects.filter(email__iexact=email).exists():
        enr.status, enr.note = "unsubscribed", "On the do-not-email list"
        enr.save(update_fields=["status", "note"])
        return False
    if lead is None or is_dnc(lead):
        enr.status, enr.note = "skipped", "Lead deleted" if lead is None else "Lead is Do not contact"
        enr.save(update_fields=["status", "note"])
        return False
    steps = campaign.steps or []
    if enr.step >= len(steps):
        enr.status = "done"
        enr.save(update_fields=["status"])
        return False
    acct = pick_account(campaign, lead)
    if not acct:
        enr.status, enr.note = "failed", "No email account connected for the sender"
        enr.save(update_fields=["status", "note"])
        return False
    step = steps[enr.step]
    msg = Message(account=acct, user=acct.user, lead_id=enr.lead_id, campaign=campaign, enrollment=enr, direction="out",
                  folder="outbox", from_addr=acct.email, to=[enr.email], track=True, scheduled_at=timezone.now())
    subject, html, msg.files = render_step(campaign, step, enr, lead, acct, msg.token)
    # Follow-ups go in the same thread as the first email, like a person replying to themselves.
    prev = Message.objects.filter(enrollment=enr, folder="sent").order_by("sent_at").first()
    if prev and enr.step > 0 and step.get("same_thread", True):  # step 0 again is a resend: a new email of its own
        msg.in_reply_to, msg.references, msg.thread_key = prev.message_id, prev.message_id, prev.thread_key
        if not (step.get("subject") or "").strip() and enr.step > 0:
            subject = prev.subject if prev.subject.lower().startswith("re:") else "Re: " + prev.subject
    msg.subject, msg.html = subject, html
    msg.text = render.html_to_text(html)
    msg.snippet = render.snippet(msg.text)
    msg.save()
    enr.step += 1
    if enr.step < len(steps):
        enr.next_at = timezone.now() + step_delay(steps[enr.step])
    else:
        enr.status, enr.next_at = "done", None
    enr.save(update_fields=["step", "next_at", "status"])
    return True


STOP_NOTE = "Stop date passed"


def past_stop(campaign, now=None):
    """A scheduled campaign whose stop date has passed. "Send once now" ignores the stop date."""
    return campaign.send_mode != "now" and bool(campaign.stop_at) and campaign.stop_at <= (now or timezone.now())


def end_if_stopped(campaign, now=None):
    """Past its stop date: drop what's still queued, stop everyone left and mark the campaign ended. True if it ended."""
    if campaign.status not in ("running", "scheduled", "paused", "ended") or not past_stop(campaign, now):
        return False
    queued = Message.objects.filter(campaign=campaign, folder__in=["outbox", "scheduled"])
    # People whose email was queued but never went out didn't get it: they're stopped too, not finished.
    unsent = [e for e in queued.values_list("enrollment_id", flat=True) if e]
    queued.delete()
    Enrollment.objects.filter(campaign=campaign, pk__in=unsent).update(status="active", step=models.F("step") - 1)
    Enrollment.objects.filter(campaign=campaign, status="active").update(status="stopped", note=STOP_NOTE, next_at=None)
    if campaign.status != "ended":
        campaign.status = "ended"
        campaign.save(update_fields=["status"])
    return True


def process_campaigns():
    now = timezone.now()
    for c in Campaign.objects.filter(status__in=["running", "scheduled", "paused"], send_mode="schedule", stop_at__lte=now):
        end_if_stopped(c, now)
    Campaign.objects.filter(status="scheduled", start_at__lte=now).update(status="running")
    for c in Campaign.objects.filter(status="running"):
        if c.send_mode == "now":
            # One-time send: everyone now, no days, hours or hourly cap. Mailbox daily limits still apply when sending.
            for enr in Enrollment.objects.filter(campaign=c, status="active", next_at__lte=now).order_by("next_at", "id"):
                queue_step(c, enr)
        else:
            if not in_window(c, now):
                continue
            hour_ago = now - timedelta(hours=1)
            used = Message.objects.filter(campaign=c, created_at__gte=hour_ago).count()
            room = max(0, c.per_hour - used)
            if room:
                for enr in Enrollment.objects.filter(campaign=c, status="active", next_at__lte=now).order_by("next_at", "id")[:room]:
                    queue_step(c, enr)
        if not Enrollment.objects.filter(campaign=c, status="active").exists() and \
                not Message.objects.filter(campaign=c, folder__in=["outbox", "scheduled"]).exists():
            c.status = "done"
            c.save(update_fields=["status"])


def enroll(campaign, items, start=None):
    """items: [{lead_id, email, name, contact}]. Returns (added, skipped)."""
    added = skipped = 0
    start = start or campaign.start_at or timezone.now()
    first = step_delay((campaign.steps or [{}])[0]) if campaign.kind == "drip" else timedelta(0)
    supp = set(Suppression.objects.values_list("email", flat=True))
    for it in items:
        email = (it.get("email") or "").strip().lower()
        if not email or "@" not in email or email in supp:
            skipped += 1
            continue
        _, made = Enrollment.objects.get_or_create(campaign=campaign, email=email, defaults={
            "lead_id": it.get("lead_id") or "", "name": it.get("name") or "", "contact": it.get("contact") or {},
            "source": (it.get("source") or "")[:150], "next_at": start + first})
        added += made
        skipped += not made
    return added, skipped


# ---------- receiving ----------
BOUNCE_FROM = re.compile(r"mailer-daemon|postmaster", re.I)
BOUNCE_SUBJ = re.compile(r"undeliver|delivery status|returned mail|failure notice|delivery has failed|not delivered", re.I)


def handle_bounce(parsed):
    body = parsed["text"] or render.html_to_text(parsed["html"])
    for email in set(re.findall(r"[\w.+'-]+@[\w-]+\.[\w.-]+", body)):
        email = email.lower().strip(".")
        hits = Enrollment.objects.filter(email=email, status__in=["active", "done"])
        if hits.exists():
            hits.update(status="bounced", note="Bounced")
            Suppression.objects.get_or_create(email=email, defaults={"reason": "bounce"})


def own_addresses():
    """Every address and sending domain the team sends from: mailbox addresses, separate sending logins,
    Mailgun sending domains (mg.example.com), and subdomains of our mailbox domains."""
    addrs, domains, bases = set(), set(), set()
    for email, login, host, mg in MailAccount.objects.values_list("email", "smtp_username", "smtp_host", "mailgun_domain"):
        for a in (email, login):
            if a and "@" in a:
                addrs.add(a.strip().lower())
        if mg:
            domains.add(mg.strip().lower())
        if login and "@" in login and "mailgun" in (host or "").lower():
            domains.add(login.strip().lower().split("@")[1])
        if email and "@" in email:
            bases.add(email.strip().lower().split("@")[1])
    return addrs, domains, bases


def _ours(frm, own):
    addrs, domains, bases = own
    if frm in addrs:
        return True
    dom = frm.split("@")[-1] if "@" in frm else ""
    return bool(dom) and (dom in domains or any(dom.endswith("." + b) for b in bases))


def is_outbound(account, folder_kind, frm, to, cc, own=None):
    """Mail we sent: anything in the Sent folder, anything from this mailbox, and copies of mail
    we sent from another mailbox or a sending domain such as Mailgun (Bcc, group or alias copies)
    where this mailbox isn't a named recipient."""
    me = {a.strip().lower() for a in (account.email, account.smtp_username) if a and "@" in a}
    frm = (frm or "").strip().lower()
    if folder_kind == "sent" or frm in me:
        return True
    if _ours(frm, own if own is not None else own_addresses()):
        named = {parseaddr(x)[1].lower() for x in list(to or []) + list(cc or [])}
        return not (named & me)
    return False


def store(account, folder_kind, imap_folder, uid, p, flags, idx, own=None):
    if p["message_id"] and Message.objects.filter(account=account, message_id=p["message_id"]).exists():
        return None
    frm = parseaddr(p["from"])[1].lower()
    out = is_outbound(account, folder_kind, frm, p["to"], p["cc"], own)
    others = [parseaddr(x)[1].lower() for x in ([p["from"]] + p["to"] + p["cc"])]
    lead_id = next((idx[e] for e in others if e in idx and e != account.email.lower()), "")
    text = p["text"] or render.html_to_text(p["html"])
    m = Message.objects.create(
        account=account, user=account.user, lead_id=lead_id, direction="out" if out else "in",
        folder="sent" if out else "inbox", message_id=p["message_id"], in_reply_to=p["in_reply_to"], references=p["references"],
        thread_key=thread_for(account, p["message_id"], p["in_reply_to"], p["references"]),
        from_addr=p["from"], to=p["to"], cc=p["cc"], subject=p["subject"][:500], html=p["html"], text=text,
        snippet=render.snippet(text), attachments=p["files"], date=p["date"] or timezone.now(),
        read=out or "\\Seen" in flags, imap_folder=imap_folder, imap_uid=str(uid), track=False)
    if not out:
        if BOUNCE_FROM.search(frm) and BOUNCE_SUBJ.search(p["subject"]):
            handle_bounce(p)
        # A reply to a campaign email stops that person's drip.
        ids = re.findall(r"<[^>]+>", f'{p["in_reply_to"]} {p["references"]}')
        if ids:
            for orig in Message.objects.filter(message_id__in=ids, enrollment__isnull=False).select_related("enrollment", "campaign"):
                enr = orig.enrollment
                if enr.status in ("active", "done") and (orig.campaign.stop_on_reply if orig.campaign_id else True):
                    enr.status, enr.next_at, enr.note = "replied", None, "Replied"
                    enr.save(update_fields=["status", "next_at", "note"])
                if not m.lead_id:
                    m.lead_id = orig.lead_id
                    m.save(update_fields=["lead_id"])
    log_activity(m, "Received" if not out else "Sent")
    return m


def sync_account(account):
    if not account.can_receive or not account.secret:
        return 0
    idx = email_index()
    own = own_addresses()
    state = dict(account.sync_state or {})
    n = 0
    folders = [("inbox", "INBOX")]
    if account.sent_folder:
        folders.append(("sent", account.sent_folder))
    try:
        for kind, name in folders:
            items, state[name] = providers.fetch_new(account, name, state.get(name) or {})
            for uid, p, flags in items:
                if store(account, kind, name, uid, p, flags, idx, own):
                    n += 1
        account.last_error = ""
    except Exception as e:
        account.last_error = providers.friendly(e)
        log.warning("sync %s: %s", account.email, account.last_error)
    account.sync_state, account.last_sync = state, timezone.now()
    account.save(update_fields=["sync_state", "last_sync", "last_error"])
    return n


def sync_due(every_seconds=120):
    cutoff = timezone.now() - timedelta(seconds=every_seconds)
    n = 0
    for a in MailAccount.objects.filter(sync_enabled=True).exclude(provider="mailgun").filter(Q(last_sync__isnull=True) | Q(last_sync__lte=cutoff)):
        n += sync_account(a)
    return n


def unsnooze():
    Message.objects.filter(snoozed_until__isnull=False, snoozed_until__lte=timezone.now()).update(snoozed_until=None, read=False)


def tick(sync_every=120):
    from .models import MailSettings
    MailSettings.objects.filter(pk=MailSettings.get().pk).update(worker_seen=timezone.now())
    process_campaigns()
    try:
        from . import aifollow
        aifollow.process()
    except Exception:
        log.exception("AI follow-up emails failed")
    try:
        from . import aiwriter
        aiwriter.tick()  # auto plans: write the next email and send it for review
    except Exception:
        log.exception("AI writer plans failed")
    try:
        from cal import sync as cal_sync
        cal_sync.tick()  # calendar sync, appointment reminders
    except Exception:
        log.exception("calendar pass failed")
    sent = process_outbox()
    unsnooze()
    got = sync_due(sync_every)
    return sent, got
