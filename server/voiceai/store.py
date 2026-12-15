"""Database side of a live AI call: everything the conversation needs to know before it starts,
and everything it writes back (transcript, timings, outcome, the lead's timeline, Do Not Call).

These are plain Django functions; the async service calls them through db(), which runs them in a
worker thread."""
import datetime
import logging
import os
import re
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
    if a.kind == "setup":
        return _setup_cfg(a, s, c, company)
    ctx = {**_lead_ctx(a.lead_id, a.phone), "company": company}
    disclosure = B.tidy(B.fill(s.disclosure_text, ctx)) if s.disclosure_on else ""
    if a.kind == "test" and not c:
        opening, script, goal = TEST_OPENING, TEST_SCRIPT, "Let the tester hear how the AI sounds and behaves."
    elif a.kind == "practice" and not c:
        opening, script, goal = PRACTICE_OPENING, "Play a friendly AI sales assistant for the company. Keep it short.", ""
    else:
        opening = B.tidy(B.fill(c.ai_opening_line, ctx)) if c else ""
        script = B.fill(c.ai_script, ctx) if c else ""
        goal = B.fill(c.ai_goal, ctx) if c else ""
    first = " ".join(x for x in (disclosure, opening) if x).strip() or "Hi, do you have a minute?"
    outcomes = [(d.get("k"), d.get("n") or d.get("k")) for d in (D.dispositions(c) if c else DEFAULT_DISPOSITIONS) if d.get("k")]
    can_transfer, _, _ = transfer_target(a, check_only=True)
    voice = pick_voice(s, a.voice_id, c.ai_voice_id if c else "")
    info = {"company": company, "contact_name": ctx["contact.name"], "lead_name": ctx["lead.name"] or a.lead_name,
            "local_time": _local_time(a.phone) if a.kind != "practice" else "", "goal": goal, "opening": first,
            "instructions": s.instructions, "knowledge": s.knowledge, "reply_length": s.reply_length,
            "max_minutes": (c.ai_max_minutes if c else 3) or 5, "disclose": bool(s.disclosure_on), "script": script, "can_transfer": can_transfer,
            "ask_for": [x["n"] for x in _collect_items(c) if x["ask"]] if a.kind in ("dialer", "test") else []}
    can_book = bool(c and c.ai_book and a.kind in ("dialer", "test", "practice"))
    if can_book:
        from cal.booking import caller_zone
        today = timezone.now().astimezone(caller_zone(a.phone))
        info.update(can_book=True, today=f"{today:%A, %B} {today.day}, {today.year} ({today:%Y-%m-%d})",
                    email=_contact_email(a.lead_id, a.phone))
    return {"id": a.pk, "kind": a.kind, **speech_cfg(s), "anthropic_key": s.anthropic_api_key,
            "voice_id": voice, "opening": first, "outcomes": outcomes,
            "can_transfer": can_transfer, "max_secs": int(info["max_minutes"]) * 60,
            "system": B.system_prompt(info), "tools": B.tools(outcomes, can_transfer, can_book), **behaviour(s)}


def _contact_email(lead_id, phone):
    from cal.booking import _lead_contact
    return (_lead_contact(lead_id, phone)[2].get("email") or "") if lead_id else ""


# ---------------- booking a meeting during the call ----------------
def find_times(aicall_id, inp):
    """find_meeting_times: (ok, text for the AI)."""
    from cal import booking as BK
    a = AICall.objects.select_related("campaign").filter(pk=aicall_id).first()
    c = a.campaign if a else None
    if not c or not c.ai_book:
        return False, "Booking isn't available on this call. Offer to have someone email them to set a time."
    host = BK.host_for(c, a.lead_id)
    if not host:
        return False, "There's no calendar to book on. Offer to have someone email them to set a time."
    on = None
    if inp.get("date"):
        try:
            on = datetime.date.fromisoformat(str(inp["date"])[:10])
        except ValueError:
            on = None
    part = inp.get("part_of_day") if inp.get("part_of_day") in ("morning", "afternoon") else "any"
    times = BK.open_times(c, host, a.phone, on_date=on, part=part)
    if not times and (on or part != "any"):
        times = BK.open_times(c, host, a.phone)
        if times:
            pre = "Nothing open then. The soonest open times instead"
        else:
            pre = ""
    else:
        pre = "Open times"
    if not times:
        return True, "No open times in the next three weeks. Offer to have someone email them to set a time."
    lst = "; ".join(f"{BK.spoken(t, a.phone)} (start: {t.isoformat()})" for t in times)
    return True, f"{pre}, in their time, {c.ai_book_minutes or 30} minutes each: {lst}. Offer two of these."


def book_meeting(aicall_id, inp):
    """book_meeting: (ok, text for the AI). Practice calls don't book anything."""
    from cal import booking as BK
    a = AICall.objects.select_related("campaign").filter(pk=aicall_id).first()
    if not a:
        return False, "This call is gone."
    try:
        start = BK.parse_start(inp.get("start"))
        if a.kind == "practice":
            why = BK.fits(a.campaign, start, a.phone) if a.campaign else ""
            if why:
                return False, why
            return True, f"Practice call, so nothing was booked. On a real call this books {BK.spoken(start, a.phone)} and emails the invitation."
        ap = BK.book(a, start, email=inp.get("email") or "", name=str(inp.get("name") or "")[:150], notes=str(inp.get("notes") or "")[:1000])
    except BK.BookingError as e:
        return False, str(e)
    except Exception:
        log.exception("Booking a meeting on AI call %s failed", aicall_id)
        return False, "The calendar had a problem. Offer to have someone email them to set a time."
    return True, (f"Booked: {BK.spoken(ap.start, a.phone)} their time, {c_minutes(a)} minutes. The invitation with the video link goes to "
                  f"{ap.contact_email}" + (" shortly." if ap.video or ap.meet_url else ", and someone will send the meeting link."))


def c_minutes(a):
    return (a.campaign.ai_book_minutes if a.campaign else 30) or 30


def _collect_items(c):
    from mail.aifollow import collect_items
    return collect_items(c)


def speech_cfg(s):
    """The voice service in use (Mistral or ElevenLabs), its key and voice model."""
    from aicalls import providers as AP
    p = s.speech_provider or "mistral"
    return {"speech": p, "speech_key": s.speech_key, "mistral_key": s.mistral_api_key, "tts_model": AP.tts_model(p)}


def pick_voice(s, *choices):
    """The first voice (the call's, then the campaign's, then the default) that belongs to the voice service in use."""
    from aicalls import providers as AP
    p = s.speech_provider or "mistral"
    for v in (*choices, s.default_voice["id"]):
        if AP.voice_fits(p, v):
            return v
    return AP.FALLBACK_VOICE.get(p, FALLBACK_VOICE)


SILENCE_MS = {"fast": 350, "normal": 500, "patient": 800}


def behaviour(s):
    """Response speed and interruption settings from Admin > AI calling > Agent training."""
    return {"silence_ms": SILENCE_MS.get(s.response_speed, 500), "interruptions": s.interruptions or "normal"}


def _setup_cfg(a, s, c, company):
    """A set-up call: the AI interviews the campaign owner and proposes settings."""
    from aicalls import providers as AP
    from phone.views import AI_FIELDS
    cur = {k: getattr(c, k) for k in [*AI_FIELDS, "calling_hours", "hours_start", "hours_end", "days", "max_attempts", "retry_minutes"]} if c else {}
    cur["dispositions"] = D.dispositions(c) if c else []
    voices = AP.voices(s.speech_key, provider=s.speech_provider)[0] if s.speech_key else []
    first = (a.user.display_name.split() or [""])[0] if a.user else ""
    opening = (f"Hi {first}! " if first else "Hi! ") + (f"I'm here to help you set up the AI agent for {c.name}. " if c else "") + \
        "To start, what are these calls for, and who will the AI be calling?"
    info = {"user": a.user.display_name if a.user else "", "company": company, "campaign": c.name if c else "", "current": cur,
            "voices": [{"id": v["id"], "name": v.get("name"), "languages": v.get("languages"), "gender": v.get("gender")} for v in voices]}
    return {"id": a.pk, "kind": "setup", **speech_cfg(s), "anthropic_key": s.anthropic_api_key,
            "voice_id": pick_voice(s, a.voice_id, c.ai_voice_id if c else ""),
            "opening": opening, "outcomes": [], "can_transfer": False, "max_secs": 25 * 60,
            "system": B.setup_prompt(info), "tools": B.setup_tools(), "voice_ids": {v["id"]: v.get("name") or v["id"] for v in voices}, **behaviour(s)}


def _slug(n, taken):
    k = (re.sub(r"[^a-z0-9]+", "_", n.lower()).strip("_") or "result")[:40]
    base, i = k, 2
    while k in taken:
        k, i = f"{base}_{i}", i + 1
    taken.add(k)
    return k


def propose(aicall_id, inp, voice_ids=None):
    """Check settings the AI wrote down on a set-up call and add them to the proposal. Returns (ok, message for the AI)."""
    a = AICall.objects.filter(pk=aicall_id).first()
    if not a:
        return False, "The set-up record is missing."
    got, bad = {}, []

    def num(k, lo, hi):
        try:
            v = int(inp[k])
        except (TypeError, ValueError):
            return bad.append(f"{k} must be a whole number")
        if not lo <= v <= hi:
            return bad.append(f"{k} must be between {lo} and {hi}")
        got[k] = v

    for k, cap in (("ai_goal", 300), ("ai_opening_line", 600), ("ai_script", 12000)):
        if k in inp:
            got[k] = str(inp[k] or "").strip()[:cap]
    if "ai_voice_id" in inp:
        v = str(inp["ai_voice_id"] or "").strip()
        if voice_ids and v in voice_ids:
            got["ai_voice_id"], got["ai_voice_name"] = v, voice_ids[v]
        else:
            bad.append(f"{v or 'that'} isn't a voice id from the list")
    if "ai_transfer_to" in inp:
        if inp["ai_transfer_to"] in ("agents", "number", "none"):
            got["ai_transfer_to"] = inp["ai_transfer_to"]
        else:
            bad.append("ai_transfer_to must be agents, number or none")
    if "ai_transfer_number" in inp:
        n = S.norm(str(inp["ai_transfer_number"] or ""))
        if n:
            got["ai_transfer_number"] = n
        else:
            bad.append("the transfer number doesn't look like a phone number")
    for k, lo, hi in (("ai_max_minutes", 1, 60), ("ai_concurrent", 1, 50), ("max_attempts", 1, 20), ("retry_minutes", 1, 60 * 24 * 14)):
        if k in inp:
            num(k, lo, hi)
    if "calling_hours" in inp:
        got["calling_hours"] = bool(inp["calling_hours"])
    for k in ("hours_start", "hours_end"):
        if k in inp:
            m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(inp[k] or "").strip())
            if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
                got[k] = f"{int(m.group(1)):02d}:{m.group(2)}"
            else:
                bad.append(f"{k} must be a 24-hour time like 09:00")
    if "days" in inp:
        days = inp["days"] if isinstance(inp["days"], list) else []
        if all(isinstance(d, int) and 0 <= d <= 6 for d in days):
            got["days"] = sorted(set(days))
        else:
            bad.append("days must be numbers 0 (Monday) to 6 (Sunday)")
    if "dispositions" in inp:
        out, taken = [], set()
        for d in inp["dispositions"] if isinstance(inp["dispositions"], list) else []:
            n, then = str((d or {}).get("name") or "").strip()[:60], (d or {}).get("then")
            if not n or then not in ("done", "retry", "callback", "next_number", "dnc"):
                continue
            x = {"k": _slug(n, taken), "n": n, then: True}
            if then == "dnc":
                x["done"] = True
            out.append(x)
        if out:
            got["dispositions"] = out
        else:
            bad.append("dispositions need a name and what happens next")
    if got:
        a.proposed = {**(a.proposed or {}), **got}
        a.save(update_fields=["proposed"])
    if bad:
        return False, "Saved what was valid. Not saved: " + "; ".join(bad) + ". Ask about these again."
    return True, "Written down. They'll see it on screen."


def proposed(aicall_id):
    a = AICall.objects.filter(pk=aicall_id).only("proposed").first()
    return (a.proposed or {}) if a else {}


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
    if a.kind == "setup":
        return False, "", "Set-up calls don't transfer."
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
    if a.kind in ("practice", "setup") or not call:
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
    if a.kind in ("dialer", "test") and c and not failed and a.answered_at and (a.outcome or a.kind == "test"):
        try:
            from mail import aifollow
            if aifollow.collect_items(c) and a.transcript:
                AICall.objects.filter(pk=a.pk).update(collect_state="pending")  # the mail worker pulls out what was learned
            aifollow.queue(a)
        except Exception:
            log.exception("AI follow-up for call %s failed", a.pk)


def new_practice(user, campaign_id=None, voice_id="", voice_name="", setup=False):
    from phone.models import DialerCampaign
    c = DialerCampaign.objects.filter(pk=campaign_id).first() if campaign_id else None
    if setup and not c:
        return None
    return AICall.objects.create(kind="setup" if setup else "practice", user=user, campaign=c, voice_id=voice_id, voice_name=voice_name,
                                 lead_name="Set-up call" if setup else "Practice", status="starting").pk


def audit_listen(user_id, aicall_id, what):
    """Listening in and barging in are written to the audit log."""
    try:
        from core.models import AuditLog
        AuditLog.objects.create(user_id=user_id, action=what[:12], collection="ai_calls", rid=str(aicall_id))
    except Exception:
        log.exception("audit failed")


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
