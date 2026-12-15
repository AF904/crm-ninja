"""Phone & dialer API used by the CRM screen."""
import csv
import datetime
import io
import re
import secrets

from django.db.models import Count, Max, Q
from django.http import HttpResponse, StreamingHttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.access import lead_scope, strip_hidden, visible_lead_ids
from core.models import AuditLog, Record, User
from . import dialer as D
from . import providers as P
from . import services as S
from .models import (DEFAULT_DISPOSITIONS, AgentSession, Call, DialerCampaign, DialerLead, DncEntry, PhoneNumber, PhoneProvider,
                     PhoneSettings, Sms)


def err(msg, code=400):
    return Response({"detail": msg}, status=code)


def need(request, area):
    return None if request.user.has_area(area) else err("You don't have access to this part of the phone settings.", 403)


def audit(request, action, what, rid, before=None, after=None):
    AuditLog.objects.create(user=request.user, action=action, collection=what, rid=str(rid), before=before, after=after)


def iso(d):
    return d.isoformat() if d else None


# ================= providers, numbers, settings (Admin > Phone) =================
def provider_json(p):
    a = P.get(p)
    return {"id": p.id, "name": p.name, "kind": p.kind, "kindLabel": p.get_kind_display(), "enabled": p.enabled, "isDefault": p.is_default,
            "account": p.account, "hasSecret": bool(p.secret_enc), "browserReady": p.can_browser_call, "dialer": a.dialer, "sms": a.sms,
            "apiKey": p.api_key_sid, "appSid": p.app_sid, "cps": p.cps, "lastError": p.last_error, "lastCheck": iso(p.last_check),
            "numbers": p.numbers.count(), "smsHook": _vms_hook(p) if p.kind == "voipms" else "",
            "hooks": {"voice": P.hook(p, "inbound"), "sms": P.hook(p, "sms"), "app": P.hook(p, "client")} if p.kind == "twilio" else {}}


def _vms_hook(p):
    from django.conf import settings
    key = (p.config or {}).get("hook_key")
    if not key:
        key = secrets.token_urlsafe(16)
        p.config = {**(p.config or {}), "hook_key": key}
        p.save(update_fields=["config"])
    return settings.PUBLIC_URL.rstrip("/") + f"/vms/{p.pk}/sms?key={key}&to={{TO}}&from={{FROM}}&message={{MESSAGE}}&id={{ID}}&date={{TIMESTAMP}}"


def number_json(n):
    return {"id": n.id, "number": n.number, "pretty": S.pretty(n.number), "label": n.label, "provider": n.provider_id,
            "providerName": n.provider.name, "voice": n.voice, "sms": n.sms, "dialer": n.dialer, "routed": n.routed,
            "region": n.region or S.region_of(n.number), "owner": str(n.owner_id or ""), "voicemail": n.voicemail,
            "forwardTo": n.forward_to, "ringUsers": [str(u) for u in n.ring_users.values_list("id", flat=True)]}


SETTINGS_FIELDS = ["record_calls", "recording_notice", "voicemail_greeting", "ring_secs", "default_country", "calling_hours",
                   "hours_start", "hours_end", "dnc_check", "sms_opt_out_text", "sms_per_minute", "line_lookup"]


def settings_json(s):
    return {k: getattr(s, k) for k in SETTINGS_FIELDS} | {"workerSeen": iso(s.worker_seen)}


@api_view(["GET"])
def admin_overview(request):
    if (r := need(request, "phone")):
        return r
    return Response({"providers": [provider_json(p) for p in PhoneProvider.objects.order_by("-is_default", "id")],
                     "numbers": [number_json(n) for n in PhoneNumber.objects.select_related("provider").prefetch_related("ring_users")],
                     "settings": settings_json(PhoneSettings.load()), "dncCount": DncEntry.objects.count(),
                     "kinds": [{"k": k, "n": n} for k, n in PhoneProvider.KINDS],
                     "users": [{"id": str(u.id), "name": u.display_name} for u in User.objects.filter(is_active=True).order_by("name")]})


@api_view(["POST"])
def providers(request):
    if (r := need(request, "phone")):
        return r
    d = request.data
    kind = d.get("kind")
    if kind not in dict(PhoneProvider.KINDS):
        return err("Pick a provider type.")
    p = PhoneProvider(kind=kind, name=(d.get("name") or dict(PhoneProvider.KINDS)[kind])[:80], account=(d.get("account") or "").strip())
    p.secret = (d.get("secret") or "").strip()
    p.is_default = not PhoneProvider.objects.filter(enabled=True).exists()
    if kind == "practice":
        p.cps = 5
    p.save()
    audit(request, "create", "phone:provider", p.pk, None, {"name": p.name, "kind": kind})
    msg = ""
    try:
        msg = P.checked(p, lambda a: a.test())
        if kind == "twilio":
            P.get(p).setup()
        _sync(p, route=bool(d.get("route", True)))
    except P.ProviderError as e:
        msg = str(e)
    return Response({"provider": provider_json(p), "message": msg})


@api_view(["PATCH", "DELETE"])
def provider(request, pid):
    if (r := need(request, "phone")):
        return r
    p = PhoneProvider.objects.filter(pk=pid).first()
    if not p:
        return err("Not found", 404)
    if request.method == "DELETE":
        audit(request, "delete", "phone:provider", p.pk, {"name": p.name, "kind": p.kind})
        p.delete()
        return Response({"ok": True})
    d = request.data
    for k, attr in (("name", "name"), ("account", "account"), ("enabled", "enabled"), ("cps", "cps")):
        if k in d:
            setattr(p, attr, d[k])
    if d.get("secret"):
        p.secret = d["secret"].strip()
    if d.get("isDefault"):
        PhoneProvider.objects.exclude(pk=p.pk).update(is_default=False)
        p.is_default = True
    p.save()
    audit(request, "update", "phone:provider", p.pk, None, {k: v for k, v in d.items() if k != "secret"})
    return Response(provider_json(p))


@api_view(["POST"])
def provider_action(request, pid, action):
    if (r := need(request, "phone")):
        return r
    p = PhoneProvider.objects.filter(pk=pid).first()
    if not p:
        return err("Not found", 404)
    try:
        if action == "test":
            return Response({"message": P.checked(p, lambda a: a.test()), "provider": provider_json(p)})
        if action == "setup":
            out = P.checked(p, lambda a: a.setup())
            return Response({"message": "Browser calling is set up." if p.kind == "twilio" else "Nothing to set up.", "detail": out, "provider": provider_json(p)})
        if action == "sync":
            n = _sync(p, route=bool(request.data.get("route", True)))
            return Response({"message": f"Found {n} number{'s' if n != 1 else ''}.", "provider": provider_json(p)})
        if action == "search":
            return Response({"numbers": P.checked(p, lambda a: a.search(request.data.get("area", ""), request.data.get("country", "US"), request.data.get("contains", "")))})
        if action == "buy":
            num = request.data.get("number", "")
            got = P.checked(p, lambda a: a.buy(num))
            n, _ = PhoneNumber.objects.update_or_create(number=got["number"], defaults={"provider": p, "sid": got["sid"], "routed": True,
                                                                                         "region": S.region_of(got["number"])})
            audit(request, "create", "phone:number", n.pk, None, {"number": n.number, "bought": True})
            return Response({"number": number_json(n)})
    except P.ProviderError as e:
        return err(str(e))
    return err("Unknown action", 404)


def _sync(p, route=True):
    rows = P.checked(p, lambda a: a.numbers())
    for r in rows:
        n, created = PhoneNumber.objects.get_or_create(number=r["number"], defaults={"provider": p, "sid": r["sid"], "label": r["label"],
                                                                                     "voice": r["voice"], "sms": r["sms"], "region": S.region_of(r["number"])})
        if not created and n.provider_id != p.pk:
            n.provider = p
        n.sid = r["sid"]
        if route and not r.get("routed"):
            try:
                P.get(p).route_number(r["sid"], r["number"])
                n.routed = True
            except P.ProviderError as e:
                p.last_error = str(e)
                p.save(update_fields=["last_error"])
        else:
            n.routed = n.routed or bool(r.get("routed"))
        n.save()
    return len(rows)


@api_view(["PATCH", "DELETE"])
def number(request, nid):
    if (r := need(request, "phone")):
        return r
    n = PhoneNumber.objects.filter(pk=nid).first()
    if not n:
        return err("Not found", 404)
    if request.method == "DELETE":
        audit(request, "delete", "phone:number", n.pk, {"number": n.number})
        n.delete()
        return Response({"ok": True})
    d = request.data
    for k, attr in (("label", "label"), ("voice", "voice"), ("sms", "sms"), ("dialer", "dialer"), ("voicemail", "voicemail"), ("region", "region")):
        if k in d:
            setattr(n, attr, d[k])
    if "forwardTo" in d:
        n.forward_to = S.norm(d["forwardTo"]) if d["forwardTo"] else ""
    if "owner" in d:
        n.owner = User.objects.filter(pk=int(d["owner"])).first() if str(d["owner"]).isdigit() else None
    if "ringUsers" in d:
        n.ring_users.set(User.objects.filter(pk__in=[int(x) for x in d["ringUsers"] if str(x).isdigit()]))
    if d.get("route"):
        try:
            P.checked(n.provider, lambda a: a.route_number(n.sid, n.number))
            n.routed = True
        except P.ProviderError as e:
            return err(str(e))
    n.save()
    audit(request, "update", "phone:number", n.pk, None, d)
    return Response(number_json(n))


@api_view(["GET", "PATCH"])
def phone_settings(request):
    s = PhoneSettings.load()
    if request.method == "GET":
        return Response(settings_json(s))
    if (r := need(request, "phone")):
        return r
    before = settings_json(s)
    for k in SETTINGS_FIELDS:
        if k in request.data:
            setattr(s, k, request.data[k])
    s.save()
    audit(request, "update", "phone:settings", "main", before, settings_json(s))
    return Response(settings_json(s))


@api_view(["GET", "POST", "DELETE"])
def dnc(request):
    if request.method == "GET":
        if (r := need(request, "phone")):
            return r
        q = (request.GET.get("q") or "").strip()
        qs = DncEntry.objects.select_related("added_by")
        if q:
            qs = qs.filter(Q(number__icontains="".join(c for c in q if c.isdigit()) or q) | Q(reason__icontains=q))
        return Response({"total": qs.count(), "rows": [{"id": e.id, "number": e.number, "pretty": S.pretty(e.number), "reason": e.reason,
                                                      "source": e.get_source_display(), "by": e.added_by.display_name if e.added_by else "", "at": iso(e.at)}
                                                     for e in qs[:300]]})
    if request.method == "DELETE":
        if (r := need(request, "phone")):
            return r
        DncEntry.objects.filter(pk__in=request.data.get("ids") or []).delete()
        return Response({"ok": True})
    # POST: anyone can add a number (e.g. a lead asks not to be called); bulk import needs Phone access
    d = request.data
    if d.get("csv") is not None:
        if (r := need(request, "phone")):
            return r
        added = 0
        for row in csv.reader(io.StringIO(d["csv"])):
            for cell in row:
                n = S.norm(cell)
                if n and not DncEntry.objects.filter(number=n).exists():
                    DncEntry.objects.create(number=n, reason=d.get("reason", "Imported")[:120], source="import", added_by=request.user)
                    added += 1
        audit(request, "create", "phone:dnc", "import", None, {"added": added})
        return Response({"added": added})
    n = S.add_dnc(d.get("number"), d.get("reason", ""), "manual", request.user)
    if not n:
        return err("That isn't a phone number.")
    audit(request, "create", "phone:dnc", n, None, {"reason": d.get("reason", "")})
    return Response({"number": n})


# ================= my phone: token, calls, texts =================
@api_view(["GET"])
def me(request):
    return Response(S.me_info(request.user))


@api_view(["GET"])
def token(request):
    p = S.default_provider("browser")
    if not p:
        return err("No provider is set up for calling in the browser. An admin can connect Twilio under Admin > Phone.")
    try:
        t = P.get(p).token(S.user_identity(request.user))
    except P.ProviderError as e:
        return err(str(e))
    return Response({"token": t, "kind": p.kind, "identity": S.user_identity(request.user), "provider": p.id})


def call_json(c, user=None):
    return {"id": c.id, "direction": c.direction, "kind": c.kind, "from": c.from_number, "to": c.to_number,
            "fromPretty": S.pretty(c.from_number), "toPretty": S.pretty(c.to_number), "user": c.user.display_name if c.user else "",
            "userId": str(c.user_id or ""), "leadId": c.lead_id, "leadName": c.lead_name, "contact": c.contact_name, "status": c.status,
            "statusLabel": c.get_status_display(), "answeredBy": c.answered_by, "at": iso(c.started_at), "answeredAt": iso(c.answered_at),
            "endedAt": iso(c.ended_at), "duration": c.duration, "recording": bool(c.recording_url), "recordingSecs": c.recording_secs,
            "disposition": c.disposition, "notes": c.notes, "campaign": c.campaign.name if c.campaign_id else "", "seen": c.seen,
            "logged": c.logged, "error": c.error, **ai_info(c)}


def ai_info(c):
    """The AI part of a call (AI dialer calls and AI test calls): summary, outcome, transcript, cost."""
    if c.kind not in ("ai", "dialer"):
        return {}
    a = next(iter(c.ai_calls.all()), None) if hasattr(c, "_prefetched_objects_cache") else c.ai_calls.order_by("-pk").first()
    if not a:
        return {}
    return {"ai": {"id": a.id, "status": a.status, "summary": a.summary, "outcome": a.outcome_name, "transferred": a.transferred,
                   "transcript": a.transcript, "cost": (a.cost or {}).get("total"), "error": a.error}}


def calls_scope(request):
    u = request.user
    qs = Call.objects.select_related("user", "campaign").exclude(kind__in=["monitor", "agent"])
    if u.has_area("calls"):
        return qs
    leads = visible_lead_ids(u)
    return qs.filter(Q(user=u) | Q(lead_id__in=leads) | Q(kind="inbound", user__isnull=True))


@api_view(["GET", "POST"])
def calls(request):
    if request.method == "POST":
        return start_call(request)
    qs = filter_calls(request, calls_scope(request), request.GET)
    total = qs.count()
    off = int(request.GET.get("offset") or 0)
    missed = calls_scope(request).filter(seen=False, direction="in").filter(Q(user=request.user) | Q(user__isnull=True)).count()
    return Response({"total": total, "offset": off, "missed": missed, "rows": [call_json(c) for c in qs[off:off + 50]]})


def filter_calls(request, qs, g):
    """The Calls list's filters (also used to start calling the calls in the list)."""
    if g.get("mine"):
        qs = qs.filter(user=request.user)
    if g.get("leadId"):
        qs = qs.filter(lead_id=g["leadId"])
    if g.get("kind"):
        qs = qs.filter(kind=g["kind"])
    if g.get("status"):
        qs = qs.filter(status__in=g["status"].split(","))
    if g.get("user"):
        qs = qs.filter(user_id=g["user"])
    if g.get("since"):
        qs = qs.filter(started_at__date__gte=g["since"])
    q = (g.get("q") or "").strip()
    if q:
        digits = "".join(c for c in q if c.isdigit())
        cond = Q(lead_name__icontains=q) | Q(contact_name__icontains=q) | Q(notes__icontains=q) | Q(disposition__icontains=q)
        if digits:
            cond |= Q(from_number__contains=digits) | Q(to_number__contains=digits)
        qs = qs.filter(cond)
    return qs


def start_call(request):
    """Calls that don't go through the browser phone: practice calls, and calls from your own SIP / desk phone (logged)."""
    d = request.data
    u = request.user
    to = S.norm(d.get("to"))
    if not to:
        return err("That isn't a phone number.")
    st = PhoneSettings.load()
    if st.dnc_check and S.is_dnc(to):
        return err(f"{S.pretty(to)} is on the Do Not Call list.")
    lead_id = d.get("leadId") or S.match_lead(to)[0]
    m = S.match_lead(to)
    lead_name = d.get("leadName") or (m[1] if m[0] == lead_id else "")
    p = S.default_provider("browser")
    if p and p.kind == "practice" and d.get("mode") != "log":
        import time as _t
        c = Call.objects.create(provider=p, sid=P.get(p).call("", to, "", ""), direction="out", kind="manual", from_number=S.caller_id_for(u, p, to),
                                to_number=to, user=u, lead_id=lead_id, lead_name=lead_name, contact_name=d.get("contact") or m[2],
                                status="queued", meta={"sim": {"ring": 3, "outcome": "human", "talk": 0, "t0": _t.time()}})
        return Response(call_json(c))
    # your own phone: we log it and give back a tel: link
    c = Call.objects.create(provider=S.default_provider(), direction="out", kind="manual", from_number=S.caller_id_for(u, None, to), to_number=to,
                            user=u, lead_id=lead_id, lead_name=lead_name, contact_name=d.get("contact") or m[2], status="logged",
                            answered_at=timezone.now())
    return Response({**call_json(c), "tel": "tel:" + to})


@api_view(["GET", "PATCH"])
def call(request, cid):
    c = calls_scope(request).filter(pk=cid).first()
    if not c:
        return err("Not found", 404)
    if request.method == "GET":
        return Response(call_json(c))
    d = request.data
    fields = []
    for k, attr in (("disposition", "disposition"), ("notes", "notes")):
        if k in d:
            setattr(c, attr, (d[k] or "")[:4000] if attr == "notes" else (d[k] or "")[:60])
            fields.append(attr)
    if d.get("seen"):
        c.seen = True
        fields.append("seen")
    if "duration" in d and c.status == "logged":
        c.duration = int(d["duration"] or 0)
        fields.append("duration")
    if d.get("leadId") and not c.lead_id:
        rec = Record.objects.filter(collection="leads", rid=d["leadId"]).first()
        if rec:
            c.lead_id, c.lead_name = rec.rid, (rec.data or {}).get("name", "")
            fields += ["lead_id", "lead_name"]
    if fields:
        c.save(update_fields=fields)
    if d.get("log") and c.lead_id and not c.logged:
        who = c.contact_name or S.pretty(c.to_number if c.direction == "out" else c.from_number)
        mins = f" ({c.duration // 60}:{c.duration % 60:02d})" if c.duration else ""
        text = ("Call from " if c.direction == "in" else "Call to ") + who + mins + (f"\n{c.notes}" if c.notes else "")
        S.log_activity(c.lead_id, "call", text, c.disposition or ("Connected" if c.answered_at else c.get_status_display()),
                       user=request.user, extra={"callId": c.pk, **({"recording": True} if c.recording_url else {})})
        c.logged = True
        c.save(update_fields=["logged"])
    return Response(call_json(c))


@api_view(["POST"])
def call_hangup(request, cid):
    c = calls_scope(request).filter(pk=cid).first()
    if not c:
        return err("Not found", 404)
    if c.provider and c.provider.kind == "twilio":
        for sid in (c.child_sid, c.sid):
            if sid:
                P.get(c.provider).hangup(sid)
    if c.kind == "dialer":
        D.ended(c, "completed")
    elif not c.ended_at:
        c.ended_at = timezone.now()
        if c.answered_at:
            c.duration = int((c.ended_at - c.answered_at).total_seconds())
        c.status = "completed" if c.answered_at else "canceled"
        c.save(update_fields=["ended_at", "duration", "status"])
    return Response(call_json(c))


@api_view(["GET"])
def latest_call(request):
    """The browser phone asks which call row belongs to the call it just made or answered."""
    sid = request.GET.get("sid", "")
    c = calls_scope(request).filter(Q(sid=sid) | Q(child_sid=sid)).first() if sid else None
    return Response(call_json(c) if c else None)


def recording(request, cid):
    if not request.user.is_authenticated:
        return HttpResponse(status=401)
    c = Call.objects.filter(pk=cid).first()
    if not c or not c.recording_url:
        return HttpResponse(status=404)
    allowed = request.user.has_area("calls") or c.user_id == request.user.id or (c.lead_id and c.lead_id in visible_lead_ids(request.user))
    if not allowed:
        return HttpResponse(status=403)
    try:
        r = P.get(c.provider).recording(c.recording_url)
    except P.ProviderError as e:
        return HttpResponse(str(e), status=502)
    resp = StreamingHttpResponse(r.iter_content(64 * 1024), content_type="audio/mpeg")
    resp["Content-Disposition"] = f'inline; filename="call-{c.pk}.mp3"'
    return resp


# ---------------- texts ----------------
def sms_scope(request):
    u = request.user
    qs = Sms.objects.all()
    if u.has_area("calls"):
        return qs
    leads = visible_lead_ids(u)
    return qs.filter(Q(user=u) | Q(lead_id__in=leads) | Q(user__isnull=True, direction="in"))


def sms_json(m):
    return {"id": m.id, "direction": m.direction, "from": m.from_number, "to": m.to_number, "body": m.body, "media": m.media,
            "status": m.status, "at": iso(m.at), "user": m.user.display_name if m.user else "", "leadId": m.lead_id,
            "leadName": m.lead_name, "read": m.read, "error": m.error}


@api_view(["GET"])
def sms_threads(request):
    qs = sms_scope(request)
    q = (request.GET.get("q") or "").strip()
    rows = []
    # a thread = the other person's number
    other = {}
    for m in qs.order_by("-at")[:3000]:
        n = m.from_number if m.direction == "in" else m.to_number
        t = other.get(n)
        if not t:
            t = other[n] = {"number": n, "pretty": S.pretty(n), "last": m.body[:120], "at": iso(m.at), "unread": 0,
                            "leadId": m.lead_id, "leadName": m.lead_name, "direction": m.direction, "status": m.status}
            rows.append(t)
        if m.direction == "in" and not m.read:
            t["unread"] += 1
        if not t["leadId"] and m.lead_id:
            t["leadId"], t["leadName"] = m.lead_id, m.lead_name
    if q:
        ql = q.lower()
        digits = "".join(c for c in q if c.isdigit())
        rows = [r for r in rows if ql in (r["leadName"] or "").lower() or ql in r["last"].lower() or (digits and digits in r["number"])]
    for r in rows:
        if not r["leadId"]:
            lid, name, contact = S.match_lead(r["number"])
            r["leadId"], r["leadName"], r["contact"] = lid, name, contact
    return Response({"threads": rows[:300], "unread": sum(r["unread"] for r in rows)})


@api_view(["GET"])
def sms_thread(request):
    n = S.norm(request.GET.get("number"))
    qs = sms_scope(request).filter(Q(from_number=n) | Q(to_number=n)).select_related("user").order_by("at")
    msgs = list(qs[:1000])
    sms_scope(request).filter(from_number=n, direction="in", read=False).update(read=True)
    lid, name, contact = S.match_lead(n)
    return Response({"number": n, "pretty": S.pretty(n), "leadId": lid, "leadName": name, "contact": contact, "dnc": S.is_dnc(n),
                     "messages": [sms_json(m) for m in msgs]})


@api_view(["POST"])
def sms_send(request):
    d = request.data
    if not (d.get("body") or "").strip() and not d.get("media"):
        return err("Write a message first.")
    try:
        body = d.get("body") or ""
        if "{{" in body and d.get("leadId"):
            rec = Record.objects.filter(Q(collection="leads") & lead_scope(request.user), rid=d["leadId"]).first()
            if rec:
                to = re.sub(r"[^\d+]", "", d.get("to") or "")
                contact = next((c for c in (rec.data or {}).get("contacts") or [] if re.sub(r"[^\d+]", "", c.get("phone") or "")[-10:] == to[-10:]), None)
                body = fill_sms(body, request.user, rec.data, contact)
        m = S.send_sms(request.user, d.get("to"), body, d.get("leadId") or "", d.get("from") or "", media=d.get("media") or None)
    except P.ProviderError as e:
        return err(str(e))
    return Response(sms_json(m))


def fill_sms(body, user, lead=None, contact=None):
    """Merge fields in a text: {{contact.first_name}}, {{user.first_name}}, {{lead.name}} (as in email and Close),
    and the older short ones {{first_name}}, {{name}}, {{company}}."""
    from mail import render
    c = contact or {}
    first = (c.get("name") or "").split(" ")[0]
    body = body.replace("{{first_name}}", first or "there").replace("{{name}}", c.get("name") or "").replace("{{company}}", (lead or {}).get("name", ""))
    if "{{" not in body:
        return body
    ctx = render.build_ctx(lead=lead or {}, contact=c, sender=user)
    return render.merge(body, ctx, html=False)


def tpl_json(t, u):
    return {"id": t.id, "name": t.name, "body": t.body, "shared": t.shared, "mine": t.owner_id == u.id,
            "owner": t.owner.display_name if t.owner else "", "can_edit": t.owner_id == u.id or u.is_admin_role}


@api_view(["GET", "POST"])
def sms_templates(request):
    from .models import SmsTemplate
    u = request.user
    if request.method == "GET":
        qs = SmsTemplate.objects.filter(Q(shared=True) | Q(owner=u)).select_related("owner")
        return Response([tpl_json(t, u) for t in qs])
    if u.role == "viewer":
        return err("View-only users can't add templates.", 403)
    d = request.data
    if not (d.get("body") or "").strip():
        return err("Write the text first.")
    t = SmsTemplate.objects.create(name=(d.get("name") or "Untitled")[:150], body=d["body"], shared=bool(d.get("shared", True)), owner=u)
    return Response(tpl_json(t, u))


@api_view(["PUT", "DELETE"])
def sms_template(request, tid):
    from .models import SmsTemplate
    u = request.user
    t = SmsTemplate.objects.filter(pk=tid).filter(Q(shared=True) | Q(owner=u)).first()
    if not t:
        return err("Not found", 404)
    if not (t.owner_id == u.id or u.is_admin_role):
        return err("Only the person who made this template, or an admin, can change it.", 403)
    if request.method == "DELETE":
        t.delete()
        return Response({"ok": True})
    d = request.data
    for f in ("name", "body", "shared"):
        if f in d:
            setattr(t, f, d[f])
    t.save()
    return Response(tpl_json(t, u))


@api_view(["POST"])
def sms_bulk(request):
    """Text many leads: one message per lead (first contact with a number), queued and sent by the phone worker."""
    d = request.data
    body = (d.get("body") or "").strip()
    ids = [str(x) for x in d.get("leadIds") or []]
    if not body or not ids:
        return err("Pick leads and write a message.")
    allowed = visible_lead_ids(request.user)
    batch = "b" + secrets.token_hex(6)
    queued, skipped = 0, []
    for rec in Record.objects.filter(collection="leads", rid__in=[i for i in ids if i in allowed]):
        phones = S.lead_phones(rec.data, all_numbers=False)
        if not phones:
            skipped.append((rec.data or {}).get("name", rec.rid))
            continue
        c = phones[0]
        text = fill_sms(body, request.user, rec.data or {}, {"name": c["name"] or "", "phone": c["phone"]})
        try:
            S.send_sms(request.user, c["phone"], text, rec.rid, d.get("from") or "", batch=batch, queue=True)
            queued += 1
        except P.ProviderError as e:
            skipped.append(f"{(rec.data or {}).get('name', rec.rid)} ({e})")
    audit(request, "create", "phone:sms_bulk", batch, None, {"queued": queued, "skipped": len(skipped)})
    return Response({"queued": queued, "skipped": skipped[:50], "batch": batch})


@api_view(["GET"])
def poll(request):
    """Small, frequent check by the phone dock: unread texts, missed calls, my live call."""
    u = request.user
    since = request.GET.get("since")
    new_sms = sms_scope(request).filter(direction="in", read=False)
    out = {"unreadSms": new_sms.count(),
           "missed": calls_scope(request).filter(seen=False, direction="in").filter(Q(user=u) | Q(user__isnull=True)).count()}
    if since:
        try:
            t = datetime.datetime.fromisoformat(since.replace("Z", "+00:00"))
            out["newSms"] = [sms_json(m) for m in new_sms.filter(at__gt=t).order_by("at")[:5]]
        except ValueError:
            pass
    live = Call.objects.filter(user=u, kind="manual", ended_at__isnull=True, started_at__gte=timezone.now() - datetime.timedelta(hours=3)).first()
    out["live"] = call_json(live) if live else None
    out["now"] = timezone.now().isoformat()
    return Response(out)


# ---------------- voip.ms incoming text callback ----------------
@csrf_exempt
def vms_sms(request, pid):
    p = PhoneProvider.objects.filter(pk=pid, kind="voipms", enabled=True).first()
    g = request.GET
    if not p or not g.get("key") or g.get("key") != (p.config or {}).get("hook_key"):
        return HttpResponse("no", status=403)
    S.receive_sms(p, g.get("from"), g.get("to"), g.get("message", ""), sid="vms-" + str(g.get("id") or ""))
    return HttpResponse("ok")


# ================= dialer =================
def camp_json(c, full=False):
    out = {"id": c.id, "name": c.name, "status": c.status, "mode": c.mode, "modeLabel": c.get_mode_display(), "owner": str(c.owner_id or ""),
           "provider": c.provider_id, "leadGroup": c.lead_group, "leadGroupName": c.lead_group_name, "updatedAt": iso(c.updated_at),
           "queued": c.queue.count(), "quick": c.quick, "agents": [str(x) for x in c.agents.values_list("id", flat=True)]}
    if full:
        for f in ("caller_ids", "local_presence", "auto_ratio", "dial_ratio", "max_ratio", "max_abandon_pct", "abandon_wait_secs",
                  "abandon_message", "amd", "amd_action", "vm_drop_text", "vm_drop_url", "ring_timeout", "wrap_secs", "max_attempts",
                  "retry_minutes", "retry_on", "all_numbers", "calling_hours", "hours_start", "hours_end", "days", "record", "script",
                  *AI_FIELDS):
            out[f] = getattr(c, f)
        out["dispositions"] = D.dispositions(c)
        out["leadGroups"] = lead_groups_json(c)
    else:
        out["leadGroups"] = [{"id": g.get("id"), "name": g.get("name")} for g in c.lead_groups or []]
    return out


def lead_groups_json(c):
    """The Lead Groups loaded into a campaign, with how many of each group's leads are in the queue and still waiting."""
    counts = {}
    for row in c.queue.values("source_group", "status").annotate(n=Count("id")):
        t = counts.setdefault(row["source_group"], {"inQueue": 0, "waiting": 0})
        t["inQueue"] += row["n"]
        if row["status"] in ("pending", "callback", "preview"):
            t["waiting"] += row["n"]
    out = [{"id": g.get("id"), "name": g.get("name"), "at": g.get("at", ""), **counts.pop(g.get("id"), {"inQueue": 0, "waiting": 0})}
           for g in c.lead_groups or []]
    rest = counts.pop("", None)  # leads queued before groups were tracked
    if rest and rest["inQueue"]:
        out.append({"id": "", "name": "Added earlier", "at": "", **rest, "legacy": True})
    return out


CAMP_FIELDS = {"name": str, "mode": str, "caller_ids": list, "local_presence": bool, "auto_ratio": bool, "dial_ratio": float, "max_ratio": float,
               "max_abandon_pct": float, "abandon_wait_secs": int, "abandon_message": str, "amd": bool, "amd_action": str, "vm_drop_text": str,
               "vm_drop_url": str, "ring_timeout": int, "wrap_secs": int, "max_attempts": int, "retry_minutes": int, "retry_on": list,
               "all_numbers": bool, "calling_hours": bool, "hours_start": str, "hours_end": str, "days": list, "record": bool, "script": str,
               "dispositions": list, "lead_group": str, "lead_group_name": str}
# AI agent settings (Admin > AI calling has the keys and voices). Mode "ai" makes the AI talk to everyone who answers.
AI_FIELDS = {"ai_concurrent": int, "ai_enabled": bool, "ai_voice_id": str, "ai_voice_name": str, "ai_opening_line": str, "ai_script": str, "ai_goal": str,
             "ai_transfer_to": str, "ai_transfer_number": str, "ai_max_minutes": int, "ai_consent_only": bool,
             "ai_email_tpl": int, "ai_email_from": int, "ai_email_review": bool, "ai_email_outcomes": list,
             "ai_email_mode": str, "ai_email_style": str, "ai_email_brief": str, "ai_collect": list,
             "ai_book": bool, "ai_book_user_id": int, "ai_book_minutes": int, "ai_book_title": str, "ai_book_start": str,
             "ai_book_end": str, "ai_book_days": list, "ai_book_notice": int, "ai_book_link": str, "ai_callback_calendar": bool,
             "consent_landlines": bool, "nonconsent_campaign_id": int,
             "bc_message_text": str, "bc_message_url": str, "bc_press1": bool, "bc_no_agent_text": str, "bc_voicemail_only": bool}
CAMP_FIELDS.update(AI_FIELDS)


def _check_booking(d):
    """AI meeting booking settings."""
    for k, label in (("ai_book_start", "Earliest meeting time"), ("ai_book_end", "Latest meeting time")):
        if k in d and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(d[k] or "")):
            return err(f"{label} must look like 09:00.")
    if "ai_book_start" in d and "ai_book_end" in d and d["ai_book_start"] >= d["ai_book_end"]:
        return err("Meetings must end after they start: check the meeting hours.")
    if "ai_book_days" in d:
        days = sorted({int(x) for x in d["ai_book_days"] or [] if str(x).isdigit() and 0 <= int(x) <= 6})
        if not days:
            return err("Pick at least one day for meetings.")
        d["ai_book_days"] = days
    if "ai_book_minutes" in d:
        try:
            m = int(d["ai_book_minutes"])
        except (TypeError, ValueError):
            return err("Meeting length must be a number of minutes.")
        if not 10 <= m <= 240:
            return err("Meeting length must be between 10 and 240 minutes.")
    if "ai_book_notice" in d:
        try:
            h = int(d["ai_book_notice"])
        except (TypeError, ValueError):
            return err("Notice must be a number of hours.")
        if not 0 <= h <= 168:
            return err("Notice must be between 0 and 168 hours.")
    if d.get("ai_book_link"):
        link = str(d["ai_book_link"]).strip()
        if not re.match(r"^https://\S+$", link):
            return err("The meeting link must start with https://")
        d["ai_book_link"] = link[:500]
    if "ai_book_title" in d:
        d["ai_book_title"] = str(d["ai_book_title"] or "").strip()[:200]
    if d.get("ai_book_user_id") not in (None, "") and not User.objects.filter(pk=d["ai_book_user_id"], is_active=True).exists():
        return err("Pick whose calendar meetings go on.")
    return None


def _check_ai(request, c, d):
    """Validate AI agent settings in a campaign save. Returns an error Response or None."""
    if "ai_consent_only" in d and not d["ai_consent_only"] and c.ai_consent_only:
        u = request.user
        if not (u.role == User.Role.OWNER or u.is_superuser):
            return err("Only the Owner can turn off \"Only call contacts with consent\".", 403)
    if "ai_voice_id" in d and d["ai_voice_id"]:
        from aicalls.providers import VOICE_ID
        if not VOICE_ID.match(str(d["ai_voice_id"])):
            return err("Pick a voice from the list.")
    if "ai_transfer_to" in d and d["ai_transfer_to"] not in dict(DialerCampaign.AI_TRANSFER):
        return err("Pick who the AI hands calls to.")
    if "ai_email_mode" in d:
        if d["ai_email_mode"] not in dict(DialerCampaign.AI_EMAIL_MODES):
            return err("Pick what happens to the follow-up email.")
        d["ai_email_review"] = d["ai_email_mode"] != "auto"
    if "ai_email_style" in d and d["ai_email_style"] not in dict(DialerCampaign.AI_EMAIL_STYLES):
        return err("Pick how the AI writes the email.")
    if "ai_email_brief" in d:
        d["ai_email_brief"] = str(d["ai_email_brief"] or "")[:4000]
    if "ai_collect" in d:
        rows = d["ai_collect"] if isinstance(d["ai_collect"], list) else []
        clean = [{"n": str(x.get("n") or "").strip()[:80], "ask": bool(x.get("ask"))} for x in rows if isinstance(x, dict) and str(x.get("n") or "").strip()]
        if len(clean) > 15:
            return err("Up to 15 things to find out per campaign.")
        d["ai_collect"] = clean
    mode = d.get("ai_email_mode", c.ai_email_mode)
    style = d.get("ai_email_style", c.ai_email_style)
    tpl = d["ai_email_tpl"] if "ai_email_tpl" in d else c.ai_email_tpl
    if {"ai_email_mode", "ai_email_style", "ai_email_tpl"} & set(d) and mode != "off" and style != "free" and not tpl:
        return err("Pick an email template, or choose \"Write freely\" so the AI writes it without one.")
    if (r := _check_booking(d)):
        return r
    if "ai_max_minutes" in d:
        try:
            m = int(d["ai_max_minutes"])
        except (TypeError, ValueError):
            return err("Longest AI call must be a number of minutes.")
        if not 1 <= m <= 60:
            return err("Longest AI call must be between 1 and 60 minutes.")
    if d.get("ai_transfer_number"):
        n = S.norm(d["ai_transfer_number"])
        if not n:
            return err("The transfer phone number doesn't look right.")
        d["ai_transfer_number"] = n
    if "ai_concurrent" in d:
        try:
            n = int(d["ai_concurrent"])
        except (TypeError, ValueError):
            return err("Concurrent AI calls must be a number.")
        if not 1 <= n <= 50:
            return err("Concurrent AI calls must be between 1 and 50.")
    if d.get("mode") == "ai":
        from aicalls.models import AISettings
        s = AISettings.load()
        if not (s.speech_key and s.anthropic_api_key):
            return err(f"AI mode needs the {s.speech_name} and Anthropic API keys. Add them in Admin > AI calling.")
    return None


def can_agent(user, c):
    return user.has_area("dialer") or not c.agents.exists() or c.agents.filter(pk=user.pk).exists()


@api_view(["GET", "POST"])
def campaigns(request):
    u = request.user
    if request.method == "GET":
        out = []
        for c in DialerCampaign.objects.select_related("provider").prefetch_related("agents"):
            if c.quick and (c.status == "done" or c.owner_id != u.id):
                continue  # Start-calling lists: only their caller sees them, and only while running
            if u.has_area("dialer") or (c.status == "running" and can_agent(u, c)):
                j = camp_json(c)
                if u.has_area("dialer"):
                    st = D.stats(c)
                    j["stats"] = {k: st[k] for k in ("dialed", "connected", "abandonRate", "due")}
                j["agentsOn"] = c.sessions.exclude(state="offline").count()
                out.append(j)
        prov = [{"id": p.id, "name": p.name, "kind": p.kind} for p in PhoneProvider.objects.filter(enabled=True) if P.get(p).dialer]
        return Response({"campaigns": out, "canManage": u.has_area("dialer"), "providers": prov,
                         "numbers": [number_json(n) for n in PhoneNumber.objects.filter(voice=True).select_related("provider")],
                         "defaults": {"dispositions": DEFAULT_DISPOSITIONS, "hours": [PhoneSettings.load().hours_start, PhoneSettings.load().hours_end]}})
    if (r := need(request, "dialer")):
        return r
    p = S.default_provider("dialer")
    c = DialerCampaign.objects.create(name=(request.data.get("name") or "New dialer campaign")[:150], owner=u, provider=p,
                                      dispositions=DEFAULT_DISPOSITIONS, retry_on=["no-answer", "busy", "machine", "abandoned"],
                                      hours_start=PhoneSettings.load().hours_start, hours_end=PhoneSettings.load().hours_end)
    audit(request, "create", "dialer:campaign", c.pk, None, {"name": c.name})
    return Response(camp_json(c, True))


@api_view(["GET", "PATCH", "DELETE"])
def campaign(request, cid):
    c = DialerCampaign.objects.filter(pk=cid).first()
    if not c:
        return err("Not found", 404)
    if request.method == "GET":
        if not (request.user.has_area("dialer") or can_agent(request.user, c)):
            return err("You don't have access to this campaign.", 403)
        return Response(camp_json(c, True) | {"stats": D.stats(c)})
    if (r := need(request, "dialer")):
        return r
    if request.method == "DELETE":
        if c.sessions.exclude(state="offline").exists():
            return err("Agents are still dialing on this campaign. Pause it and let them sign out first.")
        audit(request, "delete", "dialer:campaign", c.pk, {"name": c.name})
        c.delete()
        return Response({"ok": True})
    d = request.data.dict() if hasattr(request.data, "dict") else dict(request.data)
    return save_campaign(request, c, d)


def save_campaign(request, c, d):
    """Apply changes d to campaign c with every check the campaign form gets. Also used by the AI set-up call."""
    if (r := _check_ai(request, c, d)):
        return r
    for k, typ in CAMP_FIELDS.items():
        if k in d:
            v = d[k]
            if k in ("max_abandon_pct", "ai_email_tpl", "ai_email_from", "nonconsent_campaign_id", "ai_book_user_id") and (v in ("", None)):
                v = None
            elif v is not None and typ in (float, int):
                try:
                    v = typ(v)
                except (TypeError, ValueError):
                    return err(f"{k.replace('_', ' ')} must be a number.")
            setattr(c, k, v)
    if "provider" in d:
        c.provider = PhoneProvider.objects.filter(pk=d["provider"]).first() if d["provider"] else None
    if "agents" in d:
        c.agents.set(User.objects.filter(pk__in=[int(x) for x in d["agents"] if str(x).isdigit()]))
    if c.mode not in dict(DialerCampaign.MODES):
        return err("Pick a dialing mode.")
    if c.nonconsent_campaign_id and (c.nonconsent_campaign_id == c.pk or not DialerCampaign.objects.filter(pk=c.nonconsent_campaign_id).exclude(mode__in=["ai", "broadcast"]).exists()):
        return err("Leads without consent can only move to a campaign that people call (not AI or broadcast).")
    if c.mode == "broadcast" and not (c.bc_message_text.strip() or c.bc_message_url.strip()) and not c.bc_voicemail_only:
        return err("Write or link the message people hear.")
    if c.mode == "broadcast" and c.bc_voicemail_only and not (c.vm_drop_text.strip() or c.vm_drop_url.strip()):
        return err("Write or link the voicemail message.")
    if c.ai_transfer_to == "number" and not c.ai_transfer_number:
        return err("Enter the phone number the AI should transfer calls to.")
    c.save()
    audit(request, "update", "dialer:campaign", c.pk, None, {k: v for k, v in d.items() if k not in ("script", "ai_script")})
    return Response(camp_json(c, True) | {"stats": D.stats(c)})


@api_view(["POST"])
def campaign_leads(request, cid):
    """Add leads to the campaign's queue.
    Body: {groups: [{id, name, leadIds: [...]}, ...], replace: false} to load one or more Lead Groups, in order,
    or {leadIds: [...], replace: false, groupId, groupName} for a single list (the Leads page's "Add to dialer")."""
    if (r := need(request, "dialer")):
        return r
    c = DialerCampaign.objects.filter(pk=cid).first()
    if not c:
        return err("Not found", 404)
    d = request.data
    groups = d.get("groups")
    if not isinstance(groups, list):
        gid = d.get("groupId")
        groups = [{"id": gid if gid is not None else "picked", "name": d.get("groupName") or ("All leads" if gid == "" else "Picked on the Leads page"),
                   "leadIds": d.get("leadIds") or []}]
    if d.get("replace"):
        c.queue.exclude(status__in=["dialing", "connected"]).delete()
        c.lead_groups = []
    have = set(c.queue.values_list("lead_id", flat=True))
    before = set(have)
    asked = set()
    added = no_phone = 0
    now = timezone.now().isoformat()
    loaded = list(c.lead_groups or [])
    for g in groups:
        gid = str(g.get("id") if g.get("id") not in (None, "") else "all")[:80]
        gname = (g.get("name") or "All leads")[:150]
        ids = [str(x) for x in g.get("leadIds") or []]
        asked.update(ids)
        order = {rid: i for i, rid in enumerate(ids)}
        recs = sorted(Record.objects.filter(collection="leads", rid__in=ids), key=lambda r: order.get(r.rid, 0))
        rows = []
        for rec in recs:  # keep the order the leads were given in
            if rec.rid in have:
                continue  # already queued (also when an earlier group in this same add had it)
            phones = S.lead_phones(rec.data, c.all_numbers)
            if not phones:
                no_phone += 1
                continue
            have.add(rec.rid)
            rows.append(DialerLead(campaign=c, lead_id=rec.rid, lead_name=(rec.data or {}).get("name", "")[:200], phones=phones, source_group=gid,
                                   phone=phones[0]["phone"], contact_name=phones[0]["name"][:150]))
        DialerLead.objects.bulk_create(rows, batch_size=500)
        added += len(rows)
        entry = next((x for x in loaded if x.get("id") == gid), None)
        if entry:
            entry.update(name=gname, at=now, added=int(entry.get("added") or 0) + len(rows))
        else:
            loaded.append({"id": gid, "name": gname, "at": now, "added": len(rows)})
        c.lead_group, c.lead_group_name = ("" if gid == "all" else gid), gname
    c.lead_groups = loaded
    c.save(update_fields=["lead_group", "lead_group_name", "lead_groups"])
    audit(request, "update", "dialer:campaign", c.pk, None, {"leadsAdded": added, "groups": [g.get("name") for g in groups]})
    return Response({"added": added, "noPhone": no_phone, "already": len(asked & before), "total": c.queue.count(),
                     "leadGroups": lead_groups_json(c)})


@api_view(["POST"])
def campaign_action(request, cid):
    if (r := need(request, "dialer")):
        return r
    c = DialerCampaign.objects.filter(pk=cid).first()
    if not c:
        return err("Not found", 404)
    a = request.data.get("action")
    if a == "start":
        if not c.provider or not c.provider.enabled or not P.get(c.provider).dialer:
            return err("Pick a phone provider that can dial (Twilio or Practice) for this campaign.")
        if not c.queue.exists():
            return err("Add leads to the campaign first.")
        nums = PhoneNumber.objects.filter(provider=c.provider, voice=True, dialer=True)
        if c.caller_ids:
            nums = nums.filter(pk__in=c.caller_ids)
        if not nums.exists():
            return err("No caller ID: mark at least one of this provider's numbers for the dialer under Admin > Phone.")
        c.status = "running"
    elif a == "pause":
        c.status = "paused"
    elif a == "finish":
        c.status = "done"
    elif a == "recycle":  # call the ones that ran out of attempts again
        n = c.queue.filter(status__in=["failed", "skipped"]).update(status="pending", attempts=0, next_at=None, phone_idx=0)
        return Response({"recycled": n})
    elif a == "reset":
        n = c.queue.exclude(status__in=["dialing", "connected", "dnc"]).update(status="pending", attempts=0, next_at=None, last_result="", phone_idx=0)
        return Response({"reset": n})
    elif a == "clear":
        n, _ = c.queue.exclude(status__in=["dialing", "connected"]).delete()
        c.lead_groups = []
        c.save(update_fields=["lead_groups"])
        return Response({"cleared": n})
    elif a == "removegroup":  # take one Lead Group's leads out of the queue (calls in progress stay)
        gid = str(request.data.get("group") or "")
        n, _ = c.queue.filter(source_group=gid).exclude(status__in=["dialing", "connected"]).delete()
        c.lead_groups = [g for g in c.lead_groups or [] if g.get("id") != gid]
        c.save(update_fields=["lead_groups"])
        audit(request, "update", "dialer:campaign", c.pk, None, {"groupRemoved": gid, "leadsRemoved": n})
        return Response({"removed": n, "leadGroups": lead_groups_json(c)})
    else:
        return err("Unknown action")
    c.save(update_fields=["status"])
    audit(request, a, "dialer:campaign", c.pk, None, {"status": c.status})
    return Response(camp_json(c, True) | {"stats": D.stats(c)})


@api_view(["GET"])
def campaign_queue(request, cid):
    if (r := need(request, "dialer")):
        return r
    c = DialerCampaign.objects.filter(pk=cid).first()
    if not c:
        return err("Not found", 404)
    qs = c.queue.all().order_by("status", "next_at", "id")
    if request.GET.get("status"):
        qs = qs.filter(status=request.GET["status"])
    q = (request.GET.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(lead_name__icontains=q) | Q(phone__contains="".join(ch for ch in q if ch.isdigit()) or q))
    off = int(request.GET.get("offset") or 0)
    return Response({"total": qs.count(), "rows": [
        {"id": x.id, "leadId": x.lead_id, "leadName": x.lead_name, "contact": x.contact_name, "phone": x.phone, "pretty": S.pretty(x.phone),
         "status": x.status, "statusLabel": x.get_status_display(), "attempts": x.attempts, "nextAt": iso(x.next_at),
         "lastResult": x.last_result, "lastDisposition": x.last_disposition, "tz": S.tz_of(x.phone)} for x in qs[off:off + 100]]})


@api_view(["PATCH", "DELETE"])
def queue_item(request, qid):
    if (r := need(request, "dialer")):
        return r
    x = DialerLead.objects.filter(pk=qid).first()
    if not x:
        return err("Not found", 404)
    if request.method == "DELETE":
        x.delete()
        return Response({"ok": True})
    d = request.data
    if "status" in d and d["status"] in dict(DialerLead.STATUSES):
        x.status = d["status"]
    if "nextAt" in d:
        x.next_at = datetime.datetime.fromisoformat(d["nextAt"]) if d["nextAt"] else None
        if x.next_at and timezone.is_naive(x.next_at):
            x.next_at = timezone.make_aware(x.next_at)
    if "priority" in d:
        x.priority = int(d["priority"] or 0)
    x.save()
    return Response({"ok": True})


# ---------------- agent ----------------
def my_session(request):
    return AgentSession.objects.select_related("campaign", "campaign__provider", "current_call", "current_lead").filter(
        user=request.user).exclude(state="offline").first()


def agent_json(s):
    if not s:
        return {"state": "offline"}
    c = s.campaign
    lead = None
    dl = s.current_lead
    if dl:
        rec = Record.objects.filter(collection="leads", rid=dl.lead_id).first()
        lead = {"id": dl.lead_id, "name": dl.lead_name, "contact": dl.contact_name, "phone": dl.phone, "pretty": S.pretty(dl.phone),
                "attempts": dl.attempts, "lastDisposition": dl.last_disposition, "tz": S.tz_of(dl.phone),
                "region": S.region_of(dl.phone), "phones": dl.phones, "data": strip_hidden(s.user, rec.data) if rec else {}}
    call = s.current_call
    st = D.stats(c)
    mine = Call.objects.filter(agent=s)
    return {"session": s.id, "state": s.state, "stateLabel": s.get_state_display(), "since": iso(s.since), "pauseReason": s.pause_reason,
            "pauseAfter": s.pause_after, "wrapUntil": iso(s.wrap_until), "campaign": camp_json(c, True), "lead": lead,
            "call": call_json(call) if call else None, "provider": c.provider.kind if c.provider else "",
            "me": {"calls": s.calls, "talk": s.talk_secs, "started": iso(s.started_at),
                   "dispositions": list(mine.exclude(disposition="").values("disposition").annotate(n=Count("id")).order_by("-n"))},
            "stats": {k: st[k] for k in ("dialed", "connected", "abandonRate", "due", "agents", "answerRate", "ratio")},
            "progress": quick_progress(c) if c.quick else None}


FINISHED = ["done", "skipped", "failed", "dnc"]


def quick_progress(c):
    """A Start-calling list: how far along it is, for the call bar's "12 of 250"."""
    q = c.queue
    return {"total": q.count(), "finished": q.filter(status__in=FINISHED).count()}


def quick_done(c):
    """The leads already called on a Start-calling list and how each went, so the list can mark them."""
    out = {}
    for lead_id, disp, result, status in c.queue.filter(status__in=FINISHED).exclude(lead_id="").values_list(
            "lead_id", "last_disposition", "last_result", "status"):
        r = disp or result or status
        out[lead_id] = (r.replace("-", " ").capitalize() if r == r.lower() else r)[:40]  # "no-answer" -> "No answer"
    return out


@api_view(["GET"])
def agent(request):
    s = my_session(request)
    if s:
        AgentSession.objects.filter(pk=s.pk).update(last_seen=timezone.now())
        if s.campaign.mode == "preview" and s.state == "ready" and not s.current_lead_id and s.campaign.status == "running":
            D.preview_next(s)
            s.refresh_from_db()
    j = agent_json(s)
    if s and s.campaign.quick and request.GET.get("done"):
        j["doneLeads"] = quick_done(s.campaign)
    return Response(j)


@api_view(["POST"])
def agent_join(request):
    u = request.user
    c = DialerCampaign.objects.filter(pk=request.data.get("campaign")).select_related("provider").first()
    if not c:
        return err("Pick a campaign.")
    if not can_agent(u, c):
        return err("You're not an agent on this campaign.", 403)
    if c.status != "running":
        return err("This campaign isn't running. A manager needs to start it.")
    for old in AgentSession.objects.filter(user=u).exclude(state="offline"):
        D.leave(old)
    practice = c.provider and c.provider.kind == "practice"
    s = AgentSession.objects.create(user=u, campaign=c, state="ready" if practice else "connecting", last_seen=timezone.now(),
                                    idle_since=timezone.now())
    return Response(agent_json(s))


@api_view(["POST"])
def agent_state(request):
    s = my_session(request)
    if not s:
        return Response({"state": "offline"})
    a = request.data.get("action")
    if a == "leave":
        D.leave(s)
        return Response({"state": "offline"})
    if a == "ready" and s.state in ("paused", "connecting") and (s.state != "connecting" or s.campaign.provider.kind == "practice"):
        s.state, s.pause_reason, s.since, s.idle_since = "ready", "", timezone.now(), timezone.now()
    elif a == "pause":
        if s.state in ("ready",):
            if s.current_lead_id and s.current_lead.status == "preview":
                DialerLead.objects.filter(pk=s.current_lead_id).update(status="pending", held_by=None)
                s.current_lead = None
            s.state, s.since = "paused", timezone.now()
        else:
            s.pause_after = True  # pause after this call
        s.pause_reason = (request.data.get("reason") or "Break")[:60]
    elif a == "pause_after":
        s.pause_after = bool(request.data.get("value", True))
    s.save()
    return Response(agent_json(s))


QUICK_MAX = 1000


@api_view(["POST"])
def quick_list(request):
    """Start calling: dial the leads (or the calls) in the list, in its order, one at a time, with this person as the caller.
    Body: {leadIds: [...]} from the Leads list, or {calls: {the Calls list filters}} from the Calls list."""
    from core.access import lead_scope
    u = request.user
    if u.role == User.Role.VIEWER and not u.is_superuser:
        return err("View-only users can't make calls.", 403)
    p = S.default_provider("dialer")
    if not p:
        return err("Connect a phone provider that can run the dialer first (Admin > Phone).")
    if not PhoneNumber.objects.filter(provider=p, voice=True, dialer=True).exists():
        return err("No caller ID: mark at least one number for the dialer under Admin > Phone.")
    d = request.data
    rows = []
    if d.get("calls") is not None:
        g = d.get("calls") if isinstance(d.get("calls"), dict) else {}
        qs = filter_calls(request, calls_scope(request), g)
        seen = set()
        for call in qs[:QUICK_MAX * 3]:
            n = call.to_number if call.direction == "out" else call.from_number
            n = S.norm(n)
            if not n or n in seen:
                continue
            seen.add(n)
            rows.append({"lead_id": call.lead_id or "", "lead_name": call.lead_name or "", "phones": [{"phone": n, "name": call.contact_name or ""}]})
            if len(rows) >= QUICK_MAX:
                break
        what = "calls"
    else:
        ids = [str(x) for x in d.get("leadIds") or []][:QUICK_MAX]
        order = {rid: i for i, rid in enumerate(ids)}
        recs = Record.objects.filter(Q(collection="leads") & lead_scope(u), rid__in=ids)
        for rec in sorted(recs, key=lambda r: order.get(r.rid, 0)):
            phones = S.lead_phones(rec.data, False)
            if phones:
                rows.append({"lead_id": rec.rid, "lead_name": (rec.data or {}).get("name", ""), "phones": phones})
        what = "leads"
    if not rows:
        return err("None of these have a phone number to call.")
    DialerCampaign.objects.filter(quick=True, owner=u, status="running").update(status="done")
    ps = PhoneSettings.load()
    name = (str(d.get("name") or "").strip() or f"Calling {len(rows)} {what}")[:120]
    c = DialerCampaign.objects.create(
        name=f"{name} · {timezone.localtime():%b %-d, %-I:%M %p}"[:150], owner=u, provider=p, mode="power", quick=True, status="running",
        dispositions=DEFAULT_DISPOSITIONS, retry_on=[], max_attempts=1, amd=False, all_numbers=False, wrap_secs=0,
        calling_hours=True, hours_start=ps.hours_start, hours_end=ps.hours_end)
    c.agents.set([u])
    DialerLead.objects.bulk_create([DialerLead(campaign=c, lead_id=r["lead_id"], lead_name=r["lead_name"][:200], phones=r["phones"],
                                               phone=r["phones"][0]["phone"], contact_name=(r["phones"][0].get("name") or "")[:150])
                                    for r in rows], batch_size=500)
    audit(request, "create", "dialer:campaign", c.pk, None, {"name": c.name, "quick": True, "queued": len(rows)})
    for old in AgentSession.objects.filter(user=u).exclude(state="offline"):
        D.leave(old)
    practice = p.kind == "practice"
    s = AgentSession.objects.create(user=u, campaign=c, state="ready" if practice else "connecting", last_seen=timezone.now(),
                                    idle_since=timezone.now())
    return Response({**agent_json(s), "queued": len(rows), "skippedNoPhone": max(0, len(d.get("leadIds") or []) - len(rows)) if what == "leads" else 0})


@api_view(["POST"])
def agent_skip(request):
    s = my_session(request)
    if not s:
        return err("You're not dialing.")
    if s.state not in ("reserved", "on_call", "wrap") and not (s.state == "ready" and s.current_lead_id):
        return err("There's nothing to skip right now.")
    D.skip(s, request.user)
    s.refresh_from_db()
    return Response(agent_json(s))


@api_view(["POST"])
def agent_dispose(request):
    s = my_session(request)
    if not s or s.state not in ("wrap", "on_call"):
        return err("There's no call to wrap up.")
    d = request.data
    if s.state == "on_call" and s.current_call_id:
        call = s.current_call
        if call.provider and call.provider.kind == "twilio" and call.sid:
            P.get(call.provider).hangup(call.sid)
        D.ended(call, "completed")
        s.refresh_from_db()
    cb = None
    if d.get("callbackAt"):
        cb = datetime.datetime.fromisoformat(d["callbackAt"])
        if timezone.is_naive(cb):
            cb = timezone.make_aware(cb)
    D.dispose(s, d.get("disposition") or "", d.get("notes") or "", cb, bool(d.get("pauseAfter")), request.user)
    s.refresh_from_db()
    return Response(agent_json(s))


@api_view(["POST"])
def agent_hangup(request):
    s = my_session(request)
    if not s or not s.current_call_id:
        return err("You're not on a call.")
    call = s.current_call
    if call.provider and call.provider.kind == "twilio" and call.sid:
        P.get(call.provider).hangup(call.sid)
    D.ended(call, "completed")
    s.refresh_from_db()
    return Response(agent_json(s))


@api_view(["POST"])
def agent_preview(request):
    """Preview mode: dial the lead on screen, or skip it."""
    s = my_session(request)
    if not s or s.campaign.mode != "preview":
        return err("Not in a preview campaign.")
    dl = s.current_lead
    if request.data.get("action") == "skip":
        if dl:
            dl.status, dl.held_by, dl.last_result = "skipped", None, "skipped by agent"
            dl.save()
            s.current_lead = None
            s.save(update_fields=["current_lead"])
            D.preview_next(s)
        s.refresh_from_db()
        return Response(agent_json(s))
    if not dl or s.state != "ready":
        return err("Nothing to dial.")
    if request.data.get("phone"):
        n = S.norm(request.data["phone"])
        if n in [x["phone"] for x in dl.phones]:
            dl.phone = n
            dl.save(update_fields=["phone"])
    D.place(s.campaign, dl, session=s)
    s.refresh_from_db()
    return Response(agent_json(s))


# ---------------- supervisor ----------------
@api_view(["GET"])
def monitor(request):
    if (r := need(request, "dialer")):
        return r
    cid = request.GET.get("campaign")
    camps = DialerCampaign.objects.filter(status__in=["running", "paused"]) if not cid else DialerCampaign.objects.filter(pk=cid)
    out = []
    for c in camps:
        sessions = []
        for s in c.sessions.exclude(state="offline").select_related("user", "current_call", "current_lead"):
            sessions.append({"id": s.id, "user": s.user.display_name, "state": s.state, "stateLabel": s.get_state_display(), "since": iso(s.since),
                             "pauseReason": s.pause_reason, "calls": s.calls, "talk": s.talk_secs, "lead": s.current_lead.lead_name if s.current_lead else "",
                             "phone": S.pretty(s.current_lead.phone) if s.current_lead else "", "canListen": bool(s.agent_call_sid),
                             "lastSeen": iso(s.last_seen)})
        live = [call_json(x) for x in Call.objects.filter(campaign=c, kind="dialer", ended_at__isnull=True)
                .select_related("user", "campaign").prefetch_related("ai_calls")[:50]]
        out.append({"campaign": camp_json(c), "stats": D.stats(c), "agents": sessions, "live": live})
    recent = (Call.objects.filter(kind="dialer", campaign__in=camps).select_related("user", "campaign").prefetch_related("ai_calls")
              .exclude(status__in=["queued", "ringing"])[:25])
    from aicalls.models import AICall
    tests = AICall.objects.filter(kind="test", ended_at__isnull=True, started_at__gte=timezone.now() - datetime.timedelta(hours=1))
    ai_tests = [{"id": a.id, "phone": S.pretty(a.phone), "user": a.user.display_name if a.user else "", "status": a.status,
                 "transcript": a.transcript[-6:], "at": iso(a.started_at)} for a in tests.select_related("user")[:10]]
    return Response({"campaigns": out, "recent": [call_json(x) for x in recent], "aiTests": ai_tests})


@api_view(["POST"])
def monitor_force(request, sid):
    if (r := need(request, "dialer")):
        return r
    s = AgentSession.objects.filter(pk=sid).exclude(state="offline").first()
    if not s:
        return err("That agent isn't dialing.")
    a = request.data.get("action")
    if a == "logout":
        D.leave(s)
    elif a == "pause":
        if s.state == "ready":
            s.state, s.pause_reason, s.since = "paused", "Paused by manager", timezone.now()
        else:
            s.pause_after = True
        s.save()
    audit(request, a or "force", "dialer:agent", s.pk, None, {"user": s.user.display_name})
    return Response({"ok": True})


@api_view(["GET"])
def report(request):
    """Dialer and phone results for a date range, by agent and by disposition."""
    if not (request.user.has_area("dialer") or request.user.has_area("calls")):
        return err("You don't have access to phone reports.", 403)
    g = request.GET
    since = g.get("since") or (timezone.localdate() - datetime.timedelta(days=6)).isoformat()
    until = g.get("until") or timezone.localdate().isoformat()
    qs = Call.objects.filter(started_at__date__gte=since, started_at__date__lte=until).exclude(kind__in=["monitor", "agent"])
    if g.get("campaign"):
        qs = qs.filter(campaign_id=g["campaign"])
    from django.db.models import Sum
    agents = []
    for u in User.objects.filter(pk__in=qs.values("user")):
        mine = qs.filter(user=u)
        agents.append({"user": u.display_name, "calls": mine.count(), "connected": mine.filter(answered_at__isnull=False).count(),
                       "talk": mine.aggregate(t=Sum("duration"))["t"] or 0,
                       "dispositions": {r["disposition"]: r["n"] for r in mine.exclude(disposition="").values("disposition").annotate(n=Count("id"))}})
    days = {}
    for c in qs.values("started_at__date").annotate(n=Count("id"), conn=Count("id", filter=Q(answered_at__isnull=False))).order_by("started_at__date"):
        days[str(c["started_at__date"])] = {"calls": c["n"], "connected": c["conn"]}
    dispo = list(qs.exclude(disposition="").values("disposition").annotate(n=Count("id")).order_by("-n"))
    status = list(qs.values("status").annotate(n=Count("id")).order_by("-n"))
    sms = Sms.objects.filter(at__date__gte=since, at__date__lte=until)
    return Response({"since": since, "until": until, "total": qs.count(), "connected": qs.filter(answered_at__isnull=False).count(),
                     "talk": qs.aggregate(t=Sum("duration"))["t"] or 0, "abandoned": qs.filter(status="abandoned").count(),
                     "agents": sorted(agents, key=lambda a: -a["calls"]), "days": days, "dispositions": dispo, "statuses": status,
                     "smsSent": sms.filter(direction="out").count(), "smsReceived": sms.filter(direction="in").count()})


# ================= transfers and conference calls =================
@api_view(["GET"])
def live_call(request):
    """The call I'm on now, who's in it, and who I could add."""
    from core.models import Team
    from . import rooms
    u = request.user
    c = rooms.active_call_for(u)
    people = [{"id": x.pk, "name": x.display_name or x.username} for x in User.objects.filter(is_active=True).exclude(pk=u.pk).order_by("first_name", "username")]
    teams = [{"id": t.pk, "name": t.name} for t in Team.objects.order_by("name")]
    return Response({"call": ({"id": c.id, "kind": c.kind, "lead": c.lead_name, "contact": c.contact_name,
                               "number": S.pretty(c.from_number if c.direction == "in" else c.to_number), **rooms.room_json(c)} if c else None),
                     "people": people, "teams": teams})


@api_view(["POST"])
def call_room(request, cid):
    """{action: add|transfer|hold|unhold|leave|remove, to: number|user:<id>|team:<id>, key}"""
    from . import rooms
    c = Call.objects.select_related("provider", "agent").filter(pk=cid).first()
    u = request.user
    if not c or not rooms.can_control(u, c):
        return err("Not found.", 404)
    d = request.data
    a = d.get("action")
    try:
        if a in ("add", "transfer"):
            if c.kind == "dialer" and a == "add":
                return err("On dialer calls you can transfer, but not add people. Use Transfer.")
            rooms.add(c, u, d.get("to"), transfer=(a == "transfer"))
            AuditLog.objects.create(user=u, action=a[:12], collection="calls", rid=str(c.pk), after={"to": str(d.get("to"))[:60]})
            if c.kind == "dialer":
                D.handed_on(c)  # the agent goes to wrap-up; the customer stays on with the new person
        elif a in ("hold", "unhold"):
            rooms.hold(c, a == "hold")
        elif a == "leave":
            rooms.leave(c)
        elif a == "remove":
            rooms.remove(c, d.get("key"))
        else:
            return err("Unknown action.")
    except rooms.RoomError as e:
        return err(str(e))
    except P.ProviderError as e:
        return err(str(e))
    c.refresh_from_db()
    return Response({"ok": True, **rooms.room_json(c)})
