"""Webhooks Twilio calls (TwiML). Every request is checked against the provider's Auth Token
signature, so nobody else can fake calls or texts."""
import logging

from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from twilio.twiml.messaging_response import MessagingResponse
from twilio.twiml.voice_response import Dial, VoiceResponse

from . import dialer as D
from . import providers as P
from . import services as S
from .models import AgentSession, Call, PhoneNumber, PhoneProvider, PhoneSettings, Sms

log = logging.getLogger("phone")
FINAL = ("completed", "busy", "no-answer", "failed", "canceled")


def twiml(r):
    return HttpResponse(str(r), content_type="text/xml")


def _check(request, pid):
    p = PhoneProvider.objects.filter(pk=pid, enabled=True).first()
    if not p or p.kind != "twilio":
        return None
    if getattr(settings, "PHONE_SKIP_SIGNATURE", False):
        return p
    url = settings.PUBLIC_URL.rstrip("/") + request.get_full_path()
    if not P.get(p).validate(url, request.POST.dict(), request.headers.get("X-Twilio-Signature", "")):
        log.warning("bad Twilio signature for %s", url)
        return None
    return p


def hook_view(fn):
    @csrf_exempt
    def wrapper(request, pid):
        p = _check(request, pid)
        if not p:
            return HttpResponseForbidden("bad signature")
        try:
            return fn(request, p)
        except Exception:
            log.exception("phone webhook %s failed", fn.__name__)
            r = VoiceResponse()
            if fn.__name__ not in ("sms", "sms_status", "status", "recording", "client_status"):
                r.say("Sorry, something went wrong.")
            return twiml(r)
    wrapper.__name__ = fn.__name__
    return wrapper


def _call(request):
    cid = request.GET.get("call") or ""
    return Call.objects.select_related("campaign", "dialer_lead", "agent").filter(pk=int(cid)).first() if cid.isdigit() else None


def _say(r, text):
    if text:
        r.say(text)


# ---------------- browser (TwiML App) ----------------
@hook_view
def client(request, p):
    d = request.POST
    user = S.user_from_identity(d.get("From") or d.get("Caller"))
    r = VoiceResponse()
    if not user or not user.is_active:
        r.say("This phone isn't signed in.")
        return twiml(r)
    mode = d.get("mode") or "call"
    if mode == "agent":
        s = AgentSession.objects.filter(pk=int(d.get("session") or 0), user=user).exclude(state="offline").first()
        if not s:
            r.say("Your dialer session has ended. Start it again from the Dialer screen.")
            return twiml(r)
        s.agent_call_sid = d.get("CallSid", "")
        if s.state == "connecting":
            s.state, s.since, s.idle_since = "ready", timezone.now(), timezone.now()
        s.last_seen = timezone.now()
        s.save()
        dial = Dial()
        dial.conference(s.conference, start_conference_on_enter=True, end_conference_on_exit=True, beep=False, wait_url="")
        r.append(dial)
        return twiml(r)
    if mode == "monitor":
        if not user.has_area("dialer"):
            r.say("You don't have access to listen to calls.")
            return twiml(r)
        s = AgentSession.objects.filter(pk=int(d.get("session") or 0)).exclude(state="offline").first()
        if not s:
            r.say("That agent isn't dialing now.")
            return twiml(r)
        how = d.get("how") or "listen"
        kw = {"start_conference_on_enter": False, "end_conference_on_exit": False, "beep": False, "wait_url": ""}
        if how == "listen":
            kw["muted"] = True
        elif how == "whisper" and s.agent_call_sid:
            kw["coach"] = s.agent_call_sid
        dial = Dial()
        dial.conference(s.conference, **kw)
        r.append(dial)
        Call.objects.create(provider=p, sid=d.get("CallSid", ""), kind="monitor", user=user, status="in-progress",
                            to_number=f"agent:{s.user}", meta={"how": how, "session": s.pk})
        return twiml(r)
    # an ordinary call from the browser phone
    st = PhoneSettings.load()
    to = S.norm(d.get("To"))
    if not to:
        r.say("That number doesn't look right.")
        return twiml(r)
    if st.dnc_check and S.is_dnc(to):
        r.say("That number is on the Do Not Call list.")
        return twiml(r)
    frm = S.norm(d.get("callerId") or "")
    allowed = {n.number for n in S.my_numbers(user, "voice")}
    if frm not in allowed:
        frm = S.caller_id_for(user, p, to)
    lead_id = d.get("leadId") or ""
    lead_name = contact = ""
    m = S.match_lead(to)
    if not lead_id:
        lead_id = m[0]
    if lead_id:
        lead_name, contact = (m[1], m[2]) if m[0] == lead_id else (d.get("leadName") or "", d.get("contact") or "")
    call = Call.objects.create(provider=p, sid=d.get("CallSid", ""), direction="out", kind="manual", from_number=frm, to_number=to,
                               user=user, lead_id=lead_id, lead_name=lead_name or d.get("leadName", ""), contact_name=contact or d.get("contact", ""),
                               status="ringing")
    kw = {"caller_id": frm, "answer_on_bridge": True, "timeout": 40, "action": P.hook(p, "dial-done", call=call.pk)}
    if st.record_calls:
        kw.update(record="record-from-answer-dual", recording_status_callback=P.hook(p, "recording", call=call.pk))
    dial = Dial(**kw)
    dial.number(to, status_callback=P.hook(p, "status", call=call.pk, leg="child"),
                status_callback_event="initiated ringing answered completed", status_callback_method="POST")
    r.append(dial)
    return twiml(r)


# ---------------- incoming calls to our numbers ----------------
@hook_view
def inbound(request, p):
    d = request.POST
    st = PhoneSettings.load()
    frm, to = S.norm(d.get("From")), S.norm(d.get("To"))
    num = PhoneNumber.objects.filter(number=to).first()
    lead_id, lead_name, contact = S.match_lead(frm)
    call = Call.objects.create(provider=p, sid=d.get("CallSid", ""), direction="in", kind="inbound", from_number=frm, to_number=to,
                               lead_id=lead_id, lead_name=lead_name, contact_name=contact, status="ringing", seen=False)
    r = VoiceResponse()
    if st.record_calls:
        _say(r, st.recording_notice)
    from core.models import User
    users = list(num.ring_users.filter(is_active=True)) if num else []
    if not users:
        users = list(User.objects.filter(is_active=True).order_by("-role")[:10])
    if num and num.owner_id and num.owner not in users:
        users.insert(0, num.owner)
    kw = {"timeout": st.ring_secs, "answer_on_bridge": True, "action": P.hook(p, "inbound-done", call=call.pk)}
    if st.record_calls:
        kw.update(record="record-from-answer-dual", recording_status_callback=P.hook(p, "recording", call=call.pk))
    dial = Dial(**kw)
    for u in users[:10]:
        cl = dial.client(status_callback=P.hook(p, "client-status", call=call.pk), status_callback_event="answered", status_callback_method="POST")
        cl.identity(S.user_identity(u))
        cl.parameter(name="leadId", value=lead_id)
        cl.parameter(name="leadName", value=lead_name[:60])
    r.append(dial)
    return twiml(r)


@hook_view
def client_status(request, p):
    call = _call(request)
    if call and request.POST.get("CallStatus") in ("in-progress", "answered"):
        u = S.user_from_identity(request.POST.get("To"))
        if u:
            call.user, call.status, call.answered_at, call.seen = u, "in-progress", timezone.now(), True
            call.child_sid = request.POST.get("CallSid", "") or call.child_sid  # the rep's leg, for transfers
            call.save(update_fields=["user", "status", "answered_at", "seen", "child_sid"])
    return HttpResponse("")


@hook_view
def inbound_done(request, p):
    call = _call(request)
    st = PhoneSettings.load()
    if call and (call.meta or {}).get("room"):  # the rep's leg moved to a conference: the caller follows
        from . import rooms
        return twiml(rooms.join_twiml(call, "customer"))
    r = VoiceResponse()
    status = request.POST.get("DialCallStatus", "")
    if status == "completed" or not call:
        r.hangup()
        return twiml(r)
    num = PhoneNumber.objects.filter(number=call.to_number).first()
    if num and num.forward_to:
        r.dial(num.forward_to, caller_id=call.from_number)
        return twiml(r)
    if not num or num.voicemail:
        _say(r, st.voicemail_greeting)
        r.record(max_length=180, play_beep=True, recording_status_callback=P.hook(p, "recording", call=call.pk, vm=1),
                 action=P.hook(p, "vm-done"))
        return twiml(r)
    call.status = "no-answer"
    call.save(update_fields=["status"])
    r.hangup()
    return twiml(r)


@hook_view
def vm_done(request, p):
    r = VoiceResponse()
    r.hangup()
    return twiml(r)


# ---------------- dialer calls ----------------
@hook_view
def dialer_answer(request, p):
    call = _call(request)
    r = VoiceResponse()
    if not call or not call.campaign:
        r.hangup()
        return twiml(r)
    waited = int(request.GET.get("w") or 0)
    act = D.answered(call, request.POST.get("AnsweredBy", ""), waited)
    c = call.campaign
    a = act["action"]
    if a == "connect":
        dial = Dial()
        dial.conference(act["session"].conference, start_conference_on_enter=True, end_conference_on_exit=False, beep=False)
        r.append(dial)
    elif a == "wait":
        r.pause(length=1)
        r.redirect(P.hook(p, "dialer", call=call.pk, w=waited + 1), method="POST")
    elif a == "abandon":
        _say(r, c.abandon_message)
        r.hangup()
    elif a == "voicemail":
        if c.vm_drop_url:
            r.play(c.vm_drop_url)
        else:
            r.say(c.vm_drop_text)
        r.hangup()
    elif a == "broadcast":
        _broadcast(r, p, call, c)
    elif a == "bc_skip":
        _say(r, c.abandon_message)
        r.hangup()
    elif a == "ai":
        from aicalls.models import AICall
        ai = AICall.objects.create(kind="dialer", call=call, campaign=c, lead_id=call.lead_id, lead_name=call.lead_name,
                                   contact_name=call.contact_name, phone=call.to_number, voice_id=c.ai_voice_id, voice_name=c.ai_voice_name)
        return ai_stream_twiml(ai)
    else:
        r.hangup()
    return twiml(r)


def _broadcast(r, p, call, c, again=False):
    """Voice broadcast: the message, then press 1 for an agent / press 9 to stop these calls."""
    from twilio.twiml.voice_response import Gather
    g = Gather(num_digits=1, action=P.hook(p, "bc-key", call=call.pk), method="POST", timeout=6)
    if not again:
        if c.bc_message_url:
            g.play(c.bc_message_url)
        elif c.bc_message_text:
            g.say(c.bc_message_text)
    g.say((("Press 1 to speak with someone now. " if c.bc_press1 else "") + "To stop receiving these calls, press 9.").strip())
    r.append(g)
    if not again:  # no key: say the options once more
        r.redirect(P.hook(p, "bc-key", call=call.pk, again=1), method="POST")
    else:
        r.hangup()


@hook_view
def bc_key(request, p):
    """A key pressed during a voice broadcast (or no key: offer the options again)."""
    call = _call(request)
    r = VoiceResponse()
    if not call or not call.campaign:
        r.hangup()
        return twiml(r)
    c = call.campaign
    digit = request.POST.get("Digits", "")
    if not digit:
        if request.GET.get("again"):
            _broadcast(r, p, call, c, again=True)
        else:
            r.hangup()
        return twiml(r)
    act = D.broadcast_key(call, digit[:1])
    a = act["action"]
    if a == "connect":
        dial = Dial()
        dial.conference(act["session"].conference, start_conference_on_enter=True, end_conference_on_exit=False, beep=False)
        r.append(dial)
    elif a == "optout":
        r.say("You won't get these calls any more. Goodbye.")
        r.hangup()
    elif a == "no_agent":
        _say(r, c.bc_no_agent_text or "Sorry, everyone is busy right now. We'll call you back shortly.")
        r.hangup()
    else:
        r.hangup()
    return twiml(r)


# ---------------- conference rooms (transfers, adding people) ----------------
@hook_view
def dial_done(request, p):
    """A browser call's <Dial> ended. If the customer moved to a conference room, the rep joins them."""
    call = _call(request)
    if call and (call.meta or {}).get("room") and not call.ended_at:
        from . import rooms
        return twiml(rooms.join_twiml(call, "agent"))
    r = VoiceResponse()
    r.hangup()
    return twiml(r)


@hook_view
def room(request, p):
    """A leg redirected into the call's room."""
    from . import rooms
    call = _call(request)
    if not call:
        r = VoiceResponse()
        r.hangup()
        return twiml(r)
    return twiml(rooms.join_twiml(call, "customer" if request.GET.get("role") == "customer" else "agent"))


@hook_view
def room_part(request, p):
    from . import rooms
    call = _call(request)
    if call:
        rooms.part_status(call, request.GET.get("part", ""), request.POST.get("CallStatus", ""), request.POST.get("CallSid", ""))
    return HttpResponse("")


# ---------------- AI agent calls ----------------
def ai_stream_twiml(ai):
    """Connect the answered call to the voiceai service (Twilio Media Streams, both directions)."""
    from twilio.twiml.voice_response import Connect
    from voiceai.store import stream_token, ws_base
    r = VoiceResponse()
    conn = Connect()
    stream = conn.stream(url=f"{ws_base()}/voice-ai/stream")
    stream.parameter(name="token", value=stream_token(ai))
    r.append(conn)
    r.hangup()
    return twiml(r)


@hook_view
def ai_answer(request, p):
    """A test AI call was answered."""
    from aicalls.models import AICall
    call = _call(request)
    ai = AICall.objects.filter(call=call, status="starting").first() if call else None
    if not ai:
        r = VoiceResponse()
        r.hangup()
        return twiml(r)
    Call.objects.filter(pk=call.pk).update(status="in-progress", answered_at=timezone.now(), answered_by=request.POST.get("AnsweredBy", ""))
    return ai_stream_twiml(ai)


@hook_view
def ai_transfer(request, p):
    """The AI handed the call to a person (or a manager clicked Take over). The stream ends and the call comes here."""
    from aicalls.models import AICall
    call = _call(request)
    r = VoiceResponse()
    ai = AICall.objects.filter(call=call).order_by("-pk").first() if call else None
    target = ai.transfer_to if ai else ""
    sorry = "Sorry, nobody could take your call right now. We'll call you back soon. Goodbye."
    if target.startswith("agent:"):
        s = AgentSession.objects.filter(pk=int(target[6:] or 0), state="ready").first()
        if s:
            D.connect(call, s)
            dial = Dial()
            dial.conference(s.conference, start_conference_on_enter=True, end_conference_on_exit=False, beep=False)
            r.append(dial)
            return twiml(r)
        c = call.campaign
        target = f"number:{c.ai_transfer_number}" if c and c.ai_transfer_number else ""
    if target.startswith("number:"):
        dial = Dial(caller_id=call.from_number, timeout=25, answer_on_bridge=True, action=P.hook(p, "ai-transfer-done", call=call.pk))
        dial.number(target[7:])
        r.append(dial)
        return twiml(r)
    if target.startswith("client:"):
        from core.models import User
        u = User.objects.filter(pk=int(target[7:] or 0), is_active=True).first()
        if u:
            dial = Dial(timeout=25, answer_on_bridge=True, action=P.hook(p, "ai-transfer-done", call=call.pk))
            cl = dial.client()
            cl.identity(S.user_identity(u))
            cl.parameter(name="leadId", value=call.lead_id or "")
            cl.parameter(name="leadName", value=(call.lead_name or "AI call")[:60])
            r.append(dial)
            if call.user_id != u.pk:
                Call.objects.filter(pk=call.pk).update(user=u)
            return twiml(r)
    r.say(sorry)
    r.hangup()
    return twiml(r)


@hook_view
def ai_transfer_done(request, p):
    r = VoiceResponse()
    if request.POST.get("DialCallStatus") != "completed":
        r.say("Sorry, nobody could take your call right now. We'll call you back soon. Goodbye.")
    r.hangup()
    return twiml(r)


# ---------------- status and recordings ----------------
@hook_view
def status(request, p):
    d = request.POST
    call = _call(request)
    st = d.get("CallStatus", "")
    if not call:
        call = Call.objects.filter(sid=d.get("CallSid", "")).first() if d.get("CallSid") else None
        if not call:
            return HttpResponse("")
    if call.kind == "dialer":
        if st == "ringing" and call.status == "queued":
            Call.objects.filter(pk=call.pk).update(status="ringing")
        elif st in FINAL:
            D.ended(call, st, d.get("CallDuration"))
        return HttpResponse("")
    upd = {}
    if request.GET.get("leg") == "child":
        upd["child_sid"] = d.get("CallSid", "")
    if st == "in-progress" and not call.answered_at:
        upd.update(status="in-progress", answered_at=timezone.now())
    elif st == "ringing":
        upd["status"] = "ringing"
    elif st in FINAL:
        if call.status != "voicemail":
            upd["status"] = "completed" if st == "completed" and (call.answered_at or upd.get("answered_at")) else st if st != "completed" else "no-answer"
        upd["ended_at"] = timezone.now()
        if d.get("CallDuration"):
            upd["duration"] = int(d["CallDuration"])
        if call.kind == "inbound" and not call.answered_at and call.status != "voicemail":
            upd["seen"] = False
    if upd:
        Call.objects.filter(pk=call.pk).update(**upd)
    if call.kind == "ai" and st in FINAL:
        from aicalls.models import AICall
        AICall.objects.filter(call=call, status="starting").update(status="ended", ended_at=timezone.now(),
                                                                  error={"completed": ""}.get(st, f"The call ended before it was answered ({st})."))
    return HttpResponse("")


@hook_view
def recording(request, p):
    d = request.POST
    call = _call(request)
    if not call or d.get("RecordingStatus", "completed") != "completed":
        return HttpResponse("")
    call.recording_sid = d.get("RecordingSid", "")
    call.recording_url = d.get("RecordingUrl", "")
    call.recording_secs = int(d.get("RecordingDuration") or 0)
    fields = ["recording_sid", "recording_url", "recording_secs"]
    if request.GET.get("vm"):
        call.status, call.seen, call.ended_at = "voicemail", False, call.ended_at or timezone.now()
        fields += ["status", "seen", "ended_at"]
        if call.lead_id:
            S.log_activity(call.lead_id, "call", f"Voicemail from {call.contact_name or S.pretty(call.from_number)} ({call.recording_secs}s)",
                           "Voicemail", extra={"callId": call.pk, "recording": True})
            call.logged = True
            fields.append("logged")
    call.save(update_fields=fields)
    return HttpResponse("")


# ---------------- texts ----------------
@hook_view
def sms(request, p):
    d = request.POST
    media = [d.get(f"MediaUrl{i}") for i in range(int(d.get("NumMedia") or 0)) if d.get(f"MediaUrl{i}")]
    S.receive_sms(p, d.get("From"), d.get("To"), d.get("Body", ""), sid=d.get("MessageSid", ""), media=media)
    return HttpResponse(str(MessagingResponse()), content_type="text/xml")


@hook_view
def sms_status(request, p):
    d = request.POST
    sid = d.get("MessageSid", "")
    st = d.get("MessageStatus", "")
    if sid and st in ("sent", "delivered", "failed", "undelivered"):
        upd = {"status": st}
        if d.get("ErrorCode"):
            upd["error"] = f"Carrier error {d['ErrorCode']}"
        Sms.objects.filter(sid=sid).update(**upd)
    return HttpResponse("")
