"""AI calling API used by Admin > AI calling. Keys go in, never out: responses only
say whether each key is set and show a masked hint."""
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.models import AuditLog
from . import providers as P
from .models import PROVIDERS, AISettings, mask

AREA = "ai"


def err(msg, code=400):
    return Response({"detail": msg}, status=code)


def need(request, area):
    return None if request.user.has_area(area) else err("You don't have access to the AI calling settings.", 403)


def audit(request, action, what, rid, before=None, after=None):
    AuditLog.objects.create(user=request.user, action=action, collection=what, rid=str(rid), before=before, after=after)


def iso(d):
    return d.isoformat() if d else None


def settings_json(s):
    out = {}
    for k, name in PROVIDERS:
        key = s.get_key(k)
        out[k] = {"name": name, "hasKey": bool(key), "masked": mask(key),
                  "lastCheck": iso(getattr(s, f"{k}_last_check")), "lastError": getattr(s, f"{k}_last_error")}
    return out


@api_view(["GET", "POST", "PUT", "PATCH"])
def ai_settings(request):
    """GET: masked status. POST/PUT/PATCH: {mistralKey, anthropicKey} set a key (blank or
    missing leaves it as is); {clearMistral: true} or {clearAnthropic: true} removes it."""
    if (r := need(request, AREA)):
        return r
    s = AISettings.load()
    if request.method == "GET":
        return Response(settings_json(s))
    before = settings_json(s)
    changed = []
    for k, name in PROVIDERS:
        cap = k.capitalize()
        val = request.data.get(f"{k}Key")
        if request.data.get(f"clear{cap}") in (True, "true", "1", 1):
            if getattr(s, f"{k}_api_key_enc"):
                s.set_key(k, "")
                changed.append(k)
        elif isinstance(val, str) and val.strip():
            val = val.strip()
            if len(val) > 500 or any(c.isspace() for c in val):
                return err(f"That doesn't look like a {name} API key.")
            s.set_key(k, val)
            changed.append(k)
    if changed:
        s.save()
        audit(request, "update", "ai:settings", "main", before, settings_json(s))
    return Response(settings_json(s))


@api_view(["POST"])
def ai_test(request, provider):
    """Check the saved key for one AI service and remember the result."""
    if (r := need(request, AREA)):
        return r
    if provider not in dict(PROVIDERS):
        return err("Unknown AI service.", 404)
    s = AISettings.load()
    try:
        msg = P.test(provider, s.get_key(provider))
        setattr(s, f"{provider}_last_error", "")
    except P.ProviderError as e:
        msg = None
        setattr(s, f"{provider}_last_error", str(e)[:500])
    setattr(s, f"{provider}_last_check", timezone.now())
    s.save(update_fields=[f"{provider}_last_error", f"{provider}_last_check", "updated_at"])
    if msg is None:
        return Response({"detail": getattr(s, f"{provider}_last_error"), "settings": settings_json(s)}, status=400)
    return Response({"message": msg, "settings": settings_json(s)})
