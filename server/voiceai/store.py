"""Database side of a live AI call: everything the conversation needs to know before it starts,
and everything it writes back (transcript, timings, outcome, the lead's timeline, Do Not Call).

These are plain Django functions; the async service calls them through db(), which runs them in a
worker thread."""
import datetime
import logging
import os
import zoneinfo

from asgiref.sync import sync_to_async
from django.conf import settings
from django.core import signing
from django.db import close_old_connections
from django.utils import timezone

from aicalls.models import AICall, AISettings
from core.models import Record
from mail.models import MailSettings
from phone import dialer as D
from phone import providers as P
from phone import services as S
from phone.models import DEFAULT_DISPOSITIONS, AgentSession, Call
from . import brain as B

log = logging.getLogger("voiceai.store")
STREAM_SALT = "voiceai-stream"
FALLBACK_VOICE = "voice_478"  # a Mistral preset (English, US) used when nothing else is set
TEST_OPENING = "This is a test call from CRM Ninja. How does my voice sound on your phone?"
TEST_SCRIPT = ("This is a test of the AI calling setup, and you're talking to the person who set it up. Chat naturally for a "
               "minute: answer their questions about how the call sounds and works. If they ask to be transferred, transfer them. "
               "When they're done, say goodbye and end the call with the outcome that fits best.")
PRACTICE_OPENING = "Hi, this is a practice call. Go ahead and talk to me like a customer would."


def db(fn):
    """Run a Django function from async code, in a worker thread with a healthy DB connection."""
    def run(*a, **kw):
        close_old_connections()
        return fn(*a, **kw)
    return sync_to_async(run, thread_sensitive=False)


# ---------------- stream tokens ----------------
def stream_token(aicall):
    return signing.dumps({"a": aicall.pk}, salt=STREAM_SALT)


def check_token(token, max_age=600):
    try:
        return int(signing.loads(token or "", salt=STREAM_SALT, max_age=max_age)["a"])
    except Exception:
        return None


def ws_base():
    """wss://crm.example.com from PUBLIC_URL (http://… becomes ws://… for local runs)."""
    u = settings.PUBLIC_URL.rstrip("/")
    return "wss://" + u[8:] if u.startswith("https://") else "ws://" + u[7:] if u.startswith("http://") else u


# ---------------- before the call ----------------
def _lead_ctx(lead_id, phone):
    """Fill-in values for this lead and the contact whose number we called."""
    rec = Record.objects.filter(collection="leads", rid=lead_id).first() if lead_id else None
    d = (rec.data or {}) if rec else {}
    contact = {}
    for c in d.get("contacts") or []:
        if isinstance(c, dict) and phone and phone in [S.norm(x) for x in [c.get("phone")] + list(c.get("otherPhones") or [])]:
            contact = c
            break
    name = contact.get("name") or ""
    return {"contact.first_name": name.split()[0] if name.split() else "", "contact.name": name, "contact.title": contact.get("title") or "",
            "lead.name": d.get("name") or "", "lead.phone": S.pretty(phone) if phone else "",
            "_custom": {**{k: v for k, v in d.items() if isinstance(v, (str, int, float))}, **(d.get("custom") or {})}}


def _local_time(phone):
    z = S.tz_of(phone) if phone else ""
    try:
        t = timezone.now().astimezone(zoneinfo.ZoneInfo(z)) if z else timezone.localtime()
    except Exception:
        t = timezone.localtime()
    return t.strftime("%A, %I:%M %p").replace(" 0", " ")


def setup(aicall_id, claim=True):
    """Everything the conversation needs. claim=True marks the call as taken (a stream token works once)."""
    a = AICall.objects.select_related("campaign", "call").filter(pk=aicall_id).first()
    if not a:
        return None
    if claim:
        if a.status != "starting":
            return None
        AICall.objects.filter(pk=a.pk).update(status="live", answered_at=timezone.now())
    s = AISettings.load()
    c = a.campaign
    company = MailSettings.get().company or ""
    ctx = {**_lead_ctx(a.lead_id, a.phone), "company": company}
    disclosure = B.fill(s.disclosure_text, ctx).strip() if s.disclosure_on else ""
    if a.kind == "test" and not c:
        opening, script, goal = TEST_OPENING, TEST_SCRIPT, "Let the tester hear how the AI sounds and behaves."
    elif a.kind == "practice" and not c:
        opening, script, goal = PRACTICE_OPENING, "Play a friendly AI sales assistant for the company. Keep it short.", ""
    else:
        opening = B.fill(c.ai_opening_line, ctx).strip() if c else ""
        script = B.fill(c.ai_script, ctx) if c else ""
        goal = B.fill(c.ai_goal, ctx) if c else ""
    first = " ".join(x for x in (disclosure, opening) if x).strip() or "Hi, do you have a minute?"
    outcomes = [(d.get("k"), d.get("n") or d.get("k")) for d in (D.dispositions(c) if c else DEFAULT_DISPOSITIONS) if d.get("k")]
    can_transfer, _, _ = transfer_target(a, check_only=True)
    voice = a.voice_id or (c.ai_voice_id if c else "") or s.default_voice_id or FALLBACK_VOICE
    info = {"company": company, "contact_name": ctx["contact.name"], "lead_name": ctx["lead.name"] or a.lead_name,
            "local_time": _local_time(a.phone) if a.kind != "practice" else "", "goal": goal, "opening": first,
            "max_minutes": (c.ai_max_minutes if c else 3) or 5, "script": script, "can_transfer": can_transfer}
    return {"id": a.pk, "kind": a.kind, "mistral_key": s.mistral_api_key, "anthropic_key": s.anthropic_api_key,
            "voice_id": voice, "tts_model": settings.MISTRAL_TTS_MODEL, "opening": first, "outcomes": outcomes,
            "can_transfer": can_transfer, "max_secs": int(info["max_minutes"]) * 60,
            "system": B.system_prompt(info), "tools": B.tools(outcomes, can_transfer)}


# ---------------- during the call ----------------
def add_line(aicall_id, who, text, t, cut=False):
    a = AICall.objects.filter(pk=aicall_id).only("transcript").first()
    if not a:
        return
    line = {"who": who, "text": text, "t": round(t, 1)}
    if cut:
        line["cut"] = True
    AICall.objects.filter(pk=aicall_id).update(transcript=(a.transcript or []) + [line])


def add_timing(aicall_id, timing):
    a = AICall.objects.filter(pk=aicall_id).only("timings").first()
    if a:
        AICall.objects.filter(pk=aicall_id).update(timings=(a.timings or []) + [timing])


def set_error(aicall_id, msg):
    AICall.objects.filter(pk=aicall_id).update(error=str(msg)[:1000])


def add_dnc(aicall_id, reason):
    a = AICall.objects.filter(pk=aicall_id).first()
    if a and a.phone and a.kind != "practice":
        S.add_dnc(a.phone, f"Asked the AI: {reason}"[:120], "disposition")


def transfer_target(a, check_only=False):
    """(ok, target, why_not). target: 'agent:<session id>', 'number:+1555…' or 'client:<user id>'."""
    if a.kind == "practice":
        return True, "practice", ""
    if a.kind == "test":
        return (True, f"client:{a.user_id}", "") if a.user_id else (False, "", "Nobody is set to take test transfers.")
    c = a.campaign
    if not c or c.ai_transfer_to == "none":
        return False, "", "This campaign doesn't transfer calls."
    if c.ai_transfer_to == "number":
        return (True, f"number:{c.ai_transfer_number}", "") if c.ai_transfer_number else (False, "", "No transfer number is set.")
    if check_only:
        return True, "agents", ""
    s = AgentSession.objects.filter(campaign=c, state="ready").order_by("idle_since", "since").first()
    if s:
        return True, f"agent:{s.pk}", ""
    if c.ai_transfer_number:
        return True, f"number:{c.ai_transfer_number}", ""
    return False, "", "Nobody on the team is free right now."


def transfer(aicall_id, reason):
    """Send the live call to a person. Returns (ok, message for the AI)."""
    a = AICall.objects.select_related("campaign", "call", "call__provider").filter(pk=aicall_id).first()
    if not a:
        return False, "The call record is missing."
    ok, target, why = transfer_target(a)
    if not ok:
        return False, why + " Offer to have someone call them back instead."
    a.status, a.transferred, a.transfer_to = "transferring", True, target
    a.save(update_fields=["status", "transferred", "transfer_to"])
    if a.kind == "practice":
        return True, "Transferred (practice)."
    call = a.call
    if not call or not call.sid or not call.provider:
        return False, "This call can't be transferred."
    try:
        P.get(call.provider).redirect(call.sid, P.hook(call.provider, "ai-transfer", call=call.pk))
    except P.ProviderError as e:
        a.status, a.transferred = "live", False
        a.save(update_fields=["status", "transferred"])
        return False, f"The transfer didn't go through ({e}). Offer a callback instead."
    return True, "Transferring."


def hangup(aicall_id):
    a = AICall.objects.select_related("call", "call__provider").filter(pk=aicall_id).first()
    if a and a.call and a.call.sid and a.call.provider:
        P.get(a.call.provider).hangup(a.call.sid)


# ---------------- after the call ----------------
def _rate(name, default=0.0):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def cost(usage, minutes):
    """Dollar estimate from usage. Claude rates default to Sonnet 5.5 list prices; set the others in .env."""
    parts = {"claude": usage.get("in_tokens", 0) / 1e6 * _rate("AI_RATE_CLAUDE_IN_PER_M", 2.0)
             + usage.get("out_tokens", 0) / 1e6 * _rate("AI_RATE_CLAUDE_OUT_PER_M", 10.0),
             "tts": usage.get("tts_chars", 0) / 1000 * _rate("AI_RATE_TTS_PER_1K_CHARS"),
             "stt": usage.get("stt_secs", 0) / 60 * _rate("AI_RATE_STT_PER_MIN"),
             "phone": minutes * _rate("AI_RATE_PHONE_PER_MIN")}
    missing = [k for k, env in (("tts", "AI_RATE_TTS_PER_1K_CHARS"), ("stt", "AI_RATE_STT_PER_MIN"), ("phone", "AI_RATE_PHONE_PER_MIN"))
               if not os.environ.get(env)]
    out = {k: round(v, 4) for k, v in parts.items()}
    out["total"] = round(sum(parts.values()), 4)
    if missing:
        out["notSet"] = missing
    return out


def finish(aicall_id, outcome="", summary="", callback_minutes=None, usage=None, error="", failed=False):
    """The conversation is over: save the result, apply the disposition and log it on the lead."""
    a = AICall.objects.select_related("campaign", "call").filter(pk=aicall_id).first()
    if not a or a.ended_at:
        return
    now = timezone.now()
    a.ended_at = now
    if a.status != "transferring" or failed:
        a.status = "failed" if failed else "ended"
    elif a.status == "transferring":
        a.status = "ended"
    c = a.campaign
    names = {d.get("k"): d.get("n") for d in (D.dispositions(c) if c else DEFAULT_DISPOSITIONS)}
    if outcome:
        a.outcome, a.outcome_name = outcome, names.get(outcome, outcome)
    if a.transferred and not outcome:
        a.outcome_name = "Transferred to a person"
    a.summary = (summary or a.summary or "").strip()
    if callback_minutes:
        a.callback_at = now + datetime.timedelta(minutes=max(5, min(int(callback_minutes), 60 * 24 * 30)))
    a.usage = usage or a.usage
    mins = ((now - a.answered_at).total_seconds() / 60) if a.answered_at else 0
    a.cost = cost(a.usage or {}, mins)
    if error:
        a.error = str(error)[:1000]
    a.save()
    call = a.call
    if a.kind == "practice" or not call:
        return
    if a.kind == "dialer" and c and outcome:
        try:
            D.ai_dispose(call, outcome, a.summary, a.callback_at)
        except Exception:
            log.exception("AI disposition failed for call %s", call.pk)
    elif a.kind == "dialer" and failed and call.dialer_lead_id and not a.transferred:
        D.retry(call.dialer_lead, "failed")  # the AI broke down: treat it like a failed call (retry rules apply)
    call.refresh_from_db()
    if a.lead_id and not call.logged:
        secs = int(mins * 60)
        who = a.contact_name or S.pretty(a.phone)
        text = f"AI call with {who} ({secs // 60}:{secs % 60:02d})" + (" · transferred to a person" if a.transferred else "")
        if a.summary:
            text += f"\n{a.summary}"
        S.log_activity(a.lead_id, "call", text, a.outcome_name or ("Transferred" if a.transferred else "AI call"),
                       extra={"callId": call.pk, "aiCallId": a.pk, **({"recording": True} if call.recording_url else {})})
        Call.objects.filter(pk=call.pk).update(logged=True, disposition=call.disposition or a.outcome_name, notes=call.notes or a.summary)


def new_practice(user, campaign_id=None, voice_id="", voice_name=""):
    from phone.models import DialerCampaign
    c = DialerCampaign.objects.filter(pk=campaign_id).first() if campaign_id else None
    return AICall.objects.create(kind="practice", user=user, campaign=c, voice_id=voice_id, voice_name=voice_name,
                                 lead_name="Practice", status="starting").pk


def user_from_session(session_key):
    """The signed-in CRM user for a Django session cookie, or None."""
    from django.contrib.auth import get_user_model
    from django.contrib.sessions.backends.db import SessionStore
    if not session_key:
        return None
    try:
        uid = SessionStore(session_key=session_key).get("_auth_user_id")
    except Exception:
        return None
    u = get_user_model().objects.filter(pk=uid, is_active=True).first() if uid else None
    return u if u and (u.is_admin_role or u.has_area("dialer")) else None
