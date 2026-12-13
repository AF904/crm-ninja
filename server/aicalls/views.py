"""AI calling API used by Admin > AI calling and the dialer's campaign editor.

Keys go in, never out: responses only say whether each key is set and show a masked hint.
Keys, the default voice and the disclosure line: Owners and Admins only.
The voice list and samples: also people with dialer access (they pick voices for campaigns)."""
from django.http import FileResponse
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.models import AuditLog
from . import providers as P
from .models import PROVIDERS, AISettings, mask


def err(msg, code=400):
    return Response({"detail": msg}, status=code)


def admin_only(request):
    return None if request.user.is_admin_role else err("Only Owners and Admins can change AI calling settings.", 403)


def voice_access(request):
    u = request.user
    return None if (u.is_admin_role or u.has_area("dialer")) else err("You don't have access to AI voices.", 403)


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
    out["defaultVoice"] = {"id": s.default_voice_id, "name": s.default_voice_name}
    out["disclosureOn"] = s.disclosure_on
    out["disclosureText"] = s.disclosure_text
    return out


@api_view(["GET", "POST", "PUT", "PATCH"])
def ai_settings(request):
    """GET: masked status. POST/PUT/PATCH: {mistralKey, anthropicKey} set a key (blank or
    missing leaves it as is); {clearMistral: true} or {clearAnthropic: true} removes it;
    {disclosureOn, disclosureText} change the AI disclosure line."""
    if (r := admin_only(request)):
        return r
    s = AISettings.load()
    if request.method == "GET":
        return Response(settings_json(s))
    d = request.data
    before = settings_json(s)
    changed = False
    for k, name in PROVIDERS:
        val = d.get(f"{k}Key")
        if d.get(f"clear{k.capitalize()}") in (True, "true", "1", 1):
            if s.get_key(k) or getattr(s, f"{k}_api_key_enc"):
                s.set_key(k, "")
                changed = True
        elif isinstance(val, str) and val.strip():
            val = val.strip()
            if len(val) > 500 or any(c.isspace() for c in val):
                return err(f"That doesn't look like a {name} API key.")
            s.set_key(k, val)
            changed = True
    if "disclosureOn" in d:
        s.disclosure_on = bool(d["disclosureOn"]) and d["disclosureOn"] not in ("false", "0")
        changed = True
    if "disclosureText" in d:
        t = str(d["disclosureText"] or "").strip()
        if len(t) > 300:
            return err("Keep the disclosure line under 300 characters.")
        s.disclosure_text = t
        changed = True
    if changed:
        s.save()
        audit(request, "update", "ai:settings", "main", before, settings_json(s))
    return Response(settings_json(s))


@api_view(["POST"])
def ai_test(request, provider):
    """Check the saved key for one AI service and remember the result."""
    if (r := admin_only(request)):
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


@api_view(["GET"])
def voices(request):
    """Mistral voices, or the built-in preset list if Mistral can't be reached. ?refresh=1 skips the 10-minute cache."""
    if (r := voice_access(request)):
        return r
    s = AISettings.load()
    vs, source, error = P.voices(s.mistral_api_key, refresh=request.GET.get("refresh") == "1")
    return Response({"voices": vs, "source": source, "error": error, "canManage": request.user.is_admin_role,
                     "defaultVoice": {"id": s.default_voice_id, "name": s.default_voice_name}})


@api_view(["POST"])
def voice_default(request):
    """Make a voice the default. Body: {id, name}."""
    if (r := admin_only(request)):
        return r
    vid, name = str(request.data.get("id") or "").strip(), str(request.data.get("name") or "").strip()[:120]
    if vid and not P.VOICE_ID.match(vid):
        return err("That isn't a voice id.")
    s = AISettings.load()
    before = {"id": s.default_voice_id, "name": s.default_voice_name}
    s.default_voice_id, s.default_voice_name = vid, (name or vid)[:120] if vid else ""
    s.save(update_fields=["default_voice_id", "default_voice_name", "updated_at"])
    audit(request, "update", "ai:settings", "main", {"defaultVoice": before}, {"defaultVoice": {"id": s.default_voice_id, "name": s.default_voice_name}})
    return Response({"defaultVoice": {"id": s.default_voice_id, "name": s.default_voice_name}})


@api_view(["GET"])
def voice_sample(request, voice_id):
    """An mp3 of the voice reading a short line. Made once with Mistral, then served from the cache on disk."""
    if (r := voice_access(request)):
        return r
    try:
        path = P.sample(AISettings.load().mistral_api_key, voice_id)
    except P.ProviderError as e:
        return err(str(e))
    resp = FileResponse(open(path, "rb"), content_type="audio/mpeg")
    resp["Cache-Control"] = "private, max-age=86400"
    return resp
