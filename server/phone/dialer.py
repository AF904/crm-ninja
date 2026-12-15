"""The dialer engine.

How a predictive call works (Twilio):
  1. Each agent's browser joins their own silent conference room ("agent line").
  2. Every second the phone worker works out how many lines to dial for each running
     campaign (ready agents x lines-per-agent, minus calls already ringing) and starts them.
  3. When a call is answered (and, with machine detection on, a person answered), Twilio asks
     us what to do. We give the call to the agent who has waited longest by sending it into
     their room. If nobody is free within a couple of seconds, the caller hears the abandon
     message and the call counts as abandoned.
  4. When the caller hangs up the agent goes to wrap-up, picks a disposition, and is ready again.

Power mode dials one line for each ready agent and keeps that agent for it, so nothing is
abandoned. Preview mode shows the agent the lead first and dials when they click Call.
Practice mode plays all of this out with pretend calls."""
import datetime
import logging
import math
import random
import time

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from core.models import Record, User
from . import providers as P
from . import services as S
from .models import DEFAULT_DISPOSITIONS, AgentSession, Call, DialerCampaign, DialerLead, PhoneNumber, PhoneSettings

log = logging.getLogger("dialer")
HUMAN = ("human", "unknown", "")
LIVE = ("queued", "ringing")
STALE_AGENT_SECS = 45


def now():
    return timezone.now()


def dispositions(c):
    return c.dispositions or DEFAULT_DISPOSITIONS


# ---------------- numbers to call from ----------------
_rr = {}


def caller_for(c, phone):
    qs = PhoneNumber.objects.filter(provider=c.provider, voice=True, dialer=True)
    if c.caller_ids:
        qs = qs.filter(pk__in=c.caller_ids)
    nums = list(qs)
    if not nums:
        return ""
    if c.local_presence:
        ac = S.area_code(phone)
        same = [n for n in nums if ac and S.area_code(n.number) == ac]
        if same:
            return random.choice(same).number
        reg = S.region_of(phone)
        near = [n for n in nums if reg and (n.region or S.region_of(n.number)) == reg]
        if near:
            return random.choice(near).number
    i = _rr.get(c.pk, 0)
    _rr[c.pk] = i + 1
    return nums[i % len(nums)].number


# ---------------- stats ----------------
def stats(c, since=None):
    since = since or timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    calls = Call.objects.filter(campaign=c, kind="dialer", started_at__gte=since)
    dialed = calls.count()
    if c.mode == "ai":  # the AI takes every live answer
        connected = calls.filter(answered_at__isnull=False).exclude(status__in=["abandoned", "machine", "no-answer", "busy", "failed"]).count()
    else:
        connected = calls.filter(agent__isnull=False, answered_at__isnull=False).exclude(status="abandoned").count()
    abandoned = calls.filter(status="abandoned").count()
    machines = calls.filter(status="machine").count()
    no_answer = calls.filter(status__in=["no-answer", "busy"]).count()
    failed = calls.filter(status__in=["failed", "canceled"]).count()
    talk = calls.filter(agent__isnull=False).aggregate(s=Sum("duration"))["s"] or 0
    humans = connected + abandoned
    q = DialerLead.objects.filter(campaign=c).values("status").annotate(n=Count("id"))
    queue = {r["status"]: r["n"] for r in q}
    due = DialerLead.objects.filter(campaign=c, status__in=["pending", "callback"]).filter(Q(next_at__isnull=True) | Q(next_at__lte=now())).count()
    agents = AgentSession.objects.filter(campaign=c).exclude(state="offline")
    month = Call.objects.filter(campaign=c, kind="dialer", started_at__gte=now() - datetime.timedelta(days=30))
    m_ab = month.filter(status="abandoned").count()
    m_h = month.filter(agent__isnull=False, answered_at__isnull=False).exclude(status="abandoned").count() + m_ab
    return {"dialed": dialed, "connected": connected, "abandoned": abandoned, "machines": machines, "noAnswer": no_answer,
            "failed": failed, "answerRate": round(100 * humans / dialed, 1) if dialed else 0,
            "abandonRate": round(100 * abandoned / humans, 2) if humans else 0,
            "abandonRate30": round(100 * m_ab / m_h, 2) if m_h else 0,
            "avgTalk": round(talk / connected) if connected else 0, "talkSecs": talk,
            "inFlight": Call.objects.filter(campaign=c, kind="dialer", status__in=LIVE).count(),
            "onCalls": Call.objects.filter(campaign=c, kind="dialer", status="in-progress").count(),
            "queue": queue, "due": due, "ratio": round(c.cur_ratio or c.dial_ratio, 2),
            "agents": {s: agents.filter(state=s).count() for s in ("ready", "on_call", "wrap", "paused", "reserved", "connecting")}}


# ---------------- pacing ----------------
def lines_wanted(c, ready):
    if ready <= 0:
        return 0, c.cur_ratio or c.dial_ratio
    in_flight = Call.objects.filter(campaign=c, kind="dialer", status__in=LIVE).count()
    if c.mode == "power":
        return max(0, ready - 0), 1.0  # power reserves an agent per call, so ready excludes reserved
    ratio = max(1.0, c.dial_ratio)
    recent = Call.objects.filter(campaign=c, kind="dialer", started_at__gte=now() - datetime.timedelta(minutes=30)).exclude(status__in=LIVE)
    dialed = recent.count()
    if c.auto_ratio and dialed >= 10:
        humans = recent.filter(Q(answered_by__in=HUMAN, answered_at__isnull=False) | Q(status="abandoned")).count()
        rate = max(humans / dialed, 0.05)
        ratio = 1 / rate
    ratio = min(max(ratio, 1.0), max(c.max_ratio, 1.0))
    if c.max_abandon_pct is not None:
        today = stats(c)
        ab, humans = today["abandoned"], today["connected"] + today["abandoned"]
        if humans >= 10 and ab:
            pct = 100 * ab / humans
            if pct > c.max_abandon_pct:
                ratio = max(1.0, ratio * c.max_abandon_pct / pct)
            elif pct > 0.8 * c.max_abandon_pct:
                ratio = max(1.0, ratio * 0.9)
    return max(0, math.ceil(ready * ratio) - in_flight), ratio


def due_leads(c, n, session=None):
    """Up to n queue entries that may be dialed now. Marks out-of-hours and DNC ones as it goes."""
    s = PhoneSettings.load()
    out = []
    qs = DialerLead.objects.filter(campaign=c, status__in=["pending", "callback"]).filter(Q(next_at__isnull=True) | Q(next_at__lte=now()))
    if session:
        qs = qs.filter(Q(callback_user__isnull=True) | Q(callback_user=session.user))
    else:
        qs = qs.filter(callback_user__isnull=True)
    qs = qs.order_by("status", "-priority", "attempts", "id")  # 'callback' sorts before 'pending': callbacks first
    for dl in qs[: max(n * 4, 20)]:
        if len(out) >= n:
            break
        if not dl.phone:
            if not advance_phone(dl):
                dl.status, dl.last_result = "failed", "no number"
                dl.save(update_fields=["status", "last_result"])
                continue
        if s.dnc_check and S.is_dnc(dl.phone):
            while S.is_dnc(dl.phone):
                if not advance_phone(dl, save=False):
                    dl.status, dl.last_result = "dnc", "Do Not Call list"
                    break
            dl.save()
            if dl.status == "dnc":
                continue
        if c.mode in ("ai", "broadcast") and c.ai_consent_only and not S.call_allowed(c, dl.lead_id, dl.phone):
            while not S.call_allowed(c, dl.lead_id, dl.phone):
                if not advance_phone(dl, save=False):
                    dl.status, dl.last_result = "skipped", "No AI call consent" if c.mode == "ai" else "No consent for recorded calls"
                    break
            dl.save()
            if dl.status == "skipped":
                hand_to_people(c, dl)
                continue
        if c.calling_hours and not S.in_hours(dl.phone, c.hours_start, c.hours_end, c.days or None):
            dl.next_at = S.next_open(dl.phone, c.hours_start, c.hours_end, c.days or None)
            dl.save(update_fields=["next_at"])
            continue
        out.append(dl)
    return out


def hand_to_people(c, dl):
    """A lead the AI / broadcast can't call goes to the campaign's human campaign, if it has one."""
    to = c.nonconsent_campaign
    if not to or to.pk == c.pk or to.mode in ("ai", "broadcast"):
        return None
    new, made = DialerLead.objects.get_or_create(campaign=to, lead_id=dl.lead_id, defaults={
        "lead_name": dl.lead_name, "phones": dl.phones, "phone": (dl.phones or [{}])[0].get("phone", "") if dl.phones else dl.phone,
        "contact_name": (dl.phones or [{}])[0].get("name", "") if dl.phones else dl.contact_name, "priority": dl.priority})
    dl.last_result = f"Moved to {to.name} (no consent, not a landline)"[:100]
    dl.save(update_fields=["last_result"])
    return new


def advance_phone(dl, save=True):
    """Move to the next number on the lead. False when there isn't one."""
    phones = dl.phones or []
    i = dl.phone_idx + (1 if dl.phone else 0)
    if not dl.campaign.all_numbers and dl.phone:
        return False
    if i >= len(phones):
        return False
    dl.phone_idx = i
    dl.phone = phones[i]["phone"]
    dl.contact_name = phones[i].get("name", "")
    if save:
        dl.save(update_fields=["phone_idx", "phone", "contact_name"])
    return True


# ---------------- placing calls ----------------
def place(c, dl, session=None):
    """Start one dialer call. session: an agent kept for this call (power and preview modes)."""
    p = c.provider
    frm = caller_for(c, dl.phone)
    call = Call.objects.create(provider=p, direction="out", kind="dialer", from_number=frm, to_number=dl.phone, lead_id=dl.lead_id,
                               lead_name=dl.lead_name, contact_name=dl.contact_name, status="queued", campaign=c, dialer_lead=dl,
                               agent=session, user=session.user if session else None)
    dl.status, dl.attempts, dl.last_attempt = "dialing", dl.attempts + 1, now()
    dl.save(update_fields=["status", "attempts", "last_attempt"])
    if session:
        AgentSession.objects.filter(pk=session.pk).update(state="reserved", current_lead=dl, current_call=call, since=now())
    if not frm:
        return fail(call, "No caller ID: mark at least one number for the dialer under Admin > Phone.")
    if p.kind == "practice":
        call.sid = P.get(p).call(frm, dl.phone, "", "")
        call.meta = {"sim": simulate_plan(c)}
        call.save(update_fields=["sid", "meta"])
        return call
    bc = c.mode == "broadcast"
    amd_mode = "DetectMessageEnd" if bc or (c.amd and c.amd_action == "voicemail") else "Enable"
    try:
        call.sid = P.checked(p, lambda a: a.call(frm, dl.phone, P.hook(p, "dialer", call=call.pk), P.hook(p, "status", call=call.pk),
                                               timeout=c.ring_timeout, record=c.record, rec_url=P.hook(p, "recording", call=call.pk),
                                               amd=c.amd or bc, amd_mode=amd_mode))
        call.save(update_fields=["sid"])
    except P.ProviderError as e:
        return fail(call, str(e))
    return call


def fail(call, why):
    call.status, call.error, call.ended_at = "failed", why[:500], now()
    call.save(update_fields=["status", "error", "ended_at"])
    ended(call, "failed")
    return call


# ---------------- answered: who gets it ----------------
def answered(call, answered_by="", waited=0):
    """A dialer call was picked up. Returns what to do: connect / wait / abandon / voicemail / hangup."""
    c = call.campaign
    call.answered_by = answered_by or call.answered_by
    if not call.answered_at:
        call.answered_at = now()
    call.save(update_fields=["answered_by", "answered_at"])
    if c.mode == "broadcast":
        if answered_by and answered_by not in HUMAN:
            call.status = "machine"
            call.save(update_fields=["status"])
            return {"action": "voicemail" if (c.vm_drop_text or c.vm_drop_url) else "hangup"}
        call.status = "in-progress"
        call.save(update_fields=["status"])
        if call.dialer_lead_id:
            DialerLead.objects.filter(pk=call.dialer_lead_id).update(status="connected")
        return {"action": "bc_skip" if c.bc_voicemail_only else "broadcast"}
    if c.amd and answered_by and answered_by not in HUMAN:
        call.status = "machine"
        call.save(update_fields=["status"])
        if c.amd_action == "voicemail" and (c.vm_drop_text or c.vm_drop_url):
            if call.agent_id:
                release_reserved(call)
            return {"action": "voicemail"}
        if c.amd_action == "hangup":
            if call.agent_id:
                release_reserved(call)
            return {"action": "hangup"}
    if c.mode == "ai":  # the AI agent takes the call (a machine too, when the campaign says connect anyway)
        call.status = "in-progress"
        call.save(update_fields=["status"])
        if call.dialer_lead_id:
            DialerLead.objects.filter(pk=call.dialer_lead_id).update(status="connected")
        return {"action": "ai"}
    with transaction.atomic():
        if call.agent_id:  # power / preview: this agent is waiting for this call
            s = AgentSession.objects.select_for_update().filter(pk=call.agent_id).first()
            if s and s.state in ("reserved", "ready"):
                connect(call, s)
                return {"action": "connect", "session": s}
        else:
            s = (AgentSession.objects.select_for_update(skip_locked=True)
                 .filter(campaign=c, state="ready").order_by("idle_since", "since").first())
            if s:
                connect(call, s)
                return {"action": "connect", "session": s}
    if waited < (c.abandon_wait_secs or 0):
        return {"action": "wait"}
    call.status = "abandoned"
    call.save(update_fields=["status"])
    return {"action": "abandon"}


def broadcast_key(call, digit):
    """Someone pressed a key during a voice broadcast. 1: an agent (if one is free). 9: stop calling me."""
    c = call.campaign
    meta = dict(call.meta or {})
    if digit == "9":
        S.add_dnc(call.to_number, f"Pressed 9 on broadcast {c.name}"[:120], source="broadcast")
        meta["bc"] = "Opted out (pressed 9)"
        Call.objects.filter(pk=call.pk).update(meta=meta)
        if call.dialer_lead_id:
            DialerLead.objects.filter(pk=call.dialer_lead_id).update(status="dnc", last_result="Pressed 9 (Do Not Call)")
            S.log_activity(call.lead_id, "call", f"Pressed 9 on voice broadcast \"{c.name}\": added {S.pretty(call.to_number)} to Do Not Call", "Do Not Call",
                           extra={"callId": call.pk})
        return {"action": "optout"}
    if digit == "1" and c.bc_press1:
        with transaction.atomic():
            s = (AgentSession.objects.select_for_update(skip_locked=True)
                 .filter(campaign=c, state="ready").order_by("idle_since", "since").first())
            if s:
                meta["bc"] = "Pressed 1, talked to an agent"
                Call.objects.filter(pk=call.pk).update(meta=meta)
                call.meta = meta
                connect(call, s)
                return {"action": "connect", "session": s}
        meta["bc"] = "Pressed 1, no agent free: callback task made"
        Call.objects.filter(pk=call.pk).update(meta=meta)
        dl = call.dialer_lead
        if dl:
            owner = c.owner or User.objects.filter(is_active=True, role=User.Role.OWNER).first()
            if owner:
                _task(dl, owner, now())
        return {"action": "no_agent"}
    return {"action": "hangup"}


def connect(call, s):
    s.state, s.current_call, s.current_lead, s.since = "on_call", call, call.dialer_lead, now()
    s.calls += 1
    s.save(update_fields=["state", "current_call", "current_lead", "since", "calls"])
    call.agent, call.user, call.status = s, s.user, "in-progress"
    call.save(update_fields=["agent", "user", "status"])
    if call.dialer_lead_id:
        DialerLead.objects.filter(pk=call.dialer_lead_id).update(status="connected")


def release_reserved(call):
    AgentSession.objects.filter(pk=call.agent_id, state="reserved").update(state="ready", current_call=None, current_lead=None, since=now(), idle_since=now())


# ---------------- call finished ----------------
def ended(call, status, duration=None):
    """The call is over. Update the call, the queue entry and the agent."""
    call.refresh_from_db()
    final = call.status if call.status in ("abandoned", "machine", "failed") else status
    if final == "completed" and not call.answered_at:
        final = "no-answer"
    call.status = final
    call.ended_at = call.ended_at or now()
    if duration is not None:
        call.duration = int(duration)
    elif call.answered_at:
        call.duration = int((call.ended_at - call.answered_at).total_seconds())
    call.save(update_fields=["status", "ended_at", "duration"])
    if (call.meta or {}).get("room"):
        return  # transferred: the agent was already let go (handed_on) and the lead is theirs to disposition
    s = AgentSession.objects.filter(pk=call.agent_id).first() if call.agent_id else None
    talked = s and s.current_call_id == call.pk and s.state == "on_call"
    if s and s.current_call_id == call.pk:
        if talked:
            c = call.campaign
            s.state, s.since = "wrap", now()
            s.talk_secs += call.duration
            s.wrap_until = now() + datetime.timedelta(seconds=c.wrap_secs) if c and c.wrap_secs else None
            s.save(update_fields=["state", "since", "talk_secs", "wrap_until"])
        elif s.state == "reserved":
            s.state, s.current_call, s.current_lead, s.since, s.idle_since = "ready", None, None, now(), now()
            s.save(update_fields=["state", "current_call", "current_lead", "since", "idle_since"])
    dl = call.dialer_lead
    if dl and not talked and call.campaign and call.campaign.mode == "broadcast" and final == "completed" and call.answered_at:
        dl.refresh_from_db()
        if dl.status in ("dialing", "connected"):
            what = (call.meta or {}).get("bc") or ("Answered (voicemail-only campaign)" if call.campaign.bc_voicemail_only else "Heard the message")
            dl.status, dl.last_result, dl.held_by = "done", what[:100], None
            dl.save(update_fields=["status", "last_result", "held_by"])
            S.log_activity(dl.lead_id, "call", f"Voice broadcast \"{call.campaign.name}\" to {S.pretty(dl.phone)}: {what}", what[:60], extra={"callId": call.pk})
        return
    if dl and not talked and call.campaign and call.campaign.mode == "ai" and final == "completed" and call.answered_at:
        # The AI talked to someone. Its disposition (if it picked one) arrives from the voiceai service.
        dl.refresh_from_db()
        if dl.status in ("dialing", "connected"):
            dl.status, dl.last_result, dl.held_by = "done", "AI call", None
            dl.save(update_fields=["status", "last_result", "held_by"])
        return
    if dl and not talked:
        dl.refresh_from_db()
        if dl.status in ("dialing", "connected", "preview"):
            result = {"no-answer": "no-answer", "busy": "busy", "failed": "failed", "canceled": "failed",
                      "abandoned": "abandoned", "machine": "machine"}.get(final, final)
            dl.last_result = result
            if final == "machine" and (call.campaign.amd_action == "voicemail" or call.campaign.mode == "broadcast") and \
                    (call.campaign.vm_drop_text or call.campaign.vm_drop_url):
                S.log_activity(dl.lead_id, "call", f"Dialer left a voicemail ({S.pretty(dl.phone)})", "Voicemail left", extra={"callId": call.pk})
            retry(dl, result)
    if not talked and call.lead_id and final in ("abandoned",):
        S.log_activity(call.lead_id, "call", f"Dialer call to {S.pretty(call.to_number)} was answered but no agent was free (abandoned).",
                       "Abandoned", extra={"callId": call.pk}, touch=False)


def handed_on(call):
    """A dialer call was transferred to someone else: the agent moves to wrap-up as if it had ended for them."""
    s = AgentSession.objects.filter(pk=call.agent_id).first() if call.agent_id else None
    if s and s.current_call_id == call.pk and s.state == "on_call":
        c = call.campaign
        s.state, s.since = "wrap", now()
        if call.answered_at:
            s.talk_secs += int((now() - call.answered_at).total_seconds())
        s.wrap_until = now() + datetime.timedelta(seconds=c.wrap_secs) if c and c.wrap_secs else None
        s.save(update_fields=["state", "since", "talk_secs", "wrap_until"])


def retry(dl, result):
    c = dl.campaign
    retry_on = c.retry_on if c.retry_on else ["no-answer", "busy", "machine", "failed", "abandoned"]
    dl.held_by = None
    if result in retry_on and dl.attempts < c.max_attempts:
        dl.status = "pending"
        dl.next_at = now() + datetime.timedelta(minutes=c.retry_minutes if result != "abandoned" else min(c.retry_minutes, 30))
    elif advance_phone(dl, save=False):
        dl.status, dl.next_at = "pending", now()
    elif result in retry_on:
        dl.status = "failed"
    else:
        dl.status = "done"
    dl.save()


# ---------------- agent actions ----------------
def dispose(s, key, notes="", callback_at=None, pause_after=False, user=None):
    call = s.current_call
    c = s.campaign
    d = next((x for x in dispositions(c) if x.get("k") == key), None) or {"k": key, "n": "Skipped" if key == "skipped" else key or "No disposition", "done": True}
    dl = s.current_lead or (call.dialer_lead if call else None)
    if call:
        call.disposition, call.notes = d["n"], notes or call.notes
        call.save(update_fields=["disposition", "notes"])
        if call.lead_id and not call.logged:
            mins = f"{call.duration // 60}:{call.duration % 60:02d}"
            text = f"Dialer call with {call.contact_name or S.pretty(call.to_number)} ({mins})" + (f"\n{notes}" if notes else "")
            S.log_activity(call.lead_id, "call", text, d["n"], user=user or s.user,
                           extra={"callId": call.pk, **({"recording": True} if call.recording_url else {})})
            Call.objects.filter(pk=call.pk).update(logged=True)
        if d.get("stage") and call.lead_id:
            S.set_stage(call.lead_id, d["stage"], user or s.user)
    if dl:
        dl.refresh_from_db()
        dl.last_disposition, dl.held_by = d["n"], None
        _apply_to_lead(dl, d, user or s.user, callback_at, callback_user=s.user)
    ready = not (pause_after or s.pause_after)
    s.state = "ready" if ready else "paused"
    s.pause_reason = "" if ready else (s.pause_reason or "Break")
    s.current_call = s.current_lead = None
    s.pause_after = False
    s.since = s.idle_since = now()
    s.wrap_until = None
    s.save()
    return d


def _apply_to_lead(dl, d, user, callback_at, callback_user=None):
    """What a disposition does to the queue entry: Do Not Call, call back, next number, retry, or done."""
    if d.get("dnc"):
        S.add_dnc(dl.phone, f"Dialer: {d['n']}", "disposition", user)
        dl.status = "dnc"
        dl.save()
    elif d.get("callback"):
        dl.status = "callback"
        dl.next_at = callback_at or (now() + datetime.timedelta(hours=1))
        dl.callback_user = callback_user
        dl.save()
        if dl.campaign.mode == "ai" and not callback_user:
            _ai_task(dl, dl.next_at)  # the AI calls back itself
        else:
            owner = callback_user or dl.campaign.owner
            if owner:
                _task(dl, owner, dl.next_at)
    elif d.get("next_number"):
        if advance_phone(dl, save=False):
            dl.status, dl.next_at = "pending", now()
        else:
            dl.status = "failed"
        dl.save()
    elif d.get("retry"):
        retry(dl, "disposition")
    else:
        dl.status = "done"
        dl.save()


def ai_dispose(call, key, notes="", callback_at=None):
    """The AI agent picked a disposition at the end of its call. Same effects as an agent picking it."""
    c = call.campaign
    d = next((x for x in dispositions(c) if x.get("k") == key), None) or {"k": key, "n": key or "AI call", "done": True}
    call.disposition, call.notes = d["n"], notes or call.notes
    call.save(update_fields=["disposition", "notes"])
    if d.get("stage") and call.lead_id:
        S.set_stage(call.lead_id, d["stage"], None)
    dl = call.dialer_lead
    if dl:
        close_ai_tasks(dl, f"AI called back: {d['n']}")
        dl.refresh_from_db()
        dl.last_disposition, dl.held_by = d["n"], None
        _apply_to_lead(dl, d, None, callback_at)
    return d


def _task(dl, user, at):
    import uuid
    local = timezone.localtime(at)
    Record.objects.create(collection="tasks", rid=uuid.uuid4().hex, lead_id=dl.lead_id, created_by=user,
                          data={"leadId": dl.lead_id, "text": f"Call back {dl.contact_name or dl.lead_name} ({S.pretty(dl.phone)}) at {local:%-I:%M %p}",
                                "due": local.strftime("%Y-%m-%d"), "owner": str(user.pk), "done": False, "createdAt": int(time.time() * 1000)})


def _ai_task(dl, at):
    """A call-back the AI agent owns. It shows on the lead and in Tasks as "AI agent"; the dialer makes the call when it's due."""
    import uuid
    close_ai_tasks(dl, "Rescheduled")
    local = timezone.localtime(at)
    c = dl.campaign
    rid = uuid.uuid4().hex
    Record.objects.create(collection="tasks", rid=rid, lead_id=dl.lead_id, created_by=c.owner,
                          data={"leadId": dl.lead_id, "text": f"AI agent calls back {dl.contact_name or dl.lead_name} ({S.pretty(dl.phone)}) at {local:%-I:%M %p}"
                                + (" (within calling hours)" if c.calling_hours else ""),
                                "due": local.strftime("%Y-%m-%d"), "dueAt": int(at.timestamp() * 1000), "owner": "ai", "done": False,
                                "ai": True, "dialerLead": dl.pk, "campaign": c.pk, "campaignName": c.name, "createdAt": int(time.time() * 1000)})
    try:
        from cal.booking import callback_on_calendar
        callback_on_calendar(dl, at, rid)
    except Exception:
        log.exception("Couldn't put the AI callback for dialer lead %s on the calendar", dl.pk)


def close_ai_tasks(dl, note=""):
    closed = []
    for r in Record.objects.filter(collection="tasks", lead_id=dl.lead_id, data__dialerLead=dl.pk, data__done=False):
        r.data = {**r.data, "done": True, "doneAt": int(time.time() * 1000), **({"result": note} if note else {})}
        r.save(update_fields=["data", "updated_at"])
        closed.append(r.rid)
    if closed:
        from cal.booking import close_callbacks
        close_callbacks(closed, "cancelled" if note == "Rescheduled" else "done")


def preview_next(s):
    """Give the agent the next lead to look at (preview mode)."""
    if s.current_lead_id:
        return s.current_lead
    leads = due_leads(s.campaign, 1, session=s)
    if not leads:
        return None
    dl = leads[0]
    dl.status, dl.held_by = "preview", s
    dl.save(update_fields=["status", "held_by"])
    s.current_lead = dl
    s.save(update_fields=["current_lead"])
    return dl


def leave(s):
    """Agent signs out of the campaign."""
    if s.current_lead_id and s.state in ("ready", "reserved", "paused"):
        dl = s.current_lead
        if dl and dl.status == "preview":
            dl.status, dl.held_by = "pending", None
            dl.save(update_fields=["status", "held_by"])
    if s.agent_call_sid and s.campaign.provider:
        try:
            P.get(s.campaign.provider).hangup(s.agent_call_sid)
        except Exception:
            pass
    s.state, s.ended_at = "offline", now()
    s.save(update_fields=["state", "ended_at"])
    c = s.campaign
    if c.quick and c.status == "running" and not c.sessions.exclude(state="offline").exists():
        c.status = "done"  # a Start-calling list ends when its caller signs out
        c.save(update_fields=["status"])


def skip(s, user=None):
    """The agent skips the lead in front of them: stop a call that's ringing or live, note it as Skipped, move on."""
    from . import providers as P
    call = s.current_call
    dl = s.current_lead or (call.dialer_lead if call else None)
    if s.state in ("reserved", "on_call") and call:
        if call.provider and call.sid:
            try:
                P.get(call.provider).hangup(call.sid)
            except Exception:
                log.warning("hanging up call %s to skip it failed", call.pk)
        ended(call, "canceled" if s.state == "reserved" else "completed")
        s.refresh_from_db()
    if s.state == "wrap":
        dispose(s, "skipped", user=user)
        s.refresh_from_db()
    elif s.current_lead_id and s.state == "ready":  # preview: the lead is on screen, not dialed
        s.current_lead = None
        s.save(update_fields=["current_lead"])
    if dl:
        dl.refresh_from_db()
        if dl.status not in ("dnc", "done"):
            dl.status, dl.held_by, dl.last_result = "skipped", None, "Skipped by agent"
            dl.save(update_fields=["status", "held_by", "last_result"])
        elif dl.status == "done" and dl.last_disposition == "Skipped":
            dl.status = "skipped"
            dl.save(update_fields=["status"])
    if s.campaign.mode == "preview" and s.state == "ready" and not s.current_lead_id:
        preview_next(s)
    return s


# ---------------- the worker's job every second ----------------
_last_dial = {}


def tick():
    housekeeping()
    for c in DialerCampaign.objects.filter(status="running").select_related("provider"):
        try:
            run_campaign(c)
        except Exception:
            log.exception("dialer campaign %s failed", c.pk)
    practice_tick()


def housekeeping():
    cut = now() - datetime.timedelta(seconds=STALE_AGENT_SECS)
    for s in AgentSession.objects.exclude(state="offline").filter(Q(last_seen__lt=cut) | Q(last_seen__isnull=True, since__lt=cut)):
        if s.state == "on_call":
            continue  # keep them while they talk; the browser will check in again
        leave(s)
    for s in AgentSession.objects.filter(state="wrap", wrap_until__lte=now()):
        dispose(s, "", "", pause_after=s.pause_after)
    # calls that never got a final status (lost webhook): give up after ring time + 2 minutes
    for call in Call.objects.filter(kind="dialer", status__in=LIVE, started_at__lt=now() - datetime.timedelta(minutes=3)).exclude(provider__kind="practice"):
        ended(call, "failed")


def run_ai_campaign(c, p):
    """AI mode: no agents needed. Keep up to ai_concurrent calls going (ringing or talking)."""
    live = Call.objects.filter(campaign=c, kind="dialer", ended_at__isnull=True).exclude(status__in=["completed", "failed", "canceled"]).count()
    want = max(0, (c.ai_concurrent or 1) - live)
    if want <= 0:
        return
    per_tick = max(1, int(p.cps or 1))
    if p.cps < 1 and time.time() - _last_dial.get(p.pk, 0) < 1 / max(p.cps, 0.05):
        return
    leads = due_leads(c, min(want, per_tick))
    if not leads and not DialerLead.objects.filter(campaign=c, status__in=["pending", "callback", "dialing", "connected"]).exists():
        c.status = "done"
        c.save(update_fields=["status"])
        return
    for dl in leads:
        place(c, dl)
        _last_dial[p.pk] = time.time()


def run_campaign(c):
    p = c.provider
    if not p or not p.enabled or not P.get(p).dialer:
        return
    if c.mode in ("ai", "broadcast"):
        return run_ai_campaign(c, p)  # paced by lines at once, not by ready agents
    ready = list(AgentSession.objects.filter(campaign=c, state="ready").order_by("idle_since"))
    if c.mode == "preview" or not ready:
        if c.cur_ratio:
            DialerCampaign.objects.filter(pk=c.pk).update(cur_ratio=0)
        return
    want, ratio = lines_wanted(c, len(ready))
    if abs((c.cur_ratio or 0) - ratio) > 0.01:
        DialerCampaign.objects.filter(pk=c.pk).update(cur_ratio=ratio)
    if want <= 0:
        return
    # calls per second (per provider)
    per_tick = max(1, int(p.cps or 1))
    last = _last_dial.get(p.pk, 0)
    if p.cps < 1 and time.time() - last < 1 / max(p.cps, 0.05):
        return
    want = min(want, per_tick)
    leads = due_leads(c, want)
    if not leads and not DialerLead.objects.filter(campaign=c, status__in=["pending", "callback", "dialing", "connected", "preview"]).exists():
        c.status = "done"
        c.save(update_fields=["status"])
        return
    for i, dl in enumerate(leads):
        place(c, dl, session=ready[i] if c.mode == "power" and i < len(ready) else None)
        _last_dial[p.pk] = time.time()


# ---------------- practice mode ----------------
def simulate_plan(c):
    r = random.random()
    outcome = "human" if r < 0.35 else "machine" if r < 0.55 else "no-answer" if r < 0.9 else "busy"
    return {"ring": round(random.uniform(2, 7), 1), "outcome": outcome, "talk": random.randint(20, 90), "t0": time.time()}


def practice_tick():
    for call in Call.objects.filter(provider__kind="practice", status__in=["queued", "ringing", "in-progress", "abandoned", "machine"], ended_at__isnull=True):
        sim = (call.meta or {}).get("sim")
        if not sim:
            continue
        t = time.time() - sim["t0"]
        if call.status == "queued" and t > 0.5:
            Call.objects.filter(pk=call.pk).update(status="ringing")
            call.status = "ringing"
        if call.status == "ringing" and t >= sim["ring"]:
            if call.kind == "manual":
                Call.objects.filter(pk=call.pk).update(status="in-progress", answered_at=now(), answered_by="human")
                continue
            o = sim["outcome"]
            if o in ("no-answer", "busy"):
                ended(call, o)
                continue
            act = answered(call, "machine_end_beep" if o == "machine" else "human", 0)
            sim["act"], sim["t_ans"] = act["action"], time.time()
            Call.objects.filter(pk=call.pk).update(meta={**call.meta, "sim": sim})
            if act["action"] in ("hangup", "abandon", "bc_skip"):
                ended(call, "completed")
            continue
        act = sim.get("act")
        if act == "wait" and time.time() - sim.get("t_ans", 0) >= 1:
            call.refresh_from_db()
            waited = int(time.time() - sim["t_ans"])
            a2 = answered(call, call.answered_by, waited)
            sim["act"] = a2["action"]
            Call.objects.filter(pk=call.pk).update(meta={**call.meta, "sim": sim})
            if a2["action"] == "abandon":
                ended(call, "completed")
        elif act == "voicemail" and time.time() - sim.get("t_ans", 0) >= 8:
            ended(call, "completed", 8)
        elif act == "connect" and time.time() - sim.get("t_ans", 0) >= sim["talk"]:
            ended(call, "completed")
        elif act == "broadcast" and time.time() - sim.get("t_ans", 0) >= 12:
            # practice: about one in four presses 1
            if call.campaign.bc_press1 and random.random() < 0.25:
                a2 = broadcast_key(call, "1")
                sim["act"], sim["t_ans"] = a2["action"], time.time()
                Call.objects.filter(pk=call.pk).update(meta={**(Call.objects.get(pk=call.pk).meta or {}), "sim": sim})
                if a2["action"] != "connect":
                    ended(call, "completed")
            else:
                ended(call, "completed")
        elif act == "ai" and time.time() - sim.get("t_ans", 0) >= min(sim["talk"], 20):
            practice_ai_call(call, int(time.time() - sim["t_ans"]))
            ended(call, "completed")


def practice_ai_call(call, secs):
    """Practice provider in AI mode: pretend the AI talked, so the queue, results and timeline behave like real AI calls."""
    from aicalls.models import AICall
    c = call.campaign
    keys = [d for d in dispositions(c) if d.get("k")]
    d = random.choice(keys) if keys else {"k": "done", "n": "Done"}
    name = call.contact_name.split()[0] if call.contact_name else "there"
    from aicalls.models import AISettings
    hi = f"Hi {name}, this is an AI assistant calling." if AISettings.load().disclosure_on else f"Hi {name}, do you have a minute?"
    lines = [{"who": "ai", "text": hi + " (Practice call: nobody was really called.)", "t": 0.5},
             {"who": "caller", "text": "Okay, go ahead.", "t": 4.0},
             {"who": "ai", "text": "Thanks! That's all for this practice call. Goodbye.", "t": 6.0}]
    a = AICall.objects.create(kind="dialer", call=call, campaign=c, lead_id=call.lead_id, lead_name=call.lead_name, contact_name=call.contact_name,
                              phone=call.to_number, status="ended", transcript=lines, answered_at=now() - datetime.timedelta(seconds=secs),
                              ended_at=now(), outcome=d["k"], outcome_name=d["n"], summary=f"Practice AI call. Outcome picked at random: {d['n']}.")
    ai_dispose(call, d["k"], a.summary)
    if call.lead_id:
        S.log_activity(call.lead_id, "call", f"AI call (practice) with {call.contact_name or S.pretty(call.to_number)}\n{a.summary}", d["n"],
                       extra={"callId": call.pk, "aiCallId": a.pk})
        Call.objects.filter(pk=call.pk).update(logged=True)
