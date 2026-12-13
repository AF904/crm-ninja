"""The Admin screen's API: overview, audit log (with restore), raw records,
and a data browser for every table (what Django's /admin/ did, but inside the CRM).

Each part belongs to an Admin area (see core.models.ADMIN_AREAS). Owners and Admins
have every area; anyone else only the areas ticked for them on the Users page."""
import datetime
import json

from django.apps import apps
from django.db import connection, models
from django.db.models import Q
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import AuditLog, Record, User

PAGE = 50


def denied(area):
    return Response({"detail": "You don't have access to this part of Admin."}, status=403)


def _audit(request, action, collection, rid, before, after):
    AuditLog.objects.create(user=request.user, action=action, collection=collection, rid=rid, before=before, after=after)


# ---------------- data browser registry ----------------
# key: (app.Model, area, group, label, list columns, search fields, editable fields, can delete)
TABLES = [
    ("users", "core.User", "users", "People", "Users", ["username", "name", "email", "role", "is_active", "last_login"], ["username", "name", "email"], ["name", "email"], False),
    ("teams", "core.Team", "users", "People", "Teams", ["name"], ["name"], ["name"], True),
    ("audit", "core.AuditLog", "audit", "CRM", "Audit log", ["at", "user", "action", "collection", "rid"], ["collection", "rid", "action"], [], False),
    ("records", "core.Record", "records", "CRM", "Records", ["collection", "rid", "owner", "updated_at"], ["rid", "collection"], [], True),
    ("configs", "core.Config", "settings", "CRM", "Settings rows", ["key", "reps_see_unassigned", "updated_at"], ["key"], ["reps_see_unassigned"], False),
    ("mail_accounts", "mail.MailAccount", "email", "Email", "Mail accounts", ["email", "label", "provider", "user", "shared", "last_sync", "last_error"], ["email", "label", "username"], ["label", "from_name", "shared", "sync_enabled", "daily_limit"], True),
    ("mail_settings", "mail.MailSettings", "email", "Email", "Mail settings", ["company", "mailing_address", "worker_seen"], [], ["company", "mailing_address", "footer_html"], False),
    ("templates", "mail.Template", "email", "Email", "Templates", ["name", "category", "subject", "owner", "shared", "updated_at"], ["name", "subject", "category"], ["name", "category", "subject", "shared"], True),
    ("campaigns", "mail.Campaign", "email", "Email", "Campaigns", ["name", "kind", "status", "owner", "account", "per_hour", "start_at"], ["name"], ["name", "status", "per_hour", "start_at", "stop_on_reply"], True),
    ("enrollments", "mail.Enrollment", "email", "Email", "Enrollments", ["campaign", "email", "name", "step", "status", "next_at"], ["email", "name", "lead_id"], ["status", "next_at"], True),
    ("messages", "mail.Message", "email", "Email", "Messages", ["date", "direction", "folder", "from_addr", "subject", "account", "opens", "error"], ["subject", "from_addr", "snippet"], ["folder", "read", "starred"], True),
    ("suppressions", "mail.Suppression", "email", "Email", "Suppressions", ["email", "reason", "note", "created_at"], ["email", "reason", "note"], ["reason", "note"], True),
    ("providers", "phone.PhoneProvider", "phone", "Phone", "Providers", ["name", "kind", "enabled", "is_default", "last_error"], ["name"], ["name", "enabled"], True),
    ("numbers", "phone.PhoneNumber", "phone", "Phone", "Phone numbers", ["number", "label", "provider", "voice", "sms", "dialer"], ["number", "label"], ["label", "voice", "sms", "dialer"], True),
    ("phone_settings", "phone.PhoneSettings", "phone", "Phone", "Phone settings", None, [], None, False),
    ("dnc", "phone.DncEntry", "phone", "Phone", "Do Not Call list", ["number", "reason", "source", "added_by", "at"], ["number", "reason"], ["reason"], True),
    ("calls", "phone.Call", "calls", "Phone", "Calls", ["started_at", "direction", "from_number", "to_number", "user", "status", "duration", "disposition"], ["from_number", "to_number", "lead_name", "disposition", "notes"], ["disposition", "notes"], True),
    ("sms", "phone.Sms", "calls", "Phone", "Texts", ["at", "direction", "from_number", "to_number", "user", "status", "body"], ["from_number", "to_number", "body"], [], True),
    ("dialer_campaigns", "phone.DialerCampaign", "dialer", "Dialer", "Dialer campaigns", ["name", "mode", "status", "dial_ratio", "max_abandon_pct", "updated_at"], ["name"], ["name", "status"], True),
    ("dialer_leads", "phone.DialerLead", "dialer", "Dialer", "Dialer queue", ["campaign", "lead_name", "phone", "status", "attempts", "next_at", "last_disposition"], ["lead_name", "phone", "lead_id"], ["status", "next_at"], True),
    ("agent_sessions", "phone.AgentSession", "dialer", "Dialer", "Agent sessions", ["user", "campaign", "state", "since", "calls", "talk_secs"], [], ["state"], True),
    ("ai_settings", "aicalls.AISettings", "ai", "AI calling", "AI calling settings", ["key", "mistral_last_check", "anthropic_last_check", "updated_at"], [], [], False),
]
TBL = {t[0]: t for t in TABLES}
SECRET_HINTS = ("_enc", "password", "secret", "token")


def _model(spec):
    try:
        return apps.get_model(spec)
    except LookupError:
        return None


def _fields(model):
    return [f for f in model._meta.concrete_fields if not any(h in f.name for h in SECRET_HINTS)]


def _val(obj, f):
    v = getattr(obj, f.attname if isinstance(f, models.ForeignKey) else f.name)
    if isinstance(f, models.ForeignKey):
        if v is None:
            return None
        rel = getattr(obj, f.name, None)
        return {"id": v, "label": str(rel) if rel is not None else str(v)}
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.isoformat()
    if isinstance(v, (dict, list, str, int, float, bool)) or v is None:
        return v
    return str(v)


def _kind(f):
    if isinstance(f, models.BooleanField):
        return "bool"
    if isinstance(f, (models.IntegerField, models.FloatField, models.DecimalField)):
        return "number"
    if isinstance(f, models.JSONField):
        return "json"
    if isinstance(f, models.DateTimeField):
        return "datetime"
    if isinstance(f, models.ForeignKey):
        return "fk"
    if isinstance(f, models.TextField):
        return "text"
    if f.choices:
        return "choice"
    return "string"


def _field_meta(f, editable):
    d = {"k": f.name, "n": (f.verbose_name or f.name).capitalize(), "kind": _kind(f), "edit": f.name in editable,
         "help": str(f.help_text or "")}
    if f.choices:
        d["choices"] = [[str(a), str(b)] for a, b in f.choices]
    return d


@api_view(["GET"])
def tables(request):
    u = request.user
    out = []
    for key, spec, area, group, label, *_ in TABLES:
        m = _model(spec)
        if m is None or not u.has_area(area):
            continue
        out.append({"key": key, "group": group, "label": label, "area": area, "count": m.objects.count()})
    return Response(out)


def _spec(request, key):
    t = TBL.get(key)
    if not t:
        return None, None, Response({"detail": "Unknown table."}, status=404)
    m = _model(t[1])
    if m is None:
        return None, None, Response({"detail": "Unknown table."}, status=404)
    if not request.user.has_area(t[2]):
        return None, None, denied(t[2])
    return t, m, None


def _editable(t, m):
    if t[7] is None:  # all plain fields except ids and timestamps
        return {f.name for f in _fields(m) if not f.primary_key and not isinstance(f, models.ForeignKey)
                and not getattr(f, "auto_now", False) and not getattr(f, "auto_now_add", False) and f.editable}
    return set(t[7])


@api_view(["GET"])
def table_rows(request, key):
    t, m, err = _spec(request, key)
    if err:
        return err
    fields = _fields(m)
    cols = t[5] or [f.name for f in fields if not isinstance(f, (models.JSONField, models.TextField))][:7]
    qs = m.objects.all()
    q = (request.GET.get("q") or "").strip()
    if q:
        cond = Q()
        for s in t[6]:
            cond |= Q(**{s + "__icontains": q})
        if q.isdigit():
            cond |= Q(pk=int(q))
        qs = qs.filter(cond)
    for f in fields:  # simple equality filters: ?f.status=failed
        v = request.GET.get("f." + f.name)
        if v not in (None, ""):
            if isinstance(f, models.BooleanField):
                v = v in ("1", "true", "yes")
            qs = qs.filter(**{f.attname if isinstance(f, models.ForeignKey) else f.name: v})
    order = request.GET.get("sort") or ("-" + m._meta.pk.name)
    if order.lstrip("-") in {f.name for f in fields}:
        qs = qs.order_by(order)
    total = qs.count()
    off = max(0, int(request.GET.get("offset") or 0))
    fmap = {f.name: f for f in fields}
    rows = [{"id": o.pk, "label": str(o)[:140], "cells": {c: _val(o, fmap[c]) for c in cols if c in fmap}}
            for o in qs.select_related(*[f.name for f in fields if isinstance(f, models.ForeignKey)])[off:off + PAGE]]
    filters = [{"k": f.name, "n": str(f.verbose_name).capitalize(), "choices": [[str(a), str(b)] for a, b in f.choices]}
               for f in fields if f.choices][:4]
    filters += [{"k": f.name, "n": str(f.verbose_name).capitalize(), "choices": [["1", "Yes"], ["0", "No"]]}
                for f in fields if isinstance(f, models.BooleanField)][:3]
    return Response({"key": key, "label": t[4], "cols": [{"k": c, "n": str(fmap[c].verbose_name).capitalize() if c in fmap else c} for c in cols],
                     "rows": rows, "total": total, "offset": off, "page": PAGE, "canDelete": t[8], "filters": filters})


@api_view(["GET", "PATCH", "DELETE"])
def table_row(request, key, pk):
    t, m, err = _spec(request, key)
    if err:
        return err
    o = m.objects.filter(pk=pk).first()
    if not o:
        return Response({"detail": "Not found"}, status=404)
    editable = _editable(t, m)
    fields = _fields(m)
    if request.method == "GET":
        return Response({"id": o.pk, "label": str(o), "fields": [_field_meta(f, editable) for f in fields],
                         "values": {f.name: _val(o, f) for f in fields}, "canDelete": t[8]})
    before = {f.name: _val(o, f) for f in fields}
    if request.method == "DELETE":
        if not t[8]:
            return Response({"detail": "This can't be deleted here."}, status=400)
        o.delete()
        _audit(request, "delete", "admin:" + key, str(pk), before, None)
        return Response({"ok": True})
    changed = {}
    fmap = {f.name: f for f in fields}
    for k, v in (request.data or {}).items():
        if k not in editable or k not in fmap:
            continue
        f = fmap[k]
        if isinstance(f, models.JSONField) and isinstance(v, str):
            try:
                v = json.loads(v)
            except ValueError:
                return Response({"detail": f"{f.verbose_name} isn't valid JSON."}, status=400)
        if isinstance(f, models.DateTimeField) and v:
            v = datetime.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
            if timezone.is_naive(v):
                v = timezone.make_aware(v)
        if v == "" and f.null:
            v = None
        setattr(o, k, v)
        changed[k] = v
    try:
        o.full_clean(exclude=[f.name for f in fields if f.name not in changed])
    except Exception as e:  # ValidationError
        msgs = getattr(e, "messages", None) or [str(e)]
        return Response({"detail": " ".join(msgs)}, status=400)
    o.save()
    _audit(request, "update", "admin:" + key, str(pk), {k: before.get(k) for k in changed}, {k: _val(o, fmap[k]) for k in changed})
    return Response({"ok": True})


# ---------------- overview ----------------
@api_view(["GET"])
def overview(request):
    u = request.user
    if not u.areas:
        return denied("any")
    now = timezone.now()
    day = now - datetime.timedelta(days=1)
    out = {"areas": u.areas, "now": now.isoformat(), "cards": [], "health": []}
    cards = out["cards"]
    by = dict(Record.objects.values_list("collection").annotate(n=models.Count("id")))
    cards += [{"n": "Leads", "v": by.get("leads", 0)}, {"n": "Tasks", "v": by.get("tasks", 0)},
              {"n": "Activities", "v": by.get("activities", 0)}, {"n": "Lead Groups", "v": by.get("views", 0)},
              {"n": "Active users", "v": User.objects.filter(is_active=True).count()},
              {"n": "Changes (24h)", "v": AuditLog.objects.filter(at__gte=day).count()}]
    M = _model("mail.Message")
    if M and u.has_area("email"):
        cards += [{"n": "Emails sent (24h)", "v": M.objects.filter(direction="out", folder="sent", sent_at__gte=day).count()},
                  {"n": "Emails waiting", "v": M.objects.filter(folder__in=["outbox", "scheduled"]).count()},
                  {"n": "Emails failed", "v": M.objects.filter(folder="failed").count(), "warn": True}]
        A = _model("mail.MailAccount")
        for a in A.objects.exclude(last_error=""):
            out["health"].append({"level": "warn", "text": f"Mailbox {a.email}: {a.last_error[:160]}", "go": "email/accounts"})
    Call = _model("phone.Call")
    if Call and (u.has_area("calls") or u.has_area("dialer") or u.has_area("phone")):
        cards += [{"n": "Calls (24h)", "v": Call.objects.filter(started_at__gte=day).count()},
                  {"n": "Texts (24h)", "v": _model("phone.Sms").objects.filter(at__gte=day).count()},
                  {"n": "Agents dialing now", "v": _model("phone.AgentSession").objects.exclude(state="offline").count()}]
        P = _model("phone.PhoneProvider")
        if not P.objects.filter(enabled=True).exists():
            out["health"].append({"level": "info", "text": "No phone provider is connected yet. Add Twilio or voip.ms to make calls and send texts.", "go": "admin/phone"})
        for p in P.objects.exclude(last_error=""):
            out["health"].append({"level": "warn", "text": f"Phone provider {p.name}: {p.last_error[:160]}", "go": "admin/phone"})
    try:
        from mail.models import MailSettings
        hb = MailSettings.get().worker_seen
    except Exception:
        hb = None
    try:
        from phone.models import PhoneSettings
        phb = PhoneSettings.load().worker_seen
    except Exception:
        phb = None
    for name, seen in (("Email worker", hb), ("Phone & dialer worker", phb)):
        if seen is None:
            continue
        seen_dt = seen if isinstance(seen, datetime.datetime) else datetime.datetime.fromisoformat(str(seen))
        ok = (now - seen_dt).total_seconds() < 180
        out["health"].append({"level": "ok" if ok else "bad", "text": f"{name} {'is running' if ok else 'has not checked in since ' + seen_dt.strftime('%b %d %H:%M')}"})
    if connection.vendor == "postgresql":
        with connection.cursor() as c:
            c.execute("select pg_database_size(current_database())")
            out["dbSize"] = c.fetchone()[0]
    return Response(out)


# ---------------- audit log ----------------
@api_view(["GET"])
def audit_list(request):
    if not request.user.has_area("audit"):
        return denied("audit")
    qs = AuditLog.objects.select_related("user")
    g = request.GET
    if g.get("user"):
        qs = qs.filter(user_id=g["user"])
    if g.get("collection"):
        qs = qs.filter(collection=g["collection"])
    if g.get("action"):
        qs = qs.filter(action=g["action"])
    if g.get("rid"):
        qs = qs.filter(rid=g["rid"])
    if g.get("since"):
        qs = qs.filter(at__date__gte=g["since"])
    if g.get("until"):
        qs = qs.filter(at__date__lte=g["until"])
    q = (g.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(rid__icontains=q) | Q(after__icontains=q) | Q(before__icontains=q))
    total = qs.count()
    off = max(0, int(g.get("offset") or 0))
    rows = []
    for r in qs[off:off + PAGE]:
        d = r.after if isinstance(r.after, dict) else r.before if isinstance(r.before, dict) else {}
        rows.append({"id": r.id, "at": r.at.isoformat(), "user": r.user.display_name if r.user else "", "action": r.action,
                     "collection": r.collection, "rid": r.rid, "name": str(d.get("name") or d.get("text") or d.get("username") or "")[:80],
                     "fields": _changed_keys(r.before, r.after)[:6]})
    return Response({"rows": rows, "total": total, "offset": off, "page": PAGE,
                     "collections": sorted(set(AuditLog.objects.values_list("collection", flat=True).distinct())),
                     "users": [{"id": x.id, "name": x.display_name} for x in User.objects.order_by("name")]})


def _changed_keys(a, b):
    if not isinstance(a, dict) or not isinstance(b, dict):
        return []
    return [k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]


@api_view(["GET"])
def audit_item(request, aid):
    if not request.user.has_area("audit"):
        return denied("audit")
    r = AuditLog.objects.select_related("user").filter(pk=aid).first()
    if not r:
        return Response({"detail": "Not found"}, status=404)
    restorable = r.collection in ("leads", "tasks", "activities", "views", "config") and r.before is not None
    return Response({"id": r.id, "at": r.at.isoformat(), "user": r.user.display_name if r.user else "", "action": r.action,
                     "collection": r.collection, "rid": r.rid, "before": r.before, "after": r.after,
                     "changed": _changed_keys(r.before, r.after), "restorable": restorable and request.user.has_area("records")})


@api_view(["POST"])
def audit_restore(request, aid):
    """Put a record (or the settings) back the way it was before this change."""
    if not (request.user.has_area("audit") and request.user.has_area("records")):
        return denied("records")
    r = AuditLog.objects.filter(pk=aid).first()
    if not r or r.before is None:
        return Response({"detail": "Nothing to restore for this entry."}, status=400)
    from . import access
    if r.collection == "config":
        row = access.settings_row()
        cur = row.data
        row.data = r.before
        row.save()
        _audit(request, "restore", "config", "main", cur, r.before)
        return Response({"ok": True})
    if r.collection not in ("leads", "tasks", "activities", "views"):
        return Response({"detail": "This kind of change can't be restored."}, status=400)
    rec = Record.objects.filter(collection=r.collection, rid=r.rid).first()
    cur = rec.data if rec else None
    data = r.before
    owner = None
    if r.collection == "leads" and str(data.get("owner") or "").isdigit():
        owner = User.objects.filter(pk=int(data["owner"])).first()
    if rec:
        rec.data = data
        rec.owner = owner if r.collection == "leads" else rec.owner
        rec.lead_id = str(data.get("leadId") or "")
        rec.save()
    else:
        Record.objects.create(collection=r.collection, rid=r.rid, data=data, owner=owner,
                              lead_id=str(data.get("leadId") or ""), created_by=request.user)
    _audit(request, "restore", r.collection, r.rid, cur, data)
    return Response({"ok": True})


# ---------------- raw records & settings ----------------
@api_view(["GET", "PUT", "DELETE"])
def raw_record(request, collection, rid):
    if not request.user.has_area("records"):
        return denied("records")
    rec = Record.objects.filter(collection=collection, rid=rid).first()
    if request.method == "GET":
        if not rec:
            return Response({"detail": "Not found"}, status=404)
        return Response({"collection": collection, "rid": rid, "data": rec.data, "owner": rec.owner_id,
                         "created_by": rec.created_by.display_name if rec.created_by else "",
                         "created_at": rec.created_at.isoformat(), "updated_at": rec.updated_at.isoformat(),
                         "history": [{"id": a.id, "at": a.at.isoformat(), "user": a.user.display_name if a.user else "", "action": a.action}
                                     for a in AuditLog.objects.filter(collection=collection, rid=rid).select_related("user")[:50]]})
    if not rec:
        return Response({"detail": "Not found"}, status=404)
    before = rec.data
    if request.method == "DELETE":
        rec.delete()
        _audit(request, "delete", collection, rid, before, None)
        return Response({"ok": True})
    data = request.data.get("data")
    if not isinstance(data, dict):
        return Response({"detail": "The record must be a JSON object."}, status=400)
    rec.data = data
    if collection == "leads":
        oid = str(data.get("owner") or "")
        rec.owner = User.objects.filter(pk=int(oid)).first() if oid.isdigit() else None
    rec.lead_id = str(data.get("leadId") or "")
    rec.save()
    _audit(request, "update", collection, rid, before, data)
    return Response({"ok": True})


@api_view(["GET"])
def raw_records(request):
    if not request.user.has_area("records"):
        return denied("records")
    g = request.GET
    qs = Record.objects.all().select_related("owner")
    if g.get("collection"):
        qs = qs.filter(collection=g["collection"])
    q = (g.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(rid__icontains=q) | Q(data__icontains=q))
    qs = qs.order_by("-updated_at")
    total = qs.count()
    off = max(0, int(g.get("offset") or 0))
    return Response({"total": total, "offset": off, "page": PAGE, "rows": [
        {"collection": r.collection, "rid": r.rid, "name": str((r.data or {}).get("name") or (r.data or {}).get("text") or "")[:100],
         "owner": r.owner.display_name if r.owner else "", "updated_at": r.updated_at.isoformat()} for r in qs[off:off + PAGE]]})
