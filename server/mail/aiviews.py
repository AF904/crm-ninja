"""API for the AI email writer (Email > AI writer): settings and keys, the library, web lookups, writing,
review and approval, and auto plans. The writing itself is in aiwriter.py."""
import logging
import os
import uuid

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.models import User
from . import aiwriter as W
from .models import (IMAGE_SERVICES, KEY_SERVICES, TEXT_SERVICES, WEB_SERVICES, AIDraft, AutoPlan, Campaign, Enrollment,
                     LibraryItem, MailAccount, MailSettings, Template, WriterSettings)
from .views import can_write, deny, enroll_leads, sendable_accounts, ts, when

log = logging.getLogger("mail")
IMG_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
MAX_IMG = 8 * 1024 * 1024


def fail(e):
    return deny(str(e), 400)


def ids_of(v, limit=50):
    return [int(x) for x in (v or []) if str(x).isdigit()][:limit]


# ---------- settings ----------
def mask(key):
    return "••••" + (key[-4:] if len(key) >= 12 else "") if key else ""


def settings_json(ws, u):
    checks = ws.key_checks or {}
    return {"text_service": ws.text_service, "text_model": ws.text_model, "default_models": W.DEFAULT_MODELS,
            "image_service": ws.image_service, "web_service": ws.web_service, "brand_voice": ws.brand_voice, "avoid": ws.avoid,
            "services": {"text": TEXT_SERVICES, "image": IMAGE_SERVICES, "web": WEB_SERVICES},
            "keys": {s: {"has": bool((ws.keys_enc or {}).get(s)), "hint": mask(ws.get_key(s)) if u.is_admin_role else "",
                         "checked_at": (checks.get(s) or {}).get("at"), "error": (checks.get(s) or {}).get("error", "")} for s in KEY_SERVICES},
            "ready": bool(ws.get_key(ws.text_service)) or ws.text_service == "anthropic", "can_edit": u.is_admin_role}


@api_view(["GET", "PUT"])
def writer_settings(request):
    u, ws = request.user, WriterSettings.load()
    if request.method == "PUT":
        if not u.is_admin_role:
            return deny("Only Owners and Admins can change AI writer settings.")
        d = request.data
        for f, choices in (("text_service", TEXT_SERVICES), ("image_service", IMAGE_SERVICES), ("web_service", WEB_SERVICES)):
            if d.get(f) in dict(choices):
                setattr(ws, f, d[f])
        for f, n in (("text_model", 120), ("brand_voice", 8000), ("avoid", 4000)):
            if f in d:
                setattr(ws, f, str(d[f] or "").strip()[:n])
        for s, v in (d.get("keys") or {}).items():  # {service: "new key"} sets it, {service: ""} removes it
            if s in KEY_SERVICES and isinstance(v, str):
                ws.set_key(s, v.strip())
                (ws.key_checks or {}).pop(s, None)
        ws.save()
    return Response(settings_json(ws, u))


@api_view(["POST"])
def writer_test(request, service):
    u, ws = request.user, WriterSettings.load()
    if not u.is_admin_role:
        return deny("Only Owners and Admins can test keys.")
    if service not in KEY_SERVICES:
        return deny("Unknown service", 404)
    err = W.test_key(ws, service)
    checks = dict(ws.key_checks or {})
    checks[service] = {"at": ts(timezone.now()), "error": err}
    ws.key_checks = checks
    ws.save(update_fields=["key_checks"])
    return Response({"ok": not err, "error": err})


# ---------- library ----------
def lib_json(i, u):
    return {"id": i.id, "kind": i.kind, "title": i.title, "text": i.text, "url": W.item_src(i), "uploaded": bool(i.file), "data": i.data,
            "tags": i.tags, "source_url": i.source_url, "credit": i.credit, "shared": i.shared, "mine": i.owner_id == u.id,
            "owner": i.owner.display_name if i.owner else "", "can_edit": i.owner_id == u.id or u.is_admin_role,
            "created_at": ts(i.created_at), "updated_at": ts(i.updated_at)}


def visible_lib(u):
    return LibraryItem.objects.filter(Q(shared=True) | Q(owner=u))


def save_lib(i, d):
    if d.get("kind") in dict(LibraryItem.KINDS) and not i.pk:
        i.kind = d["kind"]
    for f, n in (("title", 200), ("text", 20000), ("tags", 300), ("credit", 300)):
        if f in d:
            setattr(i, f, str(d[f] or "").strip()[:n])
    for f in ("url", "source_url"):
        if f in d:
            v = str(d[f] or "").strip()[:1000]
            setattr(i, f, v if v.startswith("https://") or (f == "source_url" and v.startswith("http://")) else "")
    if "shared" in d:
        i.shared = bool(d["shared"])
    if "data" in d and isinstance(d["data"], dict):
        i.data = {k: str(v)[:1000] for k, v in d["data"].items() if k in ("bg", "card", "color", "link", "banner")}
    if i.kind not in dict(LibraryItem.KINDS):
        raise W.WriterError("Pick what kind of item this is.")
    if i.kind == "image" and not (i.url or i.file):
        raise W.WriterError("Add the image: upload it or paste an https:// address.")
    i.title = i.title or {"image": "Image", "content": "Content", "background": "Color theme", "instruction": "Instructions"}[i.kind]
    i.save()


@api_view(["GET", "POST"])
def library(request):
    u = request.user
    if request.method == "GET":
        qs = visible_lib(u).select_related("owner").order_by("-updated_at", "-id")
        if request.GET.get("kind"):
            qs = qs.filter(kind=request.GET["kind"])
        return Response([lib_json(i, u) for i in qs[:2000]])
    if not can_write(u):
        return deny()
    i = LibraryItem(owner=u)
    fh = request.FILES.get("file")
    try:
        if fh:
            if not request.data.get("kind"):
                i.kind = "image"
            store_image(i, fh)
        save_lib(i, request.data)
    except W.WriterError as e:
        return fail(e)
    out = lib_json(i, u)
    if fh and str(request.data.get("suggest") or "") in ("1", "true"):  # bulk upload: the AI names and describes it
        try:
            p = os.path.join(settings.MAIL_FILES_DIR, i.file)
            got = W.describe_image(WriterSettings.load(), p, IMG_TYPES[os.path.splitext(p)[1].lower()], fh.name or "")
            for f in ("title", "text", "tags"):
                if got[f]:
                    setattr(i, f, got[f])
            i.save()
            out = {**lib_json(i, u), "ai": True}
        except Exception as e:  # the picture is saved either way; the person fills in what the AI couldn't
            log.warning("describe_image failed for library item %s: %s", i.id, e)
            out["ai_error"] = str(e) if isinstance(e, W.WriterError) else "The AI couldn't look at this picture."
    return Response(out)


def store_image(i, fh):
    ext = os.path.splitext(fh.name or "")[1].lower()
    if ext not in IMG_TYPES or not (fh.content_type or "").startswith("image/"):
        raise W.WriterError("Upload a PNG, JPG, GIF or WebP picture.")
    if fh.size > MAX_IMG:
        raise W.WriterError("Pictures can be up to 8 MB.")
    folder = os.path.join(settings.MAIL_FILES_DIR, "library")
    os.makedirs(folder, exist_ok=True)
    name = f"{uuid.uuid4().hex}{ext}"
    with open(os.path.join(folder, name), "wb") as out:
        for chunk in fh.chunks():
            out.write(chunk)
    i.file, i.url = f"library/{name}", ""
    if not i.title:
        i.title = os.path.splitext(os.path.basename(fh.name))[0][:200]


@api_view(["PUT", "DELETE"])
def library_item(request, iid):
    u = request.user
    i = visible_lib(u).filter(pk=iid).first()
    if not i:
        return deny("Not found", 404)
    if not (i.owner_id == u.id or u.is_admin_role):
        return deny("Only the person who added this, or an admin, can change it.")
    if request.method == "DELETE":
        i.delete()
        return Response({"ok": True})
    try:
        save_lib(i, request.data)
    except W.WriterError as e:
        return fail(e)
    return Response(lib_json(i, u))


def library_image(request, token):
    """Uploaded library pictures, public so they show in sent emails (the address can't be guessed)."""
    i = LibraryItem.objects.filter(token=token).exclude(file="").first()
    if not i:
        raise Http404
    base = os.path.normpath(settings.MAIL_FILES_DIR)
    p = os.path.normpath(os.path.join(base, i.file))
    if not p.startswith(base) or not os.path.isfile(p):
        raise Http404
    r = FileResponse(open(p, "rb"), content_type=IMG_TYPES.get(os.path.splitext(p)[1].lower(), "application/octet-stream"))
    r["Cache-Control"] = "public, max-age=86400"
    r["X-Content-Type-Options"] = "nosniff"
    return r


# ---------- web lookups ----------
@api_view(["GET"])
def images(request):
    ws = WriterSettings.load()
    svc = request.GET.get("service") if request.GET.get("service") in dict(IMAGE_SERVICES) else None
    try:
        return Response({"results": W.search_images(request.GET.get("q", ""), ws, service=svc, n=24), "service": svc or ws.image_service})
    except W.WriterError as e:
        return fail(e)


@api_view(["POST"])
def research(request):
    """{query, urls: [...]} -> {sources: [{title, url, text}], errors}"""
    ws = WriterSettings.load()
    urls = [str(x).strip() for x in request.data.get("urls") or [] if str(x).strip()][:5]
    q = str(request.data.get("query") or "").strip()
    if not q and not urls:
        return deny("Type what to look up, or paste a page link.", 400)
    if q and ws.web_service == "none" and not urls:
        return deny("Web search is off. Turn on Tavily or Brave Search in AI writer > Settings, or paste page links.", 400)
    sources, errors = W.research(ws, query=q, urls=urls)
    return Response({"sources": sources, "errors": errors})


# ---------- drafts ----------
def user_ids(v):
    return {str(x) for x in v or []}


def can_see(d, u):
    return u.is_admin_role or d.owner_id == u.id or str(u.id) in user_ids(d.reviewers)


def draft_json(d, u, full=True):
    out = {"id": d.id, "status": d.status, "topic": d.topic, "prompt": d.prompt, "subject": d.subject, "subjects": d.subjects,
           "preheader": d.preheader, "sources": d.sources, "reviewers": [str(x) for x in d.reviewers or []], "audience": d.audience,
           "account": d.account_id, "plan": {"id": d.plan_id, "name": d.plan.name} if d.plan_id else None, "options": d.options,
           "owner": d.owner.display_name if d.owner else "", "mine": d.owner_id == u.id, "feedback": d.feedback,
           "decided_by": d.decided_by.display_name if d.decided_by else "", "decided_at": ts(d.decided_at), "campaign": d.campaign_id,
           "error": d.error, "created_at": ts(d.created_at), "updated_at": ts(d.updated_at),
           "can_approve": u.is_manager_role and d.status == "proposed" and can_see(d, u)}
    if full:
        out.update(html=d.html, design=d.design)
    return out


def gen_args(d):
    return {"prompt": str(d.get("prompt") or "")[:6000], "topic": str(d.get("topic") or "")[:300], "instruction_ids": ids_of(d.get("instruction_ids")),
            "library_ids": ids_of(d.get("library_ids")), "background_id": (ids_of([d.get("background_id")]) or [None])[0],
            "template_id": (ids_of([d.get("template_id")]) or [None])[0],
            "sources": [s for s in d.get("sources") or [] if isinstance(s, dict)][:8]}


@api_view(["POST"])
def generate(request):
    """Write one email now. Several versions: the screen calls this once per version, at the same time."""
    u = request.user
    if not can_write(u):
        return deny()
    a = gen_args(request.data)
    if not a["prompt"].strip() and not a["topic"]:
        return deny("Describe the email you want.", 400)
    try:
        r = W.generate(u, **a)
    except W.WriterError as e:
        return fail(e)
    d = W.save_draft(AIDraft(owner=u, prompt=a["prompt"], topic=a["topic"]), r)
    return Response(draft_json(d, u))


@api_view(["GET"])
def drafts(request):
    u = request.user
    qs = AIDraft.objects.select_related("owner", "plan", "decided_by").order_by("-created_at")
    if not u.is_admin_role:
        qs = qs.filter(Q(owner=u) | Q(reviewers__contains=[u.id]) | Q(reviewers__contains=[str(u.id)]))
    st = request.GET.get("status")
    if st:
        qs = qs.filter(status__in=st.split(","))
    return Response([draft_json(d, u, full=False) for d in qs[:300]])


def approvals_count(u):
    qs = AIDraft.objects.filter(status="proposed")
    if not u.is_admin_role:
        qs = qs.filter(Q(owner=u) | Q(reviewers__contains=[u.id]) | Q(reviewers__contains=[str(u.id)]))
    return qs.count() if u.is_manager_role else 0


@api_view(["GET", "PUT", "DELETE"])
def draft(request, did):
    u = request.user
    d = AIDraft.objects.select_related("owner", "plan", "decided_by").filter(pk=did).first()
    if not d or not can_see(d, u):
        return deny("Not found", 404)
    if request.method == "GET":
        return Response(draft_json(d, u))
    if not (d.owner_id == u.id or u.is_manager_role) or d.status == "approved":
        return deny("This draft can't be changed now.")
    if request.method == "DELETE":
        d.delete()
        return Response({"ok": True})
    x = request.data
    if "subject" in x:
        d.subject = W.fix_merge(str(x["subject"] or ""))[:300]
    if isinstance(x.get("design"), dict) and x["design"].get("blocks") is not None:
        d.design = x["design"]
        d.html = W.with_preheader(W.design_html(d.design), d.preheader)
    apply_review(d, x, u)
    d.save()
    return Response(draft_json(d, u))


def apply_review(d, x, u):
    if "reviewers" in x:
        d.reviewers = ids_of(x["reviewers"], 20)
    if isinstance(x.get("audience"), dict):
        a = x["audience"]
        d.audience = {"group": str(a.get("group") or "")[:80], "group_name": str(a.get("group_name") or "")[:150], "all_contacts": bool(a.get("all_contacts"))}
    if "account" in x:
        d.account = sendable_accounts(u).filter(pk=x["account"]).first() if x["account"] else None


class Refused(Exception):
    pass


@api_view(["POST"])
def draft_action(request, did, action):
    u = request.user
    d = AIDraft.objects.select_related("owner", "plan").filter(pk=did).first()
    if not d or not can_see(d, u):
        return deny("Not found", 404)
    x = request.data
    if action == "redo":
        if not can_write(u) or d.status == "approved":
            return deny("This draft can't be changed now.")
        fb = str(x.get("feedback") or "").strip()[:3000]
        o = d.options or {}
        try:
            r = W.generate(d.owner or u, prompt=d.prompt, topic=d.topic, instruction_ids=o.get("instruction_ids") or [],
                           library_ids=o.get("library_ids") or [], background_id=o.get("background_id"), template_id=o.get("template_id"),
                           previous=d, feedback=fb)
        except W.WriterError as e:
            return fail(e)
        r["sources"] = d.sources  # keep the sources it was first written from
        d.feedback = fb
        if d.status in ("rejected", "failed"):
            d.status = "proposed" if d.plan_id else "draft"
        W.save_draft(d, r)
        return Response(draft_json(d, u))
    if action == "propose":
        if not can_write(u) or d.status not in ("draft", "rejected", "failed"):
            return deny("This draft can't be sent for review now.")
        apply_review(d, x, u)
        if "subject" in x:
            d.subject = W.fix_merge(str(x["subject"] or ""))[:300] or d.subject
        d.status = "proposed"
        d.save()
        n = W.notify(d)
        return Response({**draft_json(d, u), "emailed": n})
    if action == "reject":
        if not u.is_manager_role or d.status != "proposed":
            return deny("Only managers and admins can reject a draft waiting for approval.")
        d.status, d.feedback, d.decided_by, d.decided_at = "rejected", str(x.get("feedback") or "")[:3000], u, timezone.now()
        d.save()
        return Response(draft_json(d, u))
    if action == "approve":
        return approve(d, u, x)
    return deny("Can't do that.", 400)


def approve(d, u, x):
    """Send the draft now as a blast to the leads the screen worked out from the Lead Group."""
    if not u.is_manager_role:
        return deny("Only managers and admins can approve, because it goes out as a blast.")
    if d.status not in ("proposed", "draft"):
        return deny("This draft has already been decided.", 400)
    if not MailSettings.get().mailing_address:
        return deny("Add your mailing address in Email → Accounts & settings first. The law requires it on bulk email (CAN-SPAM and CASL).", 400)
    apply_review(d, x, u)
    subject = W.fix_merge(str(x.get("subject") or d.subject or ""))[:300]
    if not subject:
        return deny("Pick a subject line.", 400)
    # The mailbox the draft's owner picked (they could send from it), or one the approver can send from.
    acct = d.account if d.account_id and (sendable_accounts(u).filter(pk=d.account_id).exists() or
                                          (d.owner and sendable_accounts(d.owner).filter(pk=d.account_id).exists())) else None
    if not acct and not MailAccount.objects.filter(user=u).exists():
        return deny("Pick an account to send from.", 400)
    aud = d.audience or {}
    src = {"id": aud.get("group") or "", "name": aud.get("group_name") or "Leads"}
    try:
        with transaction.atomic():
            c = Campaign.objects.create(name=f"AI: {subject}"[:150], kind="blast", owner=u, account=acct, send_mode="now",
                                        steps=[{"wait_days": 0, "wait_hours": 0, "subject": subject, "html": d.html}])
            added, skipped, nomail = enroll_leads(c, u, [str(i) for i in x.get("lead_ids") or []][:100000], bool(aud.get("all_contacts")), src)
            if not added:
                raise Refused("No one in that group can get this email (no email address, already unsubscribed, or not your leads).")
            c.status = "running"
            c.save(update_fields=["status"])
            Enrollment.objects.filter(campaign=c, status="active").update(next_at=timezone.now())
            d.status, d.subject, d.decided_by, d.decided_at, d.campaign = "approved", subject, u, timezone.now(), c
            d.save()
    except Refused as e:
        return deny(str(e), 400)
    return Response({**draft_json(d, u), "added": added, "skipped": skipped, "no_email": nomail})


# ---------- auto plans ----------
def plan_json(p, u):
    return {"id": p.id, "name": p.name, "status": p.status, "topics": p.topics, "topic_index": p.topic_index, "next_topic": W.next_topic(p),
            "brief": p.brief, "instruction_ids": p.instruction_ids, "library_ids": p.library_ids, "background_id": p.background_id,
            "template_id": p.template_id, "use_web": p.use_web, "every_days": p.every_days, "at_hour": p.at_hour,
            "next_run": ts(p.next_run), "last_run": ts(p.last_run), "last_error": p.last_error, "audience": p.audience,
            "account": p.account_id, "reviewers": [str(x) for x in p.reviewers or []], "owner": p.owner.display_name if p.owner else "",
            "can_edit": p.owner_id == u.id or u.is_admin_role, "created_at": ts(p.created_at),
            "drafts": AIDraft.objects.filter(plan=p).count(), "waiting": AIDraft.objects.filter(plan=p, status="proposed").count()}


def save_plan(p, d, u):
    for f, n in (("name", 150), ("topics", 20000), ("brief", 8000)):
        if f in d:
            setattr(p, f, str(d[f] or "").strip()[:n])
    if d.get("status") in ("active", "paused"):
        p.status = d["status"]
    for f in ("instruction_ids", "library_ids"):
        if f in d:
            setattr(p, f, ids_of(d[f]))
    if "reviewers" in d:
        p.reviewers = list(User.objects.filter(pk__in=ids_of(d["reviewers"], 20), is_active=True).values_list("id", flat=True))
    if "use_web" in d:
        p.use_web = bool(d["use_web"])
    if "every_days" in d:
        p.every_days = max(1, min(365, int(d["every_days"] or 7)))
    if "at_hour" in d:
        p.at_hour = max(0, min(23, int(d["at_hour"] or 0)))
    if "background_id" in d:
        p.background = visible_lib(u).filter(pk=d["background_id"], kind="background").first() if d["background_id"] else None
    if "template_id" in d:
        p.template = Template.objects.filter(Q(shared=True) | Q(owner=u), pk=d["template_id"]).first() if d["template_id"] else None
    if "account" in d:
        p.account = sendable_accounts(u).filter(pk=d["account"]).first() if d["account"] else None
    if isinstance(d.get("audience"), dict):
        a = d["audience"]
        p.audience = {"group": str(a.get("group") or "")[:80], "group_name": str(a.get("group_name") or "")[:150], "all_contacts": bool(a.get("all_contacts"))}
    p.name = p.name or "Untitled plan"
    if not p.reviewers:
        p.reviewers = [u.id]
    start = when(d.get("next_run")) if d.get("next_run") else None
    if start:
        p.next_run = start
    elif p.status == "active" and (not p.next_run or {"every_days", "at_hour"} & set(d)):
        p.next_run = W.first_run(p)
    p.save()


@api_view(["GET", "POST"])
def plans(request):
    u = request.user
    if request.method == "GET":
        return Response([plan_json(p, u) for p in AutoPlan.objects.select_related("owner").order_by("-created_at")])
    if not u.is_manager_role:
        return deny("Only managers and admins can set up auto plans, because approved emails go out as blasts.")
    p = AutoPlan(owner=u)
    try:
        save_plan(p, request.data, u)
    except (TypeError, ValueError):
        return deny("Check the numbers: every 1 to 365 days, at an hour from 0 to 23.", 400)
    return Response(plan_json(p, u))


@api_view(["GET", "PUT", "DELETE"])
def plan(request, pid):
    u = request.user
    p = AutoPlan.objects.select_related("owner").filter(pk=pid).first()
    if not p:
        return deny("Not found", 404)
    if request.method == "GET":
        return Response(plan_json(p, u))
    if not (p.owner_id == u.id or u.is_admin_role):
        return deny("Only the person who made this plan, or an admin, can change it.")
    if request.method == "DELETE":
        p.delete()
        return Response({"ok": True})
    try:
        save_plan(p, request.data, u)
    except (TypeError, ValueError):
        return deny("Check the numbers: every 1 to 365 days, at an hour from 0 to 23.", 400)
    return Response(plan_json(p, u))


@api_view(["POST"])
def plan_run(request, pid):
    """Write the plan's next email right now (it still waits for approval)."""
    u = request.user
    p = AutoPlan.objects.select_related("owner").filter(pk=pid).first()
    if not p or not (p.owner_id == u.id or u.is_admin_role):
        return deny("Not found", 404)
    d = W.run_plan(p)
    if d.status == "failed":
        return deny(d.error, 400)
    return Response({"draft": draft_json(d, u), "plan": plan_json(p, u)})
