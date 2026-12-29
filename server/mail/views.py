"""Email API for the CRM screen, plus the public open/click/unsubscribe links."""
import base64
from datetime import datetime
from email.utils import parseaddr

from django.db.models import Count, Q
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import render as page
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core import access
from core.models import Record, User
from . import aifollow, engine, providers, render
from .models import PRESETS, Campaign, Enrollment, MailAccount, MailSettings, Message, Snippet, Suppression, Template

FOLDERS = ["inbox", "starred", "snoozed", "review", "draft", "scheduled", "outbox", "sent", "archive", "trash", "failed"]


def can_write(u):
    return u.role != User.Role.VIEWER or u.is_superuser


def deny(msg="You don't have permission to do that.", code=403):
    return Response({"detail": msg}, status=code)


def ts(d):
    return d.isoformat() if d else None


def when(v):
    if not v:
        return None
    d = parse_datetime(v) if isinstance(v, str) else None
    if d and timezone.is_naive(d):
        d = timezone.make_aware(d)
    return d


# ---------- accounts ----------
def granted_q(u):
    """Shared mailboxes given to this person, directly or through a team."""
    return Q(share_users=u) | Q(share_teams__members=u) | Q(share_teams__managers=u)


def mailbox_accounts(u):
    """Mailboxes whose mail this person may read: their own, ones shared with them, and (admins) ones shared with everyone."""
    q = Q(user=u) | granted_q(u)
    if u.is_admin_role:
        q |= Q(shared=True)
    return MailAccount.objects.filter(pk__in=MailAccount.objects.filter(q).values("pk"))


def sendable_accounts(u):
    return MailAccount.objects.filter(pk__in=MailAccount.objects.filter(Q(user=u) | Q(shared=True) | granted_q(u)).values("pk"))


def account_json(a, u):
    return {"id": a.id, "provider": a.provider, "label": a.label, "email": a.email, "from_name": a.from_name, "reply_to": a.reply_to,
            "shared": a.shared, "mine": a.user_id == u.id, "owner": a.user.display_name, "username": a.username,
            "share_users": [str(i) for i in a.share_users.values_list("id", flat=True)],
            "share_teams": [t.id for t in a.share_teams.all()], "share_team_names": [t.name for t in a.share_teams.all()],
            "granted": a.user_id != u.id and not a.shared,
            "smtp_host": a.smtp_host, "smtp_port": a.smtp_port, "smtp_security": a.smtp_security, "imap_host": a.imap_host,
            "imap_port": a.imap_port, "sent_folder": a.sent_folder, "sync_enabled": a.sync_enabled, "tls_skip_verify": a.tls_skip_verify, "smtp_username": a.smtp_username, "has_smtp_secret": bool(a.smtp_secret_enc),
            "mailgun_domain": a.mailgun_domain, "mailgun_region": a.mailgun_region, "has_secret": bool(a.secret_enc),
            "signature": a.signature, "daily_limit": a.daily_limit, "last_sync": ts(a.last_sync), "last_error": a.last_error,
            "can_receive": a.can_receive, "sent_today": engine.sent_today(a)}


ACCOUNT_FIELDS = ["provider", "label", "email", "from_name", "reply_to", "username", "smtp_host", "smtp_port", "smtp_security", "imap_host",
                  "imap_port", "sent_folder", "sync_enabled", "tls_skip_verify", "smtp_username", "mailgun_domain", "mailgun_region", "signature", "daily_limit"]


def apply_account(a, d, u):
    prov = d.get("provider") or a.provider or "gmail"
    if prov not in PRESETS:
        raise ValueError("Unknown provider")
    for f in ACCOUNT_FIELDS:
        if f in d:
            setattr(a, f, d[f])
    if not a.pk and prov in ("gmail", "microsoft"):
        for k, v in PRESETS[prov].items():
            if k != "label" and k not in d:
                setattr(a, k, v)
    if d.get("secret"):
        a.secret = d["secret"].replace(" ", "") if prov in ("gmail",) else d["secret"]
    if "smtp_secret" in d:
        if d["smtp_secret"]:
            a.smtp_secret = d["smtp_secret"]
        elif d.get("clear_smtp_secret"):
            a.smtp_secret_enc = ""
    if "shared" in d and u.is_admin_role:

        a.shared = bool(d["shared"])
    a.email = (a.email or "").strip().lower()
    if "@" not in a.email:
        raise ValueError("Enter the email address.")
    if prov == "mailgun":
        if not a.mailgun_domain:
            a.mailgun_domain = a.email.split("@")[-1]
        a.sync_enabled = False
    elif not a.smtp_host:
        raise ValueError("Enter the outgoing (SMTP) server.")
    a.daily_limit = max(1, min(int(a.daily_limit or 400), 100000))


@api_view(["GET"])
def meta(request):
    u = request.user
    accts = sendable_accounts(u).select_related("user").order_by("-user_id", "id")
    readable = set(mailbox_accounts(u).values_list("id", flat=True))
    counts = {}
    for a in readable:
        counts[a] = Message.objects.filter(account_id=a, folder="inbox", read=False, snoozed_until__isnull=True).count()
    ms = MailSettings.get()
    return Response({"presets": PRESETS, "accounts": [{**account_json(a, u), "readable": a.id in readable} for a in accts],
                     "unread": counts, "settings": {"company": ms.company, "mailing_address": ms.mailing_address, "footer_html": ms.footer_html},
                     "canBlast": u.is_manager_role, "canWrite": can_write(u), "isAdmin": u.is_admin_role,
                     "public_url": render.public_url(), "now": ts(timezone.now()),
                     "review": Message.objects.filter(aifollow.review_q(u)).count(), "ai_approvals": approvals_count(u)})


def approvals_count(u):
    from .aiviews import approvals_count as n
    return n(u)


@api_view(["POST"])
def accounts(request):
    u = request.user
    if not can_write(u):
        return deny()
    a = MailAccount(user=u)
    try:
        apply_account(a, request.data, u)
    except ValueError as e:
        return deny(str(e), 400)
    a.save()
    apply_grants(a, request.data, u)
    return Response(account_json(a, u))


def apply_grants(a, d, u):
    """Owners and Admins choose who else can read and send from a shared mailbox."""
    if not u.is_admin_role:
        return
    from core.models import Team
    if "share_users" in d:
        a.share_users.set(User.objects.filter(pk__in=[int(i) for i in d.get("share_users") or [] if str(i).isdigit()]).exclude(pk=a.user_id))
    if "share_teams" in d:
        a.share_teams.set(Team.objects.filter(pk__in=[int(i) for i in d.get("share_teams") or [] if str(i).isdigit()]))


def is_shared_box(a):
    return a.shared or a.share_users.exists() or a.share_teams.exists()


@api_view(["PUT", "DELETE"])
def account(request, aid):
    u = request.user
    a = MailAccount.objects.filter(pk=aid).first()
    if not a or not (a.user_id == u.id or (is_shared_box(a) and u.is_admin_role)):
        return deny("Not found", 404)
    if request.method == "DELETE":
        a.delete()
        return Response({"ok": True})
    try:
        apply_account(a, request.data, u)
    except ValueError as e:
        return deny(str(e), 400)
    a.save()
    apply_grants(a, request.data, u)
    return Response(account_json(a, u))


@api_view(["POST"])
def account_test(request, aid):
    u = request.user
    a = MailAccount.objects.filter(pk=aid).first()
    if not a or not (a.user_id == u.id or (is_shared_box(a) and u.is_admin_role)):
        return deny("Not found", 404)
    try:
        return Response({"ok": True, "message": providers.test(a)})
    except providers.MailError as e:
        return Response({"ok": False, "message": str(e)})


@api_view(["POST"])
def account_sync(request, aid):
    a = mailbox_accounts(request.user).filter(pk=aid).first()
    if not a:
        return deny("Not found", 404)
    n = engine.sync_account(a)
    return Response({"ok": not a.last_error, "new": n, "message": a.last_error or f"{n} new message{'s' if n != 1 else ''}"})


@api_view(["PUT"])
def mail_settings(request):
    if not request.user.is_admin_role:
        return deny("Only admins can change team email settings.")
    ms = MailSettings.get()
    for f in ("company", "mailing_address", "footer_html"):
        if f in request.data:
            setattr(ms, f, request.data[f] or "")
    ms.save()
    return Response({"ok": True})


# ---------- messages & threads ----------
def msg_json(m, full=False):
    d = {"id": m.id, "account": m.account_id, "lead_id": m.lead_id, "direction": m.direction, "folder": m.folder,
         "from": m.from_addr, "to": m.to, "cc": m.cc, "subject": m.subject, "snippet": m.snippet, "date": ts(m.date or m.scheduled_at or m.created_at),
         "scheduled_at": ts(m.scheduled_at), "read": m.read, "starred": m.starred, "snoozed_until": ts(m.snoozed_until),
         "opens": m.opens, "clicks": m.clicks, "first_open_at": ts(m.first_open_at), "error": m.error, "thread": m.thread_key,
         "attachments": m.attachments, "files": [pub_file(f) for f in m.files or []],
         "campaign": m.campaign.name if m.campaign_id else "", "user": m.user_id, "ai_call": m.ai_call, "ai_state": m.ai_state}
    if full:
        d.update({"html": m.html, "text": m.text, "bcc": m.bcc, "message_id": m.message_id})
    return d


MAX_FILE = 20 * 1024 * 1024


def pub_file(f):
    return {k: f.get(k) for k in ("name", "path", "size", "type")}


def clean_files(files):
    """Keep only attachment entries that point at files we stored."""
    out = []
    for f in files or []:
        if isinstance(f, dict) and providers.file_path(f):
            out.append(pub_file(f))
    return out[:20]


def save_upload(fh):
    import os
    import uuid
    from django.conf import settings
    name = os.path.basename(fh.name or "file")[:150] or "file"
    sub = uuid.uuid4().hex
    folder = os.path.join(settings.MAIL_FILES_DIR, sub)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "wb") as out:
        for chunk in fh.chunks():
            out.write(chunk)
    return {"name": name, "path": f"{sub}/{name}", "size": fh.size, "type": fh.content_type or "application/octet-stream"}


@api_view(["POST"])
def upload_file(request):
    """Upload an attachment (Compose or a template). Returns {name,path,size,type} to send back with the email."""
    if not can_write(request.user):
        return deny()
    fh = request.FILES.get("file")
    if not fh:
        return deny("Pick a file.", 400)
    if fh.size > MAX_FILE:
        return deny("Files can be up to 20 MB.", 400)
    return Response(save_upload(fh))


@api_view(["GET"])
def download_file(request, path):
    """Open an attachment of a template or of mail this person can read."""
    from django.http import FileResponse
    f = {"path": path}
    p = providers.file_path(f)
    u = request.user
    ok = p and (Template.objects.filter(Q(shared=True) | Q(owner=u), files__contains=[{"path": path}]).exists()
                or readable_messages(u).filter(files__contains=[{"path": path}]).exists())
    if not ok:
        return deny("Not found", 404)
    return FileResponse(open(p, "rb"), as_attachment=True, filename=path.split("/")[-1])


def readable_messages(u):
    """Mail from this person's mailboxes, plus mail on leads they can see."""
    leads = access.visible_lead_ids(u)
    return Message.objects.filter(Q(account__in=mailbox_accounts(u)) | Q(lead_id__in=leads, lead_id__gt="") | Q(user=u, folder__in=["draft", "scheduled", "outbox", "failed"])
                                  | aifollow.review_q(u))


def folder_q(folder):
    now = timezone.now()
    awake = Q(snoozed_until__isnull=True) | Q(snoozed_until__lte=now)
    return {
        "inbox": Q(folder="inbox") & awake,
        "starred": Q(starred=True) & ~Q(folder="trash"),
        "snoozed": Q(snoozed_until__gt=now),
        "draft": Q(folder="draft"), "scheduled": Q(folder="scheduled"), "outbox": Q(folder="outbox"),
        "sent": Q(folder="sent"), "archive": Q(folder="archive"), "trash": Q(folder="trash"), "failed": Q(folder="failed"),
        "review": Q(folder="review"),
    }.get(folder, Q(folder="inbox"))


@api_view(["GET"])
def threads(request):
    u = request.user
    folder = request.GET.get("folder", "inbox")
    acct = request.GET.get("account", "all")
    q = (request.GET.get("q") or "").strip()
    qs = Message.objects.filter(account__in=mailbox_accounts(u)) if folder not in ("draft", "scheduled", "outbox", "failed", "review") \
        else Message.objects.filter(aifollow.review_q(u)) if folder == "review" \
        else Message.objects.filter(Q(user=u) | Q(account__in=mailbox_accounts(u)))
    if acct != "all" and str(acct).isdigit():
        qs = qs.filter(account_id=int(acct))
    qs = qs.filter(folder_q(folder))
    if q:
        qs = qs.filter(Q(subject__icontains=q) | Q(from_addr__icontains=q) | Q(text__icontains=q) | Q(to__icontains=q))
    if request.GET.get("unread") == "1":
        qs = qs.filter(read=False)
    rows = list(qs.select_related("campaign").order_by("-date", "-id")[:1500])
    seen, out = {}, []
    for m in rows:
        k = m.thread_key or f"m{m.id}"
        if k in seen:
            t = seen[k]
            t["count"] += 1
            t["unread"] = t["unread"] or not m.read
            t["starred"] = t["starred"] or m.starred
            t["lead_id"] = t["lead_id"] or m.lead_id
            continue
        t = {**msg_json(m), "key": k, "count": 1, "unread": not m.read}
        seen[k] = t
        out.append(t)
    try:
        start = max(0, int(request.GET.get("offset", 0)))
    except ValueError:
        start = 0
    return Response({"threads": out[start:start + 100], "total": len(out)})


def thread_messages(u, key):
    qs = readable_messages(u)
    if key.startswith("m") and key[1:].isdigit():
        return qs.filter(pk=int(key[1:]))
    return qs.filter(thread_key=key)


@api_view(["GET", "PATCH"])
def thread(request):
    u = request.user
    key = request.GET.get("key") or (request.data.get("key") if request.method == "PATCH" else None)
    if not key:
        return HttpResponseBadRequest("key")
    qs = thread_messages(u, key).select_related("campaign")
    if request.method == "PATCH":
        mine = qs.filter(account__in=mailbox_accounts(u))
        return Response({"ok": True, "updated": patch_messages(mine, request.data)})
    msgs = list(qs.order_by("date", "id"))
    unread = [m.id for m in msgs if not m.read and m.account_id in set(mailbox_accounts(u).values_list("id", flat=True))]
    if unread:
        Message.objects.filter(pk__in=unread).update(read=True)
    return Response([msg_json(m, full=True) for m in msgs])


def patch_messages(qs, d):
    upd = {}
    if "read" in d:
        upd["read"] = bool(d["read"])
    if "starred" in d:
        upd["starred"] = bool(d["starred"])
    if d.get("folder") in ("inbox", "archive", "trash"):
        upd["folder"] = d["folder"]
    if "snoozed_until" in d:
        upd["snoozed_until"] = when(d["snoozed_until"])
    if "lead_id" in d:
        upd["lead_id"] = d["lead_id"] or ""
    n = qs.update(**upd) if upd else 0
    if "lead_id" in d:
        for m in qs:
            engine.log_activity(m, "Sent" if m.direction == "out" else "Received")
    return n


@api_view(["GET", "PATCH", "DELETE"])
def message(request, mid):
    u = request.user
    m = readable_messages(u).filter(pk=mid).first()
    if not m:
        return deny("Not found", 404)
    own = m.user_id == u.id or m.account_id in set(mailbox_accounts(u).values_list("id", flat=True)) \
        or (m.folder == "review" and Message.objects.filter(aifollow.review_q(u), pk=m.pk).exists())
    if request.method == "GET":
        return Response(msg_json(m, full=True))
    if not own:
        return deny()
    if request.method == "PATCH":
        patch_messages(Message.objects.filter(pk=m.pk), request.data)
        m.refresh_from_db()
        return Response(msg_json(m, full=True))
    if m.folder in ("draft", "scheduled", "outbox", "failed", "trash", "review"):
        Record.objects.filter(collection="activities", rid=f"em{m.id}").delete()
        m.delete()
    else:
        m.folder = "trash"
        m.save(update_fields=["folder"])
    return Response({"ok": True})


@api_view(["GET"])
def lead_mail(request, lead_id):
    if lead_id not in access.visible_lead_ids(request.user):
        return deny("Not found", 404)
    ms = Message.objects.filter(lead_id=lead_id).exclude(folder="trash").select_related("campaign").order_by("-date", "-id")[:200]
    return Response([msg_json(m) for m in ms])


@api_view(["POST"])
def send(request):
    """Send now, schedule, or save a draft. Body: {account, to, cc, bcc, subject, html, lead_id, reply_to (message id),
    schedule_at, draft_id, draft (bool), track (bool), template_id}"""
    u = request.user
    if not can_write(u):
        return deny()
    d = request.data
    acct = sendable_accounts(u).filter(pk=d.get("account")).first() if d.get("account") else \
        sendable_accounts(u).filter(user=u).order_by("id").first()
    if not acct:
        return deny("Connect an email account first (Email → Accounts).", 400)
    to, cc, bcc = providers.addr_list(d.get("to")), providers.addr_list(d.get("cc")), providers.addr_list(d.get("bcc"))
    is_draft = bool(d.get("draft"))
    if not is_draft and not (to or cc or bcc):
        return deny("Add at least one recipient.", 400)
    m = None
    if d.get("draft_id"):
        m = Message.objects.filter(pk=d["draft_id"], user=u, folder__in=["draft", "scheduled", "failed"]).first() \
            or Message.objects.filter(aifollow.review_q(u), pk=d["draft_id"]).first()
    m = m or Message(user=u, direction="out")
    m.account, m.to, m.cc, m.bcc = acct, to, cc, bcc
    m.from_addr = f"{acct.from_name} <{acct.email}>" if acct.from_name else acct.email
    m.track = bool(d.get("track", True))
    lead_id = d.get("lead_id") or ""
    if lead_id and lead_id not in access.visible_lead_ids(u):
        lead_id = ""
    if not lead_id:
        idx = engine.email_index()
        lead_id = next((idx[e] for e in providers.bare(to + cc) if e in idx), "")
    m.lead_id = lead_id
    lead = engine.lead_data(lead_id) if lead_id else None
    contact = None
    if lead:
        want = set(providers.bare(to))
        contact = next((c for c in lead.get("contacts") or [] if (c.get("email") or "").lower() in want), None)
    ctx = render.build_ctx(lead=lead, contact=contact or {"email": (providers.bare(to) or [""])[0]}, sender=u, account=acct, token=m.token)
    files = clean_files(d.get("files"))
    if "files" not in d and d.get("template_id"):  # older screens: send the template's attachments
        t = Template.objects.filter(pk=d["template_id"]).filter(Q(shared=True) | Q(owner=u)).first()
        files = list(t.files or []) if t else []
    m.files = files
    m.subject = render.merge(d.get("subject") or "", ctx, html=False)[:500]
    m.html = render.merge(d.get("html") or "", ctx)
    m.text = render.html_to_text(m.html)
    m.snippet = render.snippet(m.text)
    orig = readable_messages(u).filter(pk=d.get("reply_to")).first() if d.get("reply_to") else None
    if orig:
        m.in_reply_to = orig.message_id
        m.references = " ".join(x for x in [orig.references, orig.message_id] if x)
        m.thread_key = orig.thread_key
        m.lead_id = m.lead_id or orig.lead_id
    sched = when(d.get("schedule_at"))
    if is_draft:
        m.folder, m.date, m.scheduled_at = ("review" if m.folder == "review" else "draft"), timezone.now(), None
        m.save()
        return Response(msg_json(m, full=True))
    if sched and sched > timezone.now():
        m.folder, m.scheduled_at, m.date, m.error, m.tries = "scheduled", sched, sched, "", 0
        m.save()
        return Response({**msg_json(m), "status": "scheduled"})
    m.folder, m.scheduled_at, m.tries = "outbox", timezone.now(), 0
    m.save()
    ok = engine.deliver(m)
    m.refresh_from_db()
    if not ok and m.folder != "failed":
        return Response({**msg_json(m), "status": "queued", "detail": m.error})
    if not ok:
        return deny(m.error or "Couldn't send.", 400)
    return Response({**msg_json(m), "status": "sent"})


@api_view(["POST"])
def preview(request):
    """Fill in merge fields for a lead so people can see the real email."""
    u = request.user
    lead_id = request.data.get("lead_id") or ""
    lead = engine.lead_data(lead_id) if lead_id and lead_id in access.visible_lead_ids(u) else None
    if not lead:
        lead = {"name": "Acme Towing", "contacts": [{"name": "Jamie Rivera", "email": "jamie@example.com", "title": "Owner"}], "custom": {}}
    contact = (lead.get("contacts") or [{}])[0]
    acct = sendable_accounts(u).filter(pk=request.data.get("account")).first() or sendable_accounts(u).filter(user=u).first()
    ctx = render.build_ctx(lead=lead, contact=contact, sender=u, account=acct, token="preview")
    raw = request.data.get("html") or ""
    html = render.merge(raw, ctx)
    sig, foot = render.snippets_for({"sig_id": request.data.get("sig_id"), "footer_id": request.data.get("footer_id")}, ctx)
    if request.data.get("signature"):
        html = render.add_signature(html, raw, acct, sig)
    if request.data.get("bulk"):
        html = render.with_footer(html, "preview", raw, foot, render.uses_own_address(raw, foot))
    return Response({"subject": render.merge(request.data.get("subject") or "", ctx, html=False), "html": html})


# ---------- signatures (one per sending address) ----------
def sig_json(a, u):
    return {"id": a.id, "email": a.email, "label": a.label, "from_name": a.from_name, "provider": a.provider,
            "owner": a.user.display_name, "owner_id": str(a.user_id), "mine": a.user_id == u.id, "signature": a.signature}


@api_view(["GET"])
def signatures(request):
    """Everyone sees their own addresses; Owners and Admins see every user's, to set up signatures for the team."""
    u = request.user
    qs = MailAccount.objects.select_related("user")
    if not u.is_admin_role:
        qs = qs.filter(user=u)
    return Response([sig_json(a, u) for a in qs.order_by("user__first_name", "user__username", "email")])


@api_view(["PUT"])
def signature(request, aid):
    u = request.user
    a = MailAccount.objects.select_related("user").filter(pk=aid).first()
    if not a or not (a.user_id == u.id or u.is_admin_role):
        return deny("Not found", 404)
    if not can_write(u):
        return deny()
    a.signature = str(request.data.get("signature") or "")[:20000]
    a.save(update_fields=["signature"])
    return Response(sig_json(a, u))


# ---------- saved signatures & footers (picked per email, or inserted while editing) ----------
def snip_json(n, u):
    return {"id": n.id, "kind": n.kind, "name": n.name, "html": n.html, "shared": n.shared, "mine": n.owner_id == u.id,
            "owner": n.owner.display_name if n.owner else "", "created_at": ts(n.created_at), "updated_at": ts(n.updated_at),
            "can_edit": n.owner_id == u.id or u.is_admin_role}


def save_snip(n, d):
    if "kind" in d and d["kind"] in ("signature", "footer"):
        n.kind = d["kind"]
    if "name" in d:
        n.name = str(d["name"] or "")
    if "html" in d:
        n.html = str(d["html"] or "")[:50000]
    if "shared" in d:
        n.shared = bool(d["shared"])
    n.name = (n.name.strip() or ("Untitled footer" if n.kind == "footer" else "Untitled signature"))[:150]
    n.save()


@api_view(["GET", "POST"])
def snippets(request):
    """Team snippets plus your own."""
    u = request.user
    if request.method == "GET":
        qs = Snippet.objects.filter(Q(shared=True) | Q(owner=u)).select_related("owner").order_by("kind", "name", "id")
        return Response([snip_json(n, u) for n in qs])
    if not can_write(u):
        return deny()
    n = Snippet(owner=u)
    save_snip(n, request.data)
    return Response(snip_json(n, u))


@api_view(["PUT", "DELETE"])
def snippet(request, sid):
    u = request.user
    n = Snippet.objects.filter(pk=sid).filter(Q(shared=True) | Q(owner=u)).select_related("owner").first()
    if not n:
        return deny("Not found", 404)
    if not can_write(u) or not (n.owner_id == u.id or u.is_admin_role):
        return deny("Only the person who made this, or an admin, can change it.")
    if request.method == "DELETE":
        n.delete()
        return Response({"ok": True})
    save_snip(n, request.data)
    return Response(snip_json(n, u))


# ---------- templates ----------
def tpl_json(t, u):
    return {"id": t.id, "name": t.name, "category": t.category, "subject": t.subject, "html": t.html, "design": t.design,
            "shared": t.shared, "mine": t.owner_id == u.id, "files": [pub_file(f) for f in t.files or []], "from_close": bool(t.close_id), "owner": t.owner.display_name if t.owner else "",
            "created_at": ts(t.created_at), "updated_at": ts(t.updated_at), "can_edit": t.owner_id == u.id or u.is_admin_role}


@api_view(["GET", "POST"])
def templates(request):
    u = request.user
    if request.method == "GET":
        qs = Template.objects.filter(Q(shared=True) | Q(owner=u)).select_related("owner").order_by("-created_at", "-id")
        return Response([tpl_json(t, u) for t in qs])
    if not can_write(u):
        return deny()
    t = Template(owner=u)
    save_tpl(t, request.data)
    return Response(tpl_json(t, u))


def save_tpl(t, d):
    for f in ("name", "category", "subject", "html", "design", "shared"):
        if f in d:
            setattr(t, f, d[f])
    if "files" in d:
        t.files = clean_files(d["files"])
    t.name = (t.name or "Untitled template")[:150]
    t.design = t.design if isinstance(t.design, dict) else {}
    t.save()


@api_view(["PUT", "DELETE"])
def template(request, tid):
    u = request.user
    t = Template.objects.filter(pk=tid).filter(Q(shared=True) | Q(owner=u)).first()
    if not t:
        return deny("Not found", 404)
    if not (t.owner_id == u.id or u.is_admin_role):
        return deny("Only the person who made this template, or an admin, can change it.")
    if request.method == "DELETE":
        t.delete()
        return Response({"ok": True})
    save_tpl(t, request.data)
    return Response(tpl_json(t, u))


# ---------- campaigns ----------
def next_send(c):
    """Who starting this campaign emails. A blast that isn't sending: the whole list, people who replied included.
    Otherwise the people it hasn't
    reached yet, or, once it has reached everyone, the whole list again. People who replied, bounced, unsubscribed or were removed are never in it. Returns (enrollments, resend)."""
    e = Enrollment.objects.filter(campaign=c)
    left = e.filter(status="active") | e.filter(status="stopped", note=engine.STOP_NOTE)
    if c.kind == "blast" and c.status not in ("running", "scheduled", "paused"):
        # A blast that isn't sending right now goes to the whole list every time it's started, people added since
        # the last send included, and people who replied: the same lists get blasted again and again. Only bounces,
        # unsubscribes (and the do-not-email list) and people removed by hand stay out.
        return left | e.filter(status__in=["done", "replied"]), True
    if left.exists():
        return left, False
    return e.filter(status="done"), True


def camp_stats(c):
    e = Enrollment.objects.filter(campaign=c)
    nxt, _ = next_send(c)
    will_get = nxt.exclude(email__in=Suppression.objects.values("email")).count()
    msgs = Message.objects.filter(campaign=c)
    sent = msgs.filter(folder__in=["sent", "archive", "inbox"]).count()
    st = {s: 0 for s, _ in Enrollment.STATUSES}
    for s in e.values_list("status", flat=True):
        st[s] = st.get(s, 0) + 1
    opened = msgs.filter(opens__gt=0).values("enrollment").distinct().count()
    clicked = msgs.filter(clicks__gt=0).values("enrollment").distinct().count()
    last = msgs.filter(sent_at__isnull=False).order_by("-sent_at").values_list("sent_at", flat=True).first()
    return {"recipients": e.count(), "will_get": will_get, "sent": sent, "last_sent": ts(last), "queued": msgs.filter(folder__in=["outbox", "scheduled"]).count(),
            "failed": msgs.filter(folder="failed").count(), "opened": opened, "clicked": clicked, **st}


def camp_json(c, u, stats=True):
    d = {"id": c.id, "name": c.name, "kind": c.kind, "status": c.status, "owner": c.owner.display_name if c.owner else "",
         "mine": c.owner_id == u.id, "account": c.account_id, "steps": c.steps, "audience": c.audience, "start_at": ts(c.start_at),
         "stop_at": ts(c.stop_at), "send_mode": c.send_mode, "per_hour": c.per_hour, "send_days": c.send_days, "send_from_hour": c.send_from_hour, "send_to_hour": c.send_to_hour,
         "stop_on_reply": c.stop_on_reply, "track_opens": c.track_opens, "track_clicks": c.track_clicks,
         "created_at": ts(c.created_at), "can_edit": c.owner_id == u.id or u.is_admin_role}
    if stats:
        d["stats"] = camp_stats(c)
    return d


def save_camp(c, d, u):
    for f in ("name", "kind", "steps", "audience", "per_hour", "send_days", "send_from_hour", "send_to_hour", "stop_on_reply", "track_opens", "track_clicks"):
        if f in d:
            setattr(c, f, d[f])
    if c.kind not in ("blast", "drip"):
        c.kind = "blast"
    if "account" in d:
        a = sendable_accounts(u).filter(pk=d["account"]).first() if d["account"] else None
        c.account = a
    if "start_at" in d:
        c.start_at = when(d["start_at"])
    if "stop_at" in d:
        c.stop_at = when(d["stop_at"])
    if "send_mode" in d:
        c.send_mode = d["send_mode"]
    # Only blasts can go out once, right away; a drip always runs on its schedule.
    if c.send_mode not in ("now", "schedule") or c.kind != "blast":
        c.send_mode = "schedule"
    c.name = (c.name or "Untitled campaign")[:150]
    c.steps = [s for s in (c.steps or []) if isinstance(s, dict)][:30]
    if c.kind == "blast":
        c.steps = c.steps[:1]
    c.per_hour = max(1, min(int(c.per_hour or 100), 5000))
    c.send_from_hour = max(0, min(int(c.send_from_hour or 0), 23))
    c.send_to_hour = max(c.send_from_hour + 1, min(int(c.send_to_hour or 24), 24))
    c.save()


@api_view(["GET", "POST"])
def campaigns(request):
    u = request.user
    if request.method == "GET":
        return Response([camp_json(c, u) for c in Campaign.objects.select_related("owner").order_by("-created_at")])
    if not can_write(u):
        return deny()
    if request.data.get("kind") == "blast" and not u.is_manager_role:
        return deny("Only managers and admins can send blasts.")
    c = Campaign(owner=u)
    save_camp(c, request.data, u)
    return Response(camp_json(c, u))


@api_view(["GET", "PUT", "DELETE"])
def campaign(request, cid):
    u = request.user
    c = Campaign.objects.filter(pk=cid).first()
    if not c:
        return deny("Not found", 404)
    if request.method == "GET":
        recips = Enrollment.objects.filter(campaign=c).order_by("-id")[:1000]
        last = {}
        for m in Message.objects.filter(campaign=c).order_by("created_at"):
            last[m.enrollment_id] = m
        rows = [{"id": e.id, "lead_id": e.lead_id, "email": e.email, "name": e.name, "status": e.status, "step": e.step,
                 "next_at": ts(e.next_at), "note": e.note, "opens": getattr(last.get(e.id), "opens", 0),
                 "clicks": getattr(last.get(e.id), "clicks", 0)} for e in recips]
        return Response({**camp_json(c, u), "recipients": rows, "senders": engine.sender_breakdown(c), "group_counts": group_counts(c)})
    if not (c.owner_id == u.id or u.is_admin_role):
        return deny("Only the person who made this campaign, or an admin, can change it.")
    if request.method == "DELETE":
        if c.status == "running":
            return deny("Pause or cancel the campaign before deleting it.", 400)
        Message.objects.filter(campaign=c, folder__in=["outbox", "scheduled"]).delete()
        c.delete()
        return Response({"ok": True})
    if request.data.get("kind") == "blast" and not u.is_manager_role:
        return deny("Only managers and admins can send blasts.")
    save_camp(c, request.data, u)
    return Response(camp_json(c, u))


def group_counts(c):
    """Per Lead Group (by name): people in the campaign now, and how many of them have already been sent an email."""
    out = {}
    for row in Enrollment.objects.filter(campaign=c).exclude(source="").values("source").annotate(n=Count("id")):
        out[row["source"]] = {"people": row["n"], "sent": 0}
    sent = (Message.objects.filter(campaign=c, folder="sent", enrollment__isnull=False).exclude(enrollment__source="")
            .values("enrollment__source").annotate(n=Count("enrollment", distinct=True)))
    for row in sent:
        out.setdefault(row["enrollment__source"], {"people": 0, "sent": 0})["sent"] = row["n"]
    return out


def remove_group(c, gid, name):
    """Take a Lead Group out of a campaign. People from it who were never sent anything leave the campaign;
    anyone already emailed stays (their send history is kept) but gets nothing more. Queued emails are dropped."""
    aud = c.audience if isinstance(c.audience, dict) else {}
    groups = [g for g in aud.get("groups") or [] if isinstance(g, dict)]
    g = next((g for g in groups if gid and g.get("id") == gid), None) or next((g for g in groups if g.get("name") == name), None)
    name = (g or {}).get("name") or name
    if not name:
        return None
    people = Enrollment.objects.filter(campaign=c, source=name)
    Message.objects.filter(campaign=c, enrollment__in=people, folder__in=["outbox", "scheduled"]).delete()
    emailed = set(Message.objects.filter(campaign=c, enrollment__in=people).exclude(folder__in=["outbox", "scheduled", "draft"])
                  .values_list("enrollment_id", flat=True))
    emailed |= set(people.filter(status__in=["done", "replied", "unsubscribed", "bounced"]).values_list("pk", flat=True))
    kept = people.filter(pk__in=emailed)
    stopped = kept.filter(status="active").update(status="stopped", note="Lead Group removed", next_at=None)
    removed, _ = people.exclude(pk__in=emailed).delete()
    if g:
        groups.remove(g)
        aud["groups"] = groups
        c.audience = aud
        c.save(update_fields=["audience"])
    return {"removed": removed, "kept": len(emailed), "stopped": stopped, "group": name}


def note_source(c, src, added, allc):
    """Remember which Lead Group recipients were added from: one entry per group, counts added up."""
    aud = c.audience if isinstance(c.audience, dict) else {}
    groups = [g for g in aud.get("groups") or [] if isinstance(g, dict)]
    gid, name = str(src.get("id") or "")[:80], str(src.get("name") or "Leads")[:150]
    g = next((g for g in groups if gid and g.get("id") == gid or not gid and g.get("name") == name), None)
    if not g:
        g = {"id": gid, "name": name, "added": 0}
        groups.append(g)
    g["name"], g["added"], g["at"] = name, int(g.get("added") or 0) + added, ts(timezone.now())
    g["all_contacts"] = bool(allc)
    aud["groups"] = groups[-50:]
    c.audience = aud
    c.save(update_fields=["audience"])


# ---------- send history ----------
BLAST_GAP = 7200  # seconds: sent emails this far apart are separate sends of a blast


def history_rows(c):
    """Every email of the campaign with its recipient, and the send it belongs to:
    drips: "s<n>" = email n of the series; blasts: "b<first message id>" = a run of sending (a new run starts after a
    2-hour gap); not sent yet: "queued"; couldn't send: "failed"."""
    enr = {e.id: e for e in Enrollment.objects.filter(campaign=c)}
    msgs = list(Message.objects.filter(campaign=c, enrollment__isnull=False).order_by("id")
                .values("id", "enrollment_id", "sent_at", "folder", "opens", "clicks", "from_addr", "error"))
    nth = {}
    rows = []
    for m in msgs:
        e = enr.get(m["enrollment_id"])
        if not e:
            continue
        step = nth.get(e.id, 0)
        nth[e.id] = step + 1
        rows.append({**m, "e": e, "step": step})
    sent = sorted((r for r in rows if r["sent_at"]), key=lambda r: r["sent_at"])
    run, last = None, None
    for r in sent:
        if c.kind == "drip":
            r["key"] = f"s{r['step'] + 1}"
        else:
            if run is None or (r["sent_at"] - last).total_seconds() > BLAST_GAP:
                run = f"b{r['id']}"
            r["key"], last = run, r["sent_at"]
    for r in rows:
        if not r["sent_at"]:
            r["key"] = "failed" if r["folder"] == "failed" else "queued"
    return rows


def send_summary(key, rs, kind):
    st = [r["e"].status for r in rs]
    groups = {}
    for r in rs:
        g = r["e"].source or ""
        groups[g] = groups.get(g, 0) + 1
    times = [r["sent_at"] for r in rs if r["sent_at"]]
    label = {"queued": "Waiting to send", "failed": "Couldn't send"}.get(key) or (f"Email {key[1:]}" if kind == "drip" else "")
    return {"key": key, "label": label, "start": ts(min(times)) if times else None, "end": ts(max(times)) if times else None,
            "count": len(rs), "opened": sum(1 for r in rs if r["opens"]), "clicked": sum(1 for r in rs if r["clicks"]),
            "replied": st.count("replied"), "bounced": st.count("bounced"), "unsubscribed": st.count("unsubscribed"),
            "from": sorted({r["from_addr"] for r in rs if r["from_addr"]}),
            "groups": sorted(([{"name": k, "count": v} for k, v in groups.items()]), key=lambda g: (g["name"] == "", -g["count"]))}


@api_view(["GET"])
def campaign_history(request, cid):
    """Sends of a blast or drip (who it went to, which Lead Groups, when), or with ?send=<key> the people in one send."""
    u = request.user
    c = Campaign.objects.select_related("owner").filter(pk=cid).first()
    if not c:
        return deny("Not found", 404)
    rows = history_rows(c)
    key = request.GET.get("send")
    if key:
        return Response({"people": [{"lead_id": r["e"].lead_id, "name": r["e"].name, "email": r["e"].email, "group": r["e"].source,
                                     "sent_at": ts(r["sent_at"]), "opens": r["opens"], "clicks": r["clicks"], "status": r["e"].status,
                                     "note": r["e"].note or r["error"][:200], "from": r["from_addr"]}
                                    for r in sorted((r for r in rows if r["key"] == key), key=lambda r: (r["sent_at"] is None, r["sent_at"] or 0, r["id"]))]})
    by = {}
    for r in rows:
        by.setdefault(r["key"], []).append(r)
    sends = [send_summary(k, rs, c.kind) for k, rs in by.items()]
    order = {"queued": 0, "failed": 1}
    if c.kind == "drip":
        sends.sort(key=lambda s: (order.get(s["key"], 2), int(s["key"][1:]) if s["key"][1:].isdigit() else 0))
    else:
        sends = [s for s in sends if s["key"] in order] + sorted([s for s in sends if s["key"] not in order], key=lambda s: s["start"], reverse=True)
    return Response({**camp_json(c, u), "sends": sends})


@api_view(["POST"])
def campaign_enroll(request, cid):
    """Add leads: {lead_ids: [...], all_contacts: bool, source: {id, name}}. source is the Lead Group they came from;
    it's kept on the campaign (audience.groups) so people can see who the campaign goes to."""
    u = request.user
    c = Campaign.objects.filter(pk=cid).first()
    if not c or not (c.owner_id == u.id or u.is_admin_role):
        return deny("Not found", 404)
    src = request.data.get("source") if isinstance(request.data.get("source"), dict) else None
    added, skipped, nomail = enroll_leads(c, u, request.data.get("lead_ids") or [], bool(request.data.get("all_contacts")), src)
    return Response({"added": added, "skipped": skipped, "no_email": nomail, "stats": camp_stats(c)})


def enroll_leads(c, u, lead_ids, allc, src=None):
    """Add these leads (the ones this person can see) to a campaign. Returns (added, skipped, without an email)."""
    vis = access.visible_lead_ids(u)
    ids = [x for x in lead_ids if x in vis]
    items, nomail = [], 0
    for r in Record.objects.filter(collection="leads", rid__in=ids):
        cs = [x for x in (r.data or {}).get("contacts") or [] if (x.get("email") or "").strip()]
        if not cs:
            nomail += 1
            continue
        for ct in cs if allc else cs[:1]:
            items.append({"lead_id": r.rid, "email": ct["email"], "name": ct.get("name") or "", "contact": ct})
    later = c.send_mode == "schedule" and c.start_at and c.start_at > timezone.now()
    for it in items:
        it["source"] = str((src or {}).get("name") or "")
    added, skipped = engine.enroll(c, items, start=c.start_at if later else timezone.now())
    if src and added:
        note_source(c, src, added, allc)
    return added, skipped, nomail


@api_view(["POST"])
def campaign_action(request, cid):
    u = request.user
    c = Campaign.objects.filter(pk=cid).first()
    if not c or not (c.owner_id == u.id or u.is_admin_role):
        return deny("Not found", 404)
    act = request.data.get("action")
    if act == "start":
        if not c.steps or not any((s.get("html") or s.get("template_id")) for s in c.steps):
            return deny("Add the email content first.", 400)
        if not Enrollment.objects.filter(campaign=c).exists():
            return deny("Add recipients first.", 400)
        if c.kind == "blast" and not u.is_manager_role:
            return deny("Only managers and admins can send blasts.")
        if not MailSettings.get().mailing_address:
            return deny("Add your mailing address in Email → Settings first. The law requires it on bulk email (CAN-SPAM and CASL).", 400)
        if not c.account_id and not MailAccount.objects.filter(user=c.owner).exists():
            return deny("Pick an account to send from.", 400)
        now = timezone.now()
        # Starting a blast sends it to the whole list again (the same lists get emailed many times), and so does
        # starting a drip that already went to everyone. A drip still partway through just carries on. People who replied, bounced,
        # unsubscribed or were removed stay out.
        nxt, resend = next_send(c)
        if not nxt.exists():
            return deny("Nobody in this campaign can be emailed: they replied, bounced, unsubscribed or were removed.", 400)
        if resend:
            nxt.update(status="active", step=0, note="", next_at=now)
        if c.send_mode == "now":
            # Send once, right away: ignore start, stop, days, hours and the hourly cap.
            c.status = "running"
            Enrollment.objects.filter(campaign=c, status="stopped", note=engine.STOP_NOTE).update(status="active", note="")
            Enrollment.objects.filter(campaign=c, status="active").update(next_at=now)
        else:
            if c.stop_at and c.stop_at <= now:
                return deny("The stop date has already passed. Change or clear it first.", 400)
            if c.stop_at and c.start_at and c.stop_at <= c.start_at:
                return deny("The stop date must be after the start.", 400)
            # Restarting a campaign that ended at its old stop date picks up the people it never reached.
            Enrollment.objects.filter(campaign=c, status="stopped", note=engine.STOP_NOTE).update(status="active", note="", next_at=now)
            c.status = "scheduled" if c.start_at and c.start_at > now else "running"
            if c.status == "running":
                Enrollment.objects.filter(campaign=c, status="active", next_at__lt=now).update(next_at=now)
    elif act == "pause" and c.status in ("running", "scheduled"):
        c.status = "paused"
    elif act == "resume" and c.status == "paused":
        if engine.past_stop(c):
            return deny("The stop date has passed. Change or clear it, then start the campaign again.", 400)
        c.status = "running"
    elif act == "cancel":
        c.status = "cancelled"
        Enrollment.objects.filter(campaign=c, status="active").update(status="stopped", note="Campaign cancelled")
        Message.objects.filter(campaign=c, folder__in=["outbox", "scheduled"]).delete()
    elif act == "remove":
        Enrollment.objects.filter(campaign=c, pk__in=request.data.get("ids") or []).update(status="stopped", note="Removed", next_at=None)
    elif act == "removegroup":  # {group: id, name}: take a whole Lead Group out (see remove_group)
        r = remove_group(c, str(request.data.get("group") or ""), str(request.data.get("name") or ""))
        if r is None:
            return deny("That Lead Group isn't in this campaign.", 400)
        return Response({**camp_json(c, u), **r})
    else:
        return deny("Can't do that now.", 400)
    c.save(update_fields=["status"])
    return Response(camp_json(c, u))


# ---------- do-not-email list ----------
@api_view(["GET", "POST", "DELETE"])
def suppressions(request):
    u = request.user
    if request.method == "GET":
        return Response([{"email": s.email, "reason": s.reason, "at": ts(s.created_at)} for s in Suppression.objects.order_by("-created_at")[:2000]])
    if not u.is_manager_role:
        return deny("Only managers and admins can change the do-not-email list.")
    emails = [e.strip().lower() for e in (request.data.get("emails") or []) if "@" in (e or "")]
    if request.method == "POST":
        for e in emails:
            Suppression.objects.get_or_create(email=e, defaults={"reason": "manual"})
            Enrollment.objects.filter(email=e, status="active").update(status="unsubscribed", note="Added to do-not-email list")
    else:
        Suppression.objects.filter(email__in=emails).delete()
    return Response({"ok": True})


# ---------- public links (no sign-in) ----------
PIXEL = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")


def track_open(request, token):
    m = Message.objects.filter(token=token).first()
    if m:
        Message.objects.filter(pk=m.pk).update(opens=m.opens + 1, first_open_at=m.first_open_at or timezone.now())
        engine.mark_opened(m.pk)
    return HttpResponse(PIXEL, content_type="image/gif", headers={"Cache-Control": "no-store, max-age=0"})


def track_click(request, token):
    url = request.GET.get("u", "")
    if not url.startswith(("http://", "https://")) or render.sign(str(token), url) != request.GET.get("s"):
        return HttpResponseBadRequest("Bad link")
    m = Message.objects.filter(token=token).first()
    if m:
        Message.objects.filter(pk=m.pk).update(clicks=m.clicks + 1, opens=max(m.opens, 1), first_open_at=m.first_open_at or timezone.now())
        engine.mark_opened(m.pk)
    return HttpResponseRedirect(url)


@csrf_exempt
def unsubscribe(request, token):
    m = Message.objects.filter(token=token).first()
    email = (providers.bare(m.to) or [""])[0] if m else ""
    done = False
    if request.method == "POST" and email:
        Suppression.objects.get_or_create(email=email, defaults={"reason": "unsubscribe", "note": m.campaign.name if m.campaign_id else ""})
        Enrollment.objects.filter(email=email, status__in=["active"]).update(status="unsubscribed", note="Unsubscribed", next_at=None)
        if m.enrollment_id:
            Enrollment.objects.filter(pk=m.enrollment_id).update(status="unsubscribed", note="Unsubscribed", next_at=None)
        done = True
    ms = MailSettings.get()
    return page(request, "mail/unsubscribe.html", {"email": email, "done": done, "company": ms.company or "us", "valid": bool(m)})


@api_view(["GET", "POST"])
def review(request):
    """Emails to Review. GET: how many are waiting. POST {action: approve|discard, ids: [..] or all: true}."""
    u = request.user
    qs = Message.objects.filter(aifollow.review_q(u))
    if request.method == "GET":
        return Response({"count": qs.count(), "writing": qs.filter(ai_state__in=["writing", "busy"]).count()})
    if not can_write(u):
        return deny()
    d = request.data
    if not d.get("all"):
        qs = qs.filter(pk__in=[int(i) for i in d.get("ids") or [] if str(i).isdigit()])
    if d.get("action") == "approve":
        n = aifollow.approve(qs)
        return Response({"ok": True, "count": n})
    if d.get("action") == "discard":
        n = qs.update(folder="trash")
        return Response({"ok": True, "count": n})
    return deny("Unknown action.", 400)
