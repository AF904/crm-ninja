import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import access
from .models import AuditLog, Record, User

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


@api_view(["GET"])
def me(request):
    u = request.user
    return Response({**user_json(u), "isAdmin": u.is_admin_role, "isManager": u.is_manager_role,
                     "canWrite": u.role != User.Role.VIEWER or u.is_superuser})


@api_view(["GET"])
def users(request):
    return Response([user_json(u) for u in User.objects.filter(is_active=True).order_by("name", "username")])


@api_view(["GET", "PUT"])
def config(request):
    row = access.settings_row()
    if request.method == "GET":
        return Response({"exists": bool(row.data), "data": row.data})
    if not request.user.is_admin_role:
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
    rows = access.visible(request.user, collection).values("rid", "data")
    return Response([{"id": r["rid"], "data": r["data"]} for r in rows])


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
    new_owner = owner_from(data) if collection == "leads" else None
    lead_id = str(data.get("leadId") or "")
    ok, why = access.can_write(u, collection, existing, new_owner, lead_id)
    if not ok:
        return Response({"detail": why}, status=403)
    before = existing.data if existing else None
    if existing:
        existing.data = data
        existing.owner = new_owner if collection == "leads" else existing.owner
        existing.lead_id = lead_id
        existing.save()
    else:
        Record.objects.create(collection=collection, rid=rid, data=data, owner=new_owner, lead_id=lead_id, created_by=u)
    audit(request, "update" if existing else "create", collection, rid, before, data)
    return Response({"ok": True})
