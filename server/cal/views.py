"""Calendar API: appointments, connected calendars (Google / Microsoft 365), Calendly, settings."""
import datetime
import json
import logging

from django.contrib.auth.decorators import login_required
from django.core import signing
from django.http import HttpResponse, HttpResponseRedirect
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.models import AuditLog, User
from . import calendly as CL
from . import providers as CP
from . import sync
from .models import Appointment, CalendarAccount, CalSettings

log = logging.getLogger("cal")


def err(msg, code=400):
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


def ap_json(a):
    return {"id": a.id, "title": a.title, "start": ts(a.start), "end": ts(a.end), "allDay": a.all_day, "location": a.location,
            "description": a.description, "meetUrl": a.meet_url, "leadId": a.lead_id, "contactName": a.contact_name,
            "contactEmail": a.contact_email, "contactPhone": a.contact_phone, "attendees": a.attendees, "status": a.status,
            "source": a.source, "owner": str(a.owner_id or ""), "remind": a.remind, "reminders": a.reminders_sent,
            "synced": [k for k in (a.ext or {})], "calendly": bool(a.calendly_uri)}


def can_edit(u, a):
    return a.owner_id == u.id or u.is_manager_role or u.is_admin_role


# ---------------------------------------------------------------- appointments
@api_view(["GET", "POST"])
def events(request):
    u = request.user
    if request.method == "GET":
        start = when(request.GET.get("start")) or timezone.now() - datetime.timedelta(days=7)
        end = when(request.GET.get("end")) or start + datetime.timedelta(days=42)
        qs = sync.visible(u).filter(start__lt=end, end__gte=start)
        who = request.GET.get("user") or "me"
        if who == "me":
            qs = qs.filter(owner=u)
        elif who.isdigit():
            qs = qs.filter(owner_id=int(who))
        if request.GET.get("cancelled") != "1":
            qs = qs.exclude(status="cancelled")
        return Response([ap_json(a) for a in qs.order_by("start")[:2000]])
    if u.role == User.Role.VIEWER and not u.is_superuser:
        return err("You can't add appointments.", 403)
    a = Appointment(created_by=u, owner=u, source="crm")
    r = save(a, request.data, u)
    if r:
        return r
    sync.changed(a, created=True)
    return Response(ap_json(a))


def save(a, d, u):
    for f in ("title", "location", "description", "contact_name", "contact_email", "contact_phone"):
        k = {"contact_name": "contactName", "contact_email": "contactEmail", "contact_phone": "contactPhone"}.get(f, f)
        if k in d:
            setattr(a, f, str(d[k] or "")[:500 if f != "description" else 20000])
    if "meetUrl" in d:
        a.meet_url = str(d["meetUrl"] or "")[:500]
    if "allDay" in d:
        a.all_day = bool(d["allDay"])
    if "remind" in d:
        a.remind = bool(d["remind"])
    if "attendees" in d:
        a.attendees = [str(x).strip()[:200] for x in (d["attendees"] or []) if str(x).strip()][:30]
    if "leadId" in d:
        from core.access import visible_lead_ids
        lid = str(d["leadId"] or "")
        if lid and lid not in visible_lead_ids(u):
            return err("You can't see that lead.", 403)
        a.lead_id = lid
    if "owner" in d and str(d["owner"]).isdigit() and (u.is_manager_role or u.is_admin_role):
        a.owner = User.objects.filter(pk=int(d["owner"]), is_active=True).first() or a.owner
    if "status" in d and d["status"] in dict(Appointment.STATUSES):
        a.status = d["status"]
    s, e = when(d.get("start")), when(d.get("end"))
    if "start" in d:
        if not s:
            return err("Pick a start time.")
        if a.start and s != a.start:
            a.reminders_sent = []
        a.start = s
    if "end" in d or not a.end:
        a.end = e or (a.start + datetime.timedelta(minutes=30) if a.start else None)
    if not a.title.strip():
        return err("Give it a title.")
    if not a.start:
        return err("Pick a start time.")
    if a.end < a.start:
        return err("It ends before it starts.")
    if a.lead_id and not (a.contact_email or a.contact_phone):
        fill_contact(a)
    a.save()
    return None


def fill_contact(a):
    from mail.engine import lead_data
    lead = lead_data(a.lead_id) or {}
    c = next((x for x in lead.get("contacts") or [] if isinstance(x, dict) and (x.get("email") or x.get("phone"))), None)
    if c:
        a.contact_name = a.contact_name or c.get("name") or ""
        a.contact_email = a.contact_email or c.get("email") or ""
        a.contact_phone = a.contact_phone or c.get("phone") or ""


@api_view(["GET", "PUT", "DELETE"])
def event(request, aid):
    u = request.user
    a = sync.visible(u).filter(pk=aid).first()
    if not a:
        return err("Not found.", 404)
    if request.method == "GET":
        return Response(ap_json(a))
    if not can_edit(u, a):
        return err("Only the owner or a manager can change this.", 403)
    if request.method == "DELETE":
        sync.remove_everywhere(a)
        if a.task_rid:
            from core.models import Record
            Record.objects.filter(collection="tasks", rid=a.task_rid).delete()
        if a.lead_id:
            sync.log_booked(a, "Meeting deleted")
        a.delete()
        return Response({"ok": True})
    before = (a.start, a.status)
    r = save(a, request.data, u)
    if r:
        return r
    verb = "Meeting cancelled" if a.status == "cancelled" and before[1] != "cancelled" else \
        "Meeting moved" if a.start != before[0] else ""
    sync.changed(a, verb=verb)
    return Response(ap_json(a))


@api_view(["GET"])
def lead_events(request, lead_id):
    qs = sync.visible(request.user).filter(lead_id=lead_id).order_by("-start")[:100]
    return Response([ap_json(a) for a in qs])


# ---------------------------------------------------------------- connected calendars
def acct_json(a):
    return {"id": a.id, "provider": a.provider, "providerName": a.get_provider_display(), "email": a.email, "push": a.push, "pull": a.pull,
            "enabled": a.enabled, "lastSync": ts(a.last_sync), "error": a.last_error}


@api_view(["GET"])
def accounts(request):
    s = CalSettings.get()
    return Response({"accounts": [acct_json(a) for a in CalendarAccount.objects.filter(user=request.user).order_by("id")],
                     "google": CP.Google().configured(), "microsoft": CP.Microsoft().configured(),
                     "calendly": bool(s.calendly_webhook), "workerSeen": ts(s.worker_seen)})


@api_view(["PATCH", "DELETE", "POST"])
def account(request, aid):
    a = CalendarAccount.objects.filter(pk=aid, user=request.user).first()
    if not a:
        return err("Not found.", 404)
    if request.method == "DELETE":
        a.delete()
        return Response({"ok": True})
    if request.method == "POST":  # sync now
        n = sync.sync_account(a)
        a.refresh_from_db()
        return Response({**acct_json(a), "count": n})
    for f in ("push", "pull", "enabled"):
        if f in request.data:
            setattr(a, f, bool(request.data[f]))
    a.save()
    return Response(acct_json(a))


@api_view(["GET"])
def connect(request, provider):
    if provider not in CP.KINDS:
        return err("Unknown calendar.", 404)
    p = CP.KINDS[provider]()
    if not p.configured():
        return err(f"An admin needs to add the {'Google' if provider == 'google' else 'Microsoft'} app details first (Admin > Calendar).")
    state = signing.dumps({"u": request.user.pk, "p": provider}, salt="cal-oauth")
    return Response({"url": p.auth_url(state)})


@login_required
def oauth_callback(request, provider):
    back = "/#calendar/settings"
    try:
        st = signing.loads(request.GET.get("state", ""), salt="cal-oauth", max_age=900)
    except signing.BadSignature:
        return HttpResponseRedirect(back + "?error=expired")
    if st.get("u") != request.user.pk or st.get("p") != provider or provider not in CP.KINDS:
        return HttpResponseRedirect(back + "?error=mismatch")
    if request.GET.get("error") or not request.GET.get("code"):
        return HttpResponseRedirect(back + "?error=denied")
    try:
        tok = CP.KINDS[provider]().exchange(request.GET["code"])
    except CP.CalError as e:
        log.warning("calendar connect failed: %s", e)
        return HttpResponseRedirect(back + "?error=failed")
    a = CalendarAccount.objects.filter(user=request.user, provider=provider, email=tok.get("email") or "").first() \
        or CalendarAccount(user=request.user, provider=provider, email=tok.get("email") or provider)
    a.calendar_id = a.calendar_id or ("primary" if provider == "google" else "")
    a.enabled, a.last_error, a.sync_token = True, "", ""
    CP.KINDS[provider](a).save_tokens(tok)
    a.save()
    AuditLog.objects.create(user=request.user, action="connect", collection="calendars", rid=str(a.pk), after={"provider": provider, "email": a.email})
    return HttpResponseRedirect(back + "?connected=" + provider)


# ---------------------------------------------------------------- admin settings and Calendly
def settings_json(s):
    return {"googleClientId": s.google_client_id, "hasGoogleSecret": bool(s.google_client_secret_enc),
            "msClientId": s.ms_client_id, "hasMsSecret": bool(s.ms_client_secret_enc), "msTenant": s.ms_tenant,
            "calendly": bool(s.calendly_webhook), "calendlyNewLeads": s.calendly_new_leads, "calendlyError": s.calendly_error,
            "emailReminders": s.email_reminders, "smsReminders": s.sms_reminders, "reminderSubject": s.reminder_subject,
            "reminderEmail": s.reminder_email, "reminderSms": s.reminder_sms,
            "redirectGoogle": CP.redirect_uri("google"), "redirectMicrosoft": CP.redirect_uri("microsoft"), "calendlyHook": CL.hook_url()}


def minutes(v):
    out = []
    for x in v if isinstance(v, list) else str(v or "").replace(";", ",").split(","):
        try:
            m = int(float(str(x).strip()))
        except ValueError:
            continue
        if 1 <= m <= 60 * 24 * 14:
            out.append(m)
    return sorted(set(out), reverse=True)[:5]


@api_view(["GET", "PUT"])
def cal_settings(request):
    u = request.user
    if not u.is_admin_role:
        return err("Admins only.", 403)
    s = CalSettings.get()
    if request.method == "PUT":
        d = request.data
        for k, f in (("googleClientId", "google_client_id"), ("msClientId", "ms_client_id"), ("msTenant", "ms_tenant"),
                     ("reminderSubject", "reminder_subject"), ("reminderEmail", "reminder_email"), ("reminderSms", "reminder_sms")):
            if k in d:
                setattr(s, f, str(d[k] or "").strip())
        if d.get("googleClientSecret"):
            s.google_client_secret = str(d["googleClientSecret"]).strip()
        if d.get("msClientSecret"):
            s.ms_client_secret = str(d["msClientSecret"]).strip()
        if "calendlyNewLeads" in d:
            s.calendly_new_leads = bool(d["calendlyNewLeads"])
        if "emailReminders" in d:
            s.email_reminders = minutes(d["emailReminders"])
        if "smsReminders" in d:
            s.sms_reminders = minutes(d["smsReminders"])
        s.ms_tenant = s.ms_tenant or "common"
        s.save()
        AuditLog.objects.create(user=u, action="update", collection="cal_settings", rid="main")
    return Response(settings_json(s))


@api_view(["POST", "DELETE"])
def calendly_connect(request):
    u = request.user
    if not u.is_admin_role:
        return err("Admins only.", 403)
    if request.method == "DELETE":
        CL.disconnect()
        return Response(settings_json(CalSettings.get()))
    tok = str(request.data.get("token") or "").strip()
    if not tok:
        return err("Paste a Calendly personal access token.")
    try:
        name = CL.connect(tok)
    except CL.CalendlyError as e:
        return err(str(e))
    AuditLog.objects.create(user=u, action="connect", collection="calendly", rid="main")
    return Response({**settings_json(CalSettings.get()), "connectedAs": name})


@csrf_exempt
def calendly_hook(request):
    if request.method != "POST":
        return HttpResponse(status=405)
    s = CalSettings.get()
    raw = request.body
    if not CL.verify(raw, request.headers.get("Calendly-Webhook-Signature", ""), s.calendly_signing_key):
        return HttpResponse("bad signature", status=403)
    try:
        body = json.loads(raw.decode() or "{}")
    except ValueError:
        return HttpResponse("bad json", status=400)
    try:
        res = CL.handle(body)
    except Exception as e:
        log.exception("Calendly webhook failed")
        CalSettings.objects.filter(pk=s.pk).update(calendly_error=str(e)[:500])
        return HttpResponse("error", status=500)
    return HttpResponse(res)
