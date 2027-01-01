import json
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.views.decorators.gzip import gzip_page
from django.db.models.expressions import RawSQL
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import access
from .models import AuditLog, Gone, Record, User

COLLECTIONS = {"leads", "tasks", "activities", "views"}


def user_json(u):
    return {"id": str(u.id), "name": u.display_name, "email": u.email, "role": u.role}


def audit(request, action, collection, rid, before, after):
    AuditLog.objects.create(user=request.user, action=action, collection=collection, rid=rid, before=before, after=after)


@login_required
@ensure_csrf_cookie
def app(request):
    """Serve the CRM screen (the same index.html as the hosted version)."""
    html = Path(settings.FRONTEND_INDEX).read_text(encoding="utf-8")
    return HttpResponse(html, headers={"Cache-Control": "no-store"})


@login_required
def email_js(request):
    """The email screens (only used by the full version)."""
    js = Path(settings.EMAIL_JS).read_text(encoding="utf-8")
    return HttpResponse(js, content_type="text/javascript; charset=utf-8", headers={"Cache-Control": "no-store"})


APP_FILES = {"admin.js": ("admin.js", "no-store"), "phone.js": ("phone.js", "no-store"), "calendar.js": ("calendar.js", "no-store"),
             "aiwriter.js": ("aiwriter.js", "no-store"),
             "twilio-voice.min.js": ("vendor/twilio-voice.min.js", "max-age=86400")}


@login_required
def app_file(request, name):
    """The Admin and Phone screens, and the Twilio browser phone library."""
    f = APP_FILES.get(name)
    if not f:
        return HttpResponse(status=404)
    js = (Path(settings.APP_DIR) / f[0]).read_text(encoding="utf-8")
    return HttpResponse(js, content_type="text/javascript; charset=utf-8", headers={"Cache-Control": f[1]})


@api_view(["GET"])
def me(request):
    u = request.user
    return Response({**user_json(u), "isAdmin": u.is_admin_role, "isManager": u.is_manager_role,
                     "canWrite": u.role != User.Role.VIEWER or u.is_superuser, "prefs": u.prefs or {},
                     "areas": u.areas, "phone": _phone_me(u),
                     # the page asks the server to filter and count leads instead of downloading them all (needs Postgres)
                     "serverLeads": connection.vendor == "postgresql"})


def _phone_me(u):
    try:
        from phone.services import me_info
        return me_info(u)
    except Exception:
        return {}


@api_view(["PUT"])
def prefs(request):
    """Merge personal screen settings (only for the signed-in user)."""
    d = request.data if isinstance(request.data, dict) else {}
    p = dict(request.user.prefs or {})
    for k, v in d.items():
        if v is None:
            p.pop(k, None)
        else:
            p[k] = v
    if len(str(p)) > 200_000:
        return Response({"detail": "Settings too large."}, status=400)
    request.user.prefs = p
    request.user.save(update_fields=["prefs"])
    return Response({"ok": True})


@api_view(["GET"])
def users(request):
    return Response([user_json(u) for u in User.objects.filter(is_active=True).order_by("name", "username")])


@api_view(["GET", "PUT"])
def config(request):
    row = access.settings_row()
    if request.method == "GET":
        return Response({"exists": bool(row.data), "data": row.data})
    if not request.user.has_area("settings"):
        return Response({"detail": "Only admins can change settings."}, status=403)
    before = row.data
    row.data = request.data.get("data") or {}
    row.save()
    audit(request, "update", "config", "main", before, row.data)
    return Response({"ok": True})


@api_view(["GET"])
def collection(request, collection):
    if collection not in COLLECTIONS:
        return Response({"detail": "Not found"}, status=404)
    qs = access.visible(request.user, collection)
    if request.query_params.get("cursor"):
        # where a page that loads leads by query (not all of them) starts following changes from
        return Response({"cursor": (timezone.now() - timedelta(seconds=5)).isoformat()})
    sync = request.query_params.get("sync")
    since = request.query_params.get("since")
    cursor = None
    if sync or since:
        # Sync mode: the page asks only for what changed since its last look, plus how many
        # records it should have in total (so it notices deletions and lost access).
        # The cursor steps back a few seconds so saves that were still finishing aren't missed.
        cursor = (timezone.now() - timedelta(seconds=5)).isoformat()
        total = qs.count()
        gone = None
        if since:
            when = parse_datetime(since)
            if when is None:
                return Response({"detail": "Bad 'since' time"}, status=400)
            qs = qs.filter(updated_at__gt=when)
            # records deleted since the last look: the page drops them instead of reloading everything
            gone = sorted(set(Gone.objects.filter(collection=collection, at__gt=when).values_list("rid", flat=True)))
            if gone:  # deleted and then made again (undo): it comes back as a changed row instead
                back = set(qs.filter(rid__in=gone).values_list("rid", flat=True))
                gone = [g for g in gone if g not in back]
    elif collection == "activities":
        # The page no longer downloads every activity. It asks for one lead's timeline (?leads=a,b,c, at most
        # 200 ids), or a time window for Reports (?after=<ms>&slim=1: only the fields Reports counts).
        leads = request.query_params.get("leads")
        if leads is not None:
            qs = qs.filter(lead_id__in=[x for x in leads.split(",") if x][:200])
        after = request.query_params.get("after")
        if after:
            try:
                qs = qs.filter(data__at__gte=float(after))
            except ValueError:
                return Response({"detail": "Bad 'after' time"}, status=400)
        if request.query_params.get("slim"):
            keep = ("type", "by", "at", "outcome")
            return Response([{"id": rid, "data": {k: d.get(k) for k in keep if k in d}}
                             for rid, d in qs.values_list("rid", "data").iterator(chunk_size=5000)])
    rules = access.field_rules() if collection == "leads" else None
    if connection.vendor == "postgresql" and not (rules and access.hides_any(request.user, rules)):
        # speed: Postgres writes each row's JSON itself and the rows are joined as text, instead of
        # Python decoding and re-encoding every lead (about 7 s -> well under 1 s at 60,000 leads)
        rows = _json_rows(qs, collection == "leads")
        if cursor is None:
            return HttpResponse("[" + rows + "]", content_type="application/json")
        tail = json.dumps({"count": total, "cursor": cursor, "full": not since, "gone": gone or []})
        return HttpResponse('{"rows":[' + rows + "]," + tail[1:], content_type="application/json")
    if collection == "leads":
        # each lead carries its timeline summary as "_t" (core/summary.py); the server drops it again on save
        out = []
        for r in qs.values("rid", "data", "meta").iterator(chunk_size=2000):
            d = access.strip_hidden(request.user, r["data"], rules)
            if r["meta"]:
                d = {**d, "_t": r["meta"]}
            out.append({"id": r["rid"], "data": d})
    else:
        out = [{"id": r["rid"], "data": r["data"]} for r in qs.values("rid", "data").iterator(chunk_size=2000)]
    if cursor is None:
        return Response(out)
    return Response({"rows": out, "count": total, "cursor": cursor, "full": not since, "gone": gone or []})


def _json_rows(qs, with_summary):
    """All the records as one JSON text, {"id":..,"data":..} joined by commas, written by Postgres itself
    (leads also carry "_t", their timeline summary). Text is spliced rather than JSON rebuilt: much quicker."""
    t = Record._meta.db_table
    data = f'"{t}"."data"::text'
    if with_summary:
        meta = f'"{t}"."meta"'
        data = (f"CASE WHEN {meta} = '{{}}'::jsonb THEN {data} "
                f"WHEN \"{t}\".\"data\" = '{{}}'::jsonb THEN '{{\"_t\": ' || {meta}::text || '}}' "
                f"ELSE left({data}, -1) || ', \"_t\": ' || {meta}::text || '}}' END")
    row = f"""'{{"id":' || to_json("{t}"."rid")::text || ',"data":' || {data} || '}}'"""
    inner, params = qs.order_by().annotate(j=RawSQL(row, [])).values_list("j").query.sql_with_params()
    with connection.cursor() as c:
        c.execute(f"SELECT string_agg(x.j, ',') FROM ({inner}) x", params)
        return c.fetchone()[0] or ""


@api_view(["GET"])
def activity_search(request):
    """Leads whose timeline text contains q (any case): the page's search also looks through notes,
    calls and emails, which it no longer downloads."""
    q = (request.query_params.get("q") or "").strip()
    if not q:
        return Response({"leads": []})
    qs = access.visible(request.user, "activities").filter(data__text__icontains=q).exclude(lead_id="")
    return Response({"leads": sorted(set(qs.values_list("lead_id", flat=True)))})


def _lead_rows(user, rids):
    """[{id, data}] for these leads in this order, with the timeline summary as "_t" and hidden fields taken out."""
    rules = access.field_rules()
    by = {}
    for r in Record.objects.filter(collection="leads", rid__in=list(rids)).values("rid", "data", "meta"):
        d = access.strip_hidden(user, r["data"], rules)
        if r["meta"]:
            d = {**d, "_t": r["meta"]}
        by[r["rid"]] = {"id": r["rid"], "data": d}
    return [by[i] for i in rids if i in by]


def _ctx(request):
    from . import leadquery
    b = request.data if isinstance(request.data, dict) else {}
    now = b.get("now")
    return leadquery.make_ctx(request.user, b.get("tz"), float(now) if isinstance(now, (int, float)) else None), b


@api_view(["POST"])
def lead_query(request):
    """One page of the person's leads that match a Lead Group filter, sorted: the Leads screen asks the server
    instead of filtering every lead in the browser. Body: {filter, sort, dir, offset, limit, tz, now, ids}.
    ids: also every matching lead id (select all, bulk edit, the dialer)."""
    from . import leadquery
    if connection.vendor != "postgresql":
        return Response({"detail": "Server filtering needs Postgres"}, status=501)
    ctx, b = _ctx(request)
    limit = max(0, min(int(100 if b.get("limit") is None else b.get("limit")), 2000))
    offset = max(0, int(b.get("offset") or 0))
    sort = str(b.get("sort") or "updatedAt")
    direction = -1 if (b.get("dir") or -1) < 0 else 1
    if b.get("ids") and not limit:
        # only the ids (select all, bulk edit, next / previous lead)
        ids = leadquery.all_ids(ctx, b.get("filter"), sort, direction)
        return Response({"total": len(ids), "rows": [], "ids": ids})
    total, rids = leadquery.page(ctx, b.get("filter"), sort, direction, offset, limit)
    out = {"total": total, "rows": _lead_rows(request.user, rids)}
    if b.get("ids"):
        out["ids"] = leadquery.all_ids(ctx, b.get("filter"), sort, direction)
    return Response(out)


@api_view(["POST"])
def lead_counts(request):
    """How many of the person's leads each filter picks: {filters: {key: filter}} -> {counts: {key: n}}."""
    from . import leadquery
    if connection.vendor != "postgresql":
        return Response({"detail": "Server filtering needs Postgres"}, status=501)
    ctx, b = _ctx(request)
    filters = b.get("filters") if isinstance(b.get("filters"), dict) else {}
    return Response({"counts": leadquery.counts(ctx, dict(list(filters.items())[:300]))})


@api_view(["POST"])
def lead_summary(request):
    """Totals over the person's leads for the header, Reports and Settings (body: {tz, now, since, filter})."""
    from . import leadquery
    if connection.vendor != "postgresql":
        return Response({"detail": "Server filtering needs Postgres"}, status=501)
    ctx, b = _ctx(request)
    return Response(leadquery.summary(ctx, b.get("since"), b.get("filter")))


@api_view(["POST"])
def lead_board(request):
    """The Pipeline board for a filter: per stage {n, value, rows (most recently updated first)}."""
    from . import leadquery
    if connection.vendor != "postgresql":
        return Response({"detail": "Server filtering needs Postgres"}, status=501)
    ctx, b = _ctx(request)
    per = max(1, min(int(b.get("per") or 150), 500))
    st = leadquery.board(ctx, b.get("filter"), per)
    rows = {r["id"]: r for r in _lead_rows(request.user, [i for s in st.values() for i in s["ids"]])}
    return Response({"stages": {k: {"n": s["n"], "value": s["value"], "rows": [rows[i] for i in s["ids"] if i in rows]}
                                for k, s in st.items()}})


@gzip_page
@api_view(["GET"])
def lead_slim(request):
    """Every lead the person can see, cut down to id, name, address and contact names, emails and phones."""
    from . import leadquery
    if connection.vendor != "postgresql":
        return Response({"detail": "Server filtering needs Postgres"}, status=501)
    ctx = leadquery.make_ctx(request.user)
    return HttpResponse(leadquery.slim(ctx), content_type="application/json")


@api_view(["GET"])
def lead_fields(request):
    """Every key the leads carry and its kind (list, num, date, text), for the filter and column menus."""
    from . import fieldscan
    return Response(fieldscan.kinds())


def owner_from(data):
    oid = str(data.get("owner") or "")
    if not oid:
        return None
    return User.objects.filter(pk=oid).first() if oid.isdigit() else None


@api_view(["PUT", "DELETE"])
def record(request, collection, rid):
    if collection not in COLLECTIONS:
        return Response({"detail": "Not found"}, status=404)
    existing = Record.objects.filter(collection=collection, rid=rid).first()
    u = request.user
    if request.method == "DELETE":
        if not existing:
            return Response({"ok": True})
        ok, why = access.can_delete(u, collection, existing)
        if not ok:
            return Response({"detail": why}, status=403)
        audit(request, "delete", collection, rid, existing.data, None)
        existing.delete()
        return Response({"ok": True})

    data = request.data.get("data")
    if not isinstance(data, dict):
        return Response({"detail": "Expected {data: {...}}"}, status=400)
    if "_t" in data:
        # the timeline summary is the server's own (Record.meta), never stored from the page
        data = {k: v for k, v in data.items() if k != "_t"}
    new_owner = owner_from(data) if collection == "leads" else None
    lead_id = str(data.get("leadId") or "")
    ok, why = access.can_write(u, collection, existing, new_owner, lead_id)
    if not ok:
        return Response({"detail": why}, status=403)
    before = existing.data if existing else None
    if collection == "leads":
        data = access.protect_fields(u, data, before)
    if collection == "views" and existing and existing.created_by_id and existing.created_by_id != u.id:
        data = {**data, "visibility": (existing.data or {}).get("visibility", "team")} if not u.is_admin_role else data
    if existing:
        existing.data = data
        existing.owner = new_owner if collection == "leads" else existing.owner
        existing.lead_id = lead_id
        existing.save()
    else:
        Record.objects.create(collection=collection, rid=rid, data=data, owner=new_owner, lead_id=lead_id, created_by=u)
    audit(request, "update" if existing else "create", collection, rid, before, data)
    return Response({"ok": True})


# ---------- Users & teams (admins) ----------
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from .models import ADMIN_AREAS, Team

ROLES = [r for r, _ in User.Role.choices]


def admin_only(request, area="users"):
    return request.user.has_area(area)


def user_admin_json(u):
    return {**user_json(u), "username": u.username, "active": u.is_active,
            "lastLogin": u.last_login.isoformat() if u.last_login else None,
            "teams": list(u.teams.values_list("id", flat=True)), "perms": list(u.perms or []), "areas": u.areas}


def team_json(t):
    return {"id": t.id, "name": t.name, "managers": [str(i) for i in t.managers.values_list("id", flat=True)],
            "members": [str(i) for i in t.members.values_list("id", flat=True)]}


def can_touch(actor, target_role, target=None):
    """Only owners can create, change or remove owners and admins."""
    if actor.role == User.Role.OWNER or actor.is_superuser:
        return True
    if target_role in (User.Role.OWNER, User.Role.ADMIN):
        return False
    if target is not None and target.role in (User.Role.OWNER, User.Role.ADMIN):
        return False
    return True


@api_view(["GET", "POST"])
def admin_users(request):
    if not admin_only(request):
        return Response({"detail": "Only admins can manage users."}, status=403)
    if request.method == "GET":
        return Response({"users": [user_admin_json(u) for u in User.objects.order_by("-is_active", "name", "username")],
                         "teams": [team_json(t) for t in Team.objects.order_by("name")],
                         "repsSeeUnassigned": access.settings_row().reps_see_unassigned, "me": str(request.user.id),
                         "meRole": request.user.role, "allAreas": [{"k": k, "n": n} for k, n in ADMIN_AREAS]})
    d = request.data
    username = (d.get("username") or "").strip()
    role = d.get("role") or User.Role.REP
    if not username or role not in ROLES:
        return Response({"detail": "Username and a valid role are required."}, status=400)
    if not can_touch(request.user, role):
        return Response({"detail": "Only the Owner can add Owners or Admins."}, status=403)
    if User.objects.filter(username__iexact=username).exists():
        return Response({"detail": "That username is taken."}, status=400)
    pw = d.get("password") or ""
    u = User(username=username, name=(d.get("name") or "").strip(), email=(d.get("email") or "").strip(), role=role)
    try:
        validate_password(pw, u)
    except ValidationError as e:
        return Response({"detail": " ".join(e.messages)}, status=400)
    u.set_password(pw)
    u.is_staff = role in (User.Role.OWNER, User.Role.ADMIN)
    u.save()
    audit(request, "create", "users", str(u.id), None, {"username": u.username, "role": u.role})
    return Response(user_admin_json(u))


@api_view(["PATCH"])
def admin_user(request, uid):
    if not admin_only(request):
        return Response({"detail": "Only admins can manage users."}, status=403)
    u = User.objects.filter(pk=uid).first()
    if not u:
        return Response({"detail": "Not found"}, status=404)
    d = request.data
    new_role = d.get("role", u.role)
    if new_role not in ROLES:
        return Response({"detail": "Invalid role."}, status=400)
    if not can_touch(request.user, new_role, u):
        return Response({"detail": "Only the Owner can change Owners or Admins."}, status=403)
    if u == request.user and ("role" in d and new_role != u.role or d.get("active") is False):
        return Response({"detail": "You can't change your own role or deactivate yourself."}, status=400)
    if u.role == User.Role.OWNER and new_role != User.Role.OWNER and User.objects.filter(role=User.Role.OWNER, is_active=True).count() <= 1:
        return Response({"detail": "There must always be at least one Owner."}, status=400)
    before = {"role": u.role, "active": u.is_active, "name": u.name, "email": u.email}
    for k, attr in (("name", "name"), ("email", "email")):
        if k in d:
            setattr(u, attr, (d.get(k) or "").strip())
    u.role = new_role
    if "active" in d:
        u.is_active = bool(d["active"])
    if d.get("password"):
        try:
            validate_password(d["password"], u)
        except ValidationError as e:
            return Response({"detail": " ".join(e.messages)}, status=400)
        u.set_password(d["password"])
    if "perms" in d:
        if not request.user.is_admin_role:
            return Response({"detail": "Only Owners and Admins can change who sees Admin areas."}, status=403)
        valid = {k for k, _ in ADMIN_AREAS}
        before["perms"] = list(u.perms or [])
        u.perms = [p for p in (d.get("perms") or []) if p in valid]
    u.is_staff = u.role in (User.Role.OWNER, User.Role.ADMIN)
    u.save()
    audit(request, "update", "users", str(u.id), before, {"role": u.role, "active": u.is_active, "name": u.name, "email": u.email, "perms": list(u.perms or []), "passwordChanged": bool(d.get("password"))})
    return Response(user_admin_json(u))


@api_view(["POST"])
def admin_teams(request):
    if not admin_only(request):
        return Response({"detail": "Only admins can manage teams."}, status=403)
    name = (request.data.get("name") or "").strip()
    if not name or Team.objects.filter(name__iexact=name).exists():
        return Response({"detail": "Give the team a new, unique name."}, status=400)
    t = Team.objects.create(name=name)
    audit(request, "create", "teams", str(t.id), None, team_json(t))
    return Response(team_json(t))


@api_view(["PATCH", "DELETE"])
def admin_team(request, tid):
    if not admin_only(request):
        return Response({"detail": "Only admins can manage teams."}, status=403)
    t = Team.objects.filter(pk=tid).first()
    if not t:
        return Response({"detail": "Not found"}, status=404)
    before = team_json(t)
    if request.method == "DELETE":
        t.delete()
        audit(request, "delete", "teams", str(tid), before, None)
        return Response({"ok": True})
    d = request.data
    if "name" in d and d["name"].strip():
        t.name = d["name"].strip()
        t.save()
    if "managers" in d:
        t.managers.set(User.objects.filter(pk__in=[int(x) for x in d["managers"] if str(x).isdigit()]))
    if "members" in d:
        t.members.set(User.objects.filter(pk__in=[int(x) for x in d["members"] if str(x).isdigit()]))
    audit(request, "update", "teams", str(t.id), before, team_json(t))
    return Response(team_json(t))


@api_view(["PATCH"])
def admin_settings(request):
    if not admin_only(request, "settings") and not admin_only(request):
        return Response({"detail": "Only admins can change this."}, status=403)
    row = access.settings_row()
    if "repsSeeUnassigned" in request.data:
        row.reps_see_unassigned = bool(request.data["repsSeeUnassigned"])
        row.save()
        audit(request, "update", "settings", "access", None, {"repsSeeUnassigned": row.reps_see_unassigned})
    return Response({"repsSeeUnassigned": row.reps_see_unassigned})


@api_view(["GET"])
def admin_audit(request):
    if not admin_only(request, "audit"):
        return Response({"detail": "Only admins can see the audit log."}, status=403)
    rows = AuditLog.objects.select_related("user")[:200]
    return Response([{"at": r.at.isoformat(), "user": r.user.display_name if r.user else "", "action": r.action,
                      "collection": r.collection, "rid": r.rid, "name": _label(r)} for r in rows])


def _label(r):
    d = r.after if isinstance(r.after, dict) else r.before if isinstance(r.before, dict) else {}
    return str(d.get("name") or d.get("text") or d.get("username") or "")[:80]


# ---------- Import from Close ----------
@api_view(["POST"])
def close_check(request):
    """Check a Close API key and list its lead Smart Views. A key that works is saved, encrypted, so it doesn't
    have to be pasted again; with no key given, the saved one is used."""
    from . import closeimport as CI
    if not request.user.is_admin_role:
        return Response({"detail": "Only Owners and Admins can import from Close."}, status=403)
    given = (request.data.get("key") or "").strip()
    key = given or CI.saved_key()
    if not key:
        return Response({"detail": "Paste your Close API key."}, status=400)
    try:
        who = CI.check_key(key)
        views = CI.list_views(key)
    except CI.CloseError as e:
        return Response({"detail": str(e)}, status=400)
    if given and given != CI.saved_key():
        CI.save_key(given, request.user)
        audit(request, "update", "closekey", "saved", None, {"hint": given[-4:]})
    return Response({**who, "views": views, "key": CI.key_info()})


@api_view(["GET", "DELETE"])
def close_key(request):
    """The saved Close API key: GET says whether there is one (never the key itself), DELETE forgets it."""
    from . import closeimport as CI
    if not request.user.is_admin_role:
        return Response({"detail": "Only Owners and Admins can import from Close."}, status=403)
    if request.method == "DELETE":
        if CI.forget_key():
            audit(request, "delete", "closekey", "saved", None, None)
    return Response(CI.key_info())


@api_view(["GET", "POST"])
def close_import(request):
    from . import closeimport as CI
    if not request.user.is_admin_role:
        return Response({"detail": "Only Owners and Admins can import from Close."}, status=403)
    if request.method == "GET":
        return Response(CI.job_row().data or {})
    d = request.data
    key = (d.get("key") or "").strip() or CI.saved_key()
    parts = [p for p in d.get("parts") or [] if p in ("statuses", "fields", "templates", "views")]
    if not key or not parts:
        return Response({"detail": "Paste your Close API key and pick what to bring over."}, status=400)
    try:
        CI.start(key, request.user, parts, [str(x) for x in d.get("views") or []], bool(d.get("bring_leads")))
    except CI.CloseError as e:
        return Response({"detail": str(e)}, status=400)
    audit(request, "create", "closeimport", "run", None, {"parts": parts, "views": len(d.get("views") or []), "bring_leads": bool(d.get("bring_leads"))})
    return Response({"ok": True})


# ---------- Outscraper lead finder ----------
def _os_admin(request):
    return request.user.is_admin_role


OS_DENIED = "Only Owners and Admins can use Outscraper."


@api_view(["GET", "POST", "DELETE"])
def outscraper_key(request):
    """The saved Outscraper API key: GET says whether there is one (never the key itself), POST {key} checks and
    saves a new one (encrypted), DELETE forgets it."""
    from . import outscraper as OS
    if not _os_admin(request):
        return Response({"detail": OS_DENIED}, status=403)
    if request.method == "DELETE":
        if OS.forget_key():
            audit(request, "delete", "outscraperkey", "saved", None, None)
        return Response(OS.key_info())
    if request.method == "POST":
        given = (request.data.get("key") or "").strip()
        key = given or OS.saved_key()
        if not key:
            return Response({"detail": "Paste your Outscraper API key."}, status=400)
        try:
            OS.check_key(key)
        except OS.OutscraperError as e:
            return Response({"detail": str(e)}, status=400)
        if given and given != OS.saved_key():
            OS.save_key(given, request.user)
            audit(request, "update", "outscraperkey", "saved", None, {"hint": given[-4:]})
    return Response(OS.key_info())


@api_view(["GET", "POST"])
def outscraper_settings(request):
    """Chain / shared-site domains, the estimated price per 1,000 lookups, the shared-site threshold, and history."""
    from . import outscraper as OS
    if not _os_admin(request):
        return Response({"detail": OS_DENIED}, status=403)
    if request.method == "POST":
        d, kw = request.data, {}
        if isinstance(d.get("chains"), list):
            kw["chains"] = sorted({OS.domain_of(x) or str(x).strip().lower() for x in d["chains"] if str(x).strip()})
        if d.get("chains_reset"):
            kw["chains"] = OS.DEFAULT_CHAINS
        for k, lo, hi in (("rate", 0, 1000), ("shared_at", 2, 1000)):
            if d.get(k) is not None:
                try:
                    kw[k] = min(max(float(d[k]), lo), hi)
                except (TypeError, ValueError):
                    return Response({"detail": f"{k} must be a number"}, status=400)
        if "shared_at" in kw:
            kw["shared_at"] = int(kw["shared_at"])
        OS.save_settings(**kw)
        audit(request, "update", "outscraper", "settings", None, {k: (len(v) if k == "chains" else v) for k, v in kw.items()})
        if OS.job().get("state") == "review":
            OS.reanalyze()
    return Response({**OS.settings_data(), "costs": OS.costs(), "groups": OS.fixed_groups()})


@api_view(["GET", "POST"])
def outscraper_job(request):
    """GET: the current search. POST {action}: search {queries, limit, name} | review {overrides} |
    enrich {max_domains, with_no_email} | group {view_id} | resume | refetch | stop | discard."""
    from . import outscraper as OS
    if not _os_admin(request):
        return Response({"detail": OS_DENIED}, status=403)
    if request.method == "GET":
        return Response(OS.public_job())
    d = request.data
    act = d.get("action")
    key = OS.saved_key()
    try:
        if act == "search":
            queries = [str(q).strip() for q in (d.get("queries") or []) if str(q).strip()][:250]
            if not queries:
                return Response({"detail": "Add at least one search, like: gas station, San Diego, CA"}, status=400)
            if not key:
                return Response({"detail": "Save your Outscraper API key first."}, status=400)
            try:
                limit = min(max(int(d.get("limit") or 500), 1), 5000)
            except (TypeError, ValueError):
                return Response({"detail": "Places per search must be a number"}, status=400)
            name = str(d.get("name") or "").strip()[:80] or queries[0][:80]
            OS.start_search(key, request.user, queries, limit, name)
            audit(request, "create", "outscraper", "search", None, {"queries": queries, "limit": limit, "name": name})
        elif act == "group":
            if not d.get("view_id"):
                return Response({"detail": "Choose a Lead Group."}, status=400)
            OS.start_group(request.user, d["view_id"])
            audit(request, "create", "outscraper", "group", None, {"view_id": str(d["view_id"])})
        elif act == "review":
            ov = sorted({OS.domain_of(x) or str(x).strip().lower() for x in d.get("overrides") or [] if str(x).strip()})
            OS.reanalyze(ov)
        elif act == "enrich":
            if not key:
                return Response({"detail": "Save your Outscraper API key first."}, status=400)
            mx = d.get("max_domains")
            OS.start_enrich(key, request.user, int(mx) if mx not in (None, "") else None, d.get("with_no_email", True), d.get("into") or "")
            audit(request, "create", "outscraper", "enrich", None, {"max_domains": mx})
        elif act == "resume":
            OS.resume(key)
        elif act == "refetch":
            OS.refetch(key)
        elif act == "stop":
            OS.stop()
        elif act == "discard":
            if OS.busy():
                return Response({"detail": "It's still working; wait for it to finish."}, status=400)
            OS.save_job({})
            audit(request, "delete", "outscraper", "job", None, None)
        else:
            return Response({"detail": "Unknown action"}, status=400)
    except OS.OutscraperError as e:
        return Response({"detail": str(e)}, status=400)
    return Response(OS.public_job())
