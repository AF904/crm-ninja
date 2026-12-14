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
from .models import PROVIDERS, SPEECH_PROVIDERS, AISettings, mask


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
    out["defaultVoice"] = s.default_voice
    out["speechProvider"] = s.speech_provider
    out["speechName"] = s.speech_name
    out["disclosureOn"] = s.disclosure_on
    out["disclosureText"] = s.disclosure_text
    out["instructions"] = s.instructions
    out["knowledge"] = s.knowledge or []
    out["responseSpeed"] = s.response_speed
    out["interruptions"] = s.interruptions
    out["replyLength"] = s.reply_length
    out["wsBase"] = ws_public()
    from mail.models import MailSettings
    out["company"] = MailSettings.get().company or ""
    from phone.models import PhoneProvider
    out["canTestCall"] = PhoneProvider.objects.filter(kind="twilio", enabled=True).exists()
    return out


@api_view(["GET", "POST", "PUT", "PATCH"])
def ai_settings(request):
    """GET: masked status. POST/PUT/PATCH: {mistralKey, anthropicKey} set a key (blank or
    missing leaves it as is); {clearMistral: true} or {clearAnthropic: true} removes it;
    {speechProvider: "mistral"|"elevenlabs"} picks the voice service for AI calls;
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
    if "speechProvider" in d:
        v = str(d["speechProvider"] or "")
        if v not in dict(SPEECH_PROVIDERS):
            return err("Unknown voice service.")
        s.speech_provider, changed = v, True
    if "disclosureOn" in d:
        s.disclosure_on = bool(d["disclosureOn"]) and d["disclosureOn"] not in ("false", "0")
        changed = True
    if "disclosureText" in d:
        t = str(d["disclosureText"] or "").strip()
        if len(t) > 300:
            return err("Keep the disclosure line under 300 characters.")
        s.disclosure_text = t
        changed = True
    if "instructions" in d:
        t = str(d["instructions"] or "").strip()
        if len(t) > 20000:
            return err("Keep the general instructions under 20,000 characters.")
        s.instructions, changed = t, True
    if "knowledge" in d:
        kb = d["knowledge"]
        if not isinstance(kb, list) or len(kb) > 100:
            return err("The knowledge base should be a list of up to 100 entries.")
        clean = []
        for k in kb:
            if not isinstance(k, dict):
                return err("Each knowledge base entry needs a title and text.")
            title, text = str(k.get("title") or "").strip()[:150], str(k.get("text") or "").strip()
            if title or text:
                clean.append({"title": title, "text": text})
        if sum(len(k["text"]) for k in clean) > 60000:
            return err("The knowledge base is too long: keep it under 60,000 characters in all. Long pages slow the AI down.")
        s.knowledge, changed = clean, True
    for key, field in (("responseSpeed", "response_speed"), ("interruptions", "interruptions"), ("replyLength", "reply_length")):
        if key in d:
            v = str(d[key] or "")
            if v not in dict(AISettings._meta.get_field(field).choices):
                return err(f"Unknown {key} setting.")
            setattr(s, field, v)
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
    """Voices of the voice service in use (Mistral or ElevenLabs), or its built-in preset list if it can't be reached.
    ?refresh=1 skips the 10-minute cache."""
    if (r := voice_access(request)):
        return r
    s = AISettings.load()
    vs, source, error = P.voices(s.speech_key, refresh=request.GET.get("refresh") == "1", provider=s.speech_provider)
    return Response({"voices": vs, "source": source, "error": error, "canManage": request.user.is_admin_role,
                     "provider": s.speech_provider, "providerName": s.speech_name, "defaultVoice": s.default_voice})


@api_view(["POST"])
def voice_default(request):
    """Make a voice the default for the voice service in use. Body: {id, name}."""
    if (r := admin_only(request)):
        return r
    vid, name = str(request.data.get("id") or "").strip(), str(request.data.get("name") or "").strip()[:120]
    if vid and not P.VOICE_ID.match(vid):
        return err("That isn't a voice id.")
    s = AISettings.load()
    if vid and not P.voice_fits(s.speech_provider, vid):
        return err(f"That isn't a {s.speech_name} voice.")
    before = s.default_voice
    f_id, f_name = s.voice_fields()
    setattr(s, f_id, vid)
    setattr(s, f_name, (name or vid)[:120] if vid else "")
    s.save(update_fields=[f_id, f_name, "updated_at"])
    audit(request, "update", "ai:settings", "main", {"defaultVoice": before}, {"defaultVoice": s.default_voice})
    return Response({"defaultVoice": s.default_voice})


def ai_call_json(a, full=False):
    out = {"id": a.id, "kind": a.kind, "kindLabel": a.get_kind_display(), "status": a.status, "statusLabel": a.get_status_display(),
           "callId": a.call_id, "campaign": a.campaign.name if a.campaign_id else "", "campaignId": a.campaign_id,
           "leadId": a.lead_id, "leadName": a.lead_name, "contact": a.contact_name, "phone": a.phone, "voice": a.voice_name or a.voice_id,
           "outcome": a.outcome, "outcomeName": a.outcome_name, "summary": a.summary, "transferred": a.transferred,
           "startedAt": iso(a.started_at), "answeredAt": iso(a.answered_at), "endedAt": iso(a.ended_at), "error": a.error,
           "callStatus": a.call.status if a.call_id else "", "cost": a.cost}
    if full:
        out.update(transcript=a.transcript, usage=a.usage, timings=a.timings, callbackAt=iso(a.callback_at), proposed=a.proposed)
    else:
        out["last"] = (a.transcript or [])[-2:]
    return out


def ai_call_access(request, a):
    u = request.user
    return u.is_admin_role or u.has_area("dialer") or u.has_area("calls") or a.user_id == u.pk


def ws_public():
    """Where the browser connects for the practice page."""
    from django.conf import settings
    from voiceai.store import ws_base
    return (settings.VOICEAI_PUBLIC_WS or ws_base()).rstrip("/")


@api_view(["POST"])
def test_call(request):
    """Place one AI call to a number (your cell). Body: {to, campaign?, voiceId?, voiceName?, setup?}.
    setup: true makes it a set-up call, where the AI interviews you to fill in the campaign's AI settings (needs Dialer access)."""
    setup = bool(request.data.get("setup"))
    if setup:
        u = request.user
        if not (u.is_admin_role or u.has_area("dialer")):
            return err("You need Dialer access to set up campaigns.", 403)
        if not request.data.get("campaign"):
            return err("Pick a campaign first.")
    elif (r := admin_only(request)):
        return r
    from phone import providers as PP
    from phone import services as S
    from phone.models import Call, DialerCampaign, PhoneNumber, PhoneSettings
    from .models import AICall
    s = AISettings.load()
    if not (s.speech_key and s.anthropic_api_key):
        return err(f"Add both the {s.speech_name} and Anthropic API keys first.")
    to = S.norm(request.data.get("to"))
    if not to:
        return err("Enter the phone number to call, e.g. your cell.")
    st = PhoneSettings.load()
    if st.dnc_check and S.is_dnc(to):
        return err(f"{S.pretty(to)} is on the Do Not Call list.")
    p = next((x for x in [S.default_provider("dialer")] if x and x.kind == "twilio"), None)
    if not p:
        from phone.models import PhoneProvider
        p = PhoneProvider.objects.filter(kind="twilio", enabled=True).first()
    if not p:
        return err("Test calls need a Twilio provider (Admin > Phone setup). Without one, use Practice in the browser below.")
    cid = request.data.get("campaign")
    c = DialerCampaign.objects.filter(pk=cid).first() if cid else None
    frm = S.caller_id_for(request.user, p, to) or (PhoneNumber.objects.filter(provider=p, voice=True).values_list("number", flat=True).first() or "")
    if not frm:
        return err("No Twilio number to call from. Add one under Admin > Phone setup.")
    lead_id, lead_name, contact = S.match_lead(to)
    call = Call.objects.create(provider=p, direction="out", kind="ai", from_number=frm, to_number=to, user=request.user,
                               lead_id=lead_id, lead_name=lead_name, contact_name=contact, status="queued", campaign=None)
    vid = str(request.data.get("voiceId") or "").strip()
    if vid and not P.VOICE_ID.match(vid):
        return err("That isn't a voice id.")
    a = AICall.objects.create(kind="setup" if setup else "test", call=call, campaign=c, user=request.user, lead_id=lead_id, lead_name=lead_name,
                              contact_name=contact, phone=to, voice_id=vid, voice_name=str(request.data.get("voiceName") or "")[:120])
    try:
        call.sid = PP.checked(p, lambda ad: ad.call(frm, to, PP.hook(p, "ai", call=call.pk), PP.hook(p, "status", call=call.pk),
                                                   timeout=30, record=st.record_calls, rec_url=PP.hook(p, "recording", call=call.pk)))
        call.save(update_fields=["sid"])
    except PP.ProviderError as e:
        call.status, call.error, call.ended_at = "failed", str(e)[:500], timezone.now()
        call.save(update_fields=["status", "error", "ended_at"])
        a.status, a.error, a.ended_at = "failed", str(e)[:1000], timezone.now()
        a.save(update_fields=["status", "error", "ended_at"])
        return err(str(e))
    audit(request, "create", "ai:test-call", a.pk, None, {"to": to, "campaign": c.name if c else ""})
    return Response(ai_call_json(a, True))


@api_view(["GET"])
def ai_calls(request):
    """Recent AI calls. ?kind=test|dialer|practice&live=1&campaign=<id>"""
    from .models import AICall
    u = request.user
    qs = AICall.objects.select_related("campaign", "call")
    if not (u.is_admin_role or u.has_area("dialer") or u.has_area("calls")):
        qs = qs.filter(user=u)
    g = request.GET
    if g.get("kind"):
        qs = qs.filter(kind=g["kind"])
    if g.get("campaign"):
        qs = qs.filter(campaign_id=g["campaign"])
    if g.get("live") == "1":
        qs = qs.filter(ended_at__isnull=True, started_at__gte=timezone.now() - timezone.timedelta(hours=2))
    return Response({"calls": [ai_call_json(a) for a in qs[:50]], "wsBase": ws_public()})


@api_view(["GET"])
def ai_call(request, aid):
    from .models import AICall
    a = AICall.objects.select_related("campaign", "call").filter(pk=aid).first()
    if not a or not ai_call_access(request, a):
        return err("Not found", 404)
    return Response(ai_call_json(a, True))


@api_view(["POST"])
def ai_call_action(request, aid, action):
    """hangup: end a live AI call. takeover: send it to my browser phone (Twilio calls only)."""
    from phone import providers as PP
    from .models import AICall
    a = AICall.objects.select_related("call", "call__provider", "campaign").filter(pk=aid).first()
    u = request.user
    if not a or not ai_call_access(request, a):
        return err("Not found", 404)
    if not (u.is_admin_role or u.has_area("dialer") or a.user_id == u.pk):
        return err("You can't change this call.", 403)
    if action == "apply":
        # a set-up call's proposals go through every check the campaign form has
        if a.kind != "setup" or not a.campaign:
            return err("Only set-up calls have settings to apply.")
        if not (u.is_admin_role or u.has_area("dialer")):
            return err("You need Dialer access to change campaigns.", 403)
        if not a.proposed:
            return err("Nothing has been agreed yet.")
        from phone.views import save_campaign
        return save_campaign(request, a.campaign, dict(a.proposed))
    if a.ended_at:
        return err("This call has ended.")
    call = a.call
    if not call or not call.sid or not call.provider or call.provider.kind != "twilio":
        return err("Only live phone calls can be hung up or taken over here.")
    if action == "hangup":
        PP.get(call.provider).hangup(call.sid)
    elif action == "takeover":
        a.transfer_to, a.transferred, a.status = f"client:{u.pk}", True, "transferring"
        a.save(update_fields=["transfer_to", "transferred", "status"])
        try:
            PP.get(call.provider).redirect(call.sid, PP.hook(call.provider, "ai-transfer", call=call.pk))
        except PP.ProviderError as e:
            return err(str(e))
    else:
        return err("Unknown action", 404)
    audit(request, action, "ai:call", a.pk, None, {"phone": a.phone})
    return Response({"ok": True})


@api_view(["GET"])
def voice_sample(request, voice_id):
    """An mp3 of the voice reading a short line. Made once with the voice service in use, then served from the cache on disk."""
    if (r := voice_access(request)):
        return r
    s = AISettings.load()
    try:
        path = P.sample(s.speech_key, voice_id, s.speech_provider)
    except P.ProviderError as e:
        return err(str(e))
    resp = FileResponse(open(path, "rb"), content_type="audio/mpeg")
    resp["Cache-Control"] = "private, max-age=86400"
    return resp
