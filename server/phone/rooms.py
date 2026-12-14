"""Conference calls: transfers, adding people to a call, hold.

A normal call is two legs joined by <Dial>. To add a third person we move both legs into a Twilio
conference room (named crm-<call id>) the first time someone is added:

  - phone calls from the browser: the customer is the child leg. We redirect it into the room; the
    browser's <Dial> then finishes and its action URL (dial-done) puts the rep in the room too.
  - incoming calls: the rep's browser is the child leg. We redirect it; the caller's <Dial> finishes
    and inbound-done puts the caller in the room.
  - dialer calls: the customer is already in the agent's own conference ("agent line"). A transfer
    moves the customer into a new room with the person they're transferred to; the agent is free.

The customer's leg ends the room when it hangs up; everyone else can come and go.
Who is in the room is kept in call.meta["parts"]."""
import logging
import secrets

from django.utils import timezone
from twilio.twiml.voice_response import Dial, VoiceResponse

from . import providers as P
from . import services as S
from .models import AgentSession, Call, PhoneSettings

log = logging.getLogger("phone")
RING_SECS = 25


class RoomError(Exception):
    pass


def room_name(call):
    return f"crm-{call.pk}"


def legs(call):
    """(customer leg sid, rep leg sid) for this call."""
    m = call.meta or {}
    if m.get("cust_sid"):
        return m["cust_sid"], m.get("agent_sid", "")
    if call.kind == "manual":
        return call.child_sid, call.sid
    if call.kind == "inbound":
        return call.sid, call.child_sid
    if call.kind == "dialer":
        return call.sid, (call.agent.agent_call_sid if call.agent_id and call.agent else "")
    return "", ""


def our_number(call):
    return call.to_number if call.direction == "in" else call.from_number


def join_twiml(call, role):
    """TwiML that puts a leg in the call's room. role: customer | agent."""
    st = PhoneSettings.load()
    r = VoiceResponse()
    kw = {"start_conference_on_enter": True, "end_conference_on_exit": role == "customer", "beep": False}
    if role != "customer":
        kw["wait_url"] = ""  # the customer hears Twilio's hold music while alone; reps hear nothing
    if role == "customer" and st.record_calls:
        kw.update(record="record-from-start", recording_status_callback=P.hook(call.provider, "recording", call=call.pk))
    dial = Dial()
    dial.conference((call.meta or {}).get("room") or room_name(call), **kw)
    r.append(dial)
    return r


def _save_meta(call, **kw):
    call.refresh_from_db(fields=["meta"])
    call.meta = {**(call.meta or {}), **kw}
    Call.objects.filter(pk=call.pk).update(meta=call.meta)


def can_control(user, call):
    if call.user_id == user.id or user.is_admin_role:
        return True
    return call.kind == "dialer" and call.agent_id and call.agent and call.agent.user_id == user.id


def open_room(call):
    """Move the call into its room (once). Returns the room name."""
    m = call.meta or {}
    if m.get("room"):
        return m["room"]
    if call.status != "in-progress" or call.ended_at:
        raise RoomError("The call isn't connected.")
    if not call.provider or call.provider.kind != "twilio":
        raise RoomError("Transfers and adding people need a Twilio number.")
    cust, agent = legs(call)
    pv = P.get(call.provider)
    name = room_name(call)
    if call.kind == "dialer":
        # the customer leaves the agent line for a new room; the agent stays in their line, free for the next call
        if not cust:
            raise RoomError("Can't find the customer's side of this call.")
        _save_meta(call, room=name, cust_sid=cust, agent_sid="", parts=[])
        pv.redirect(cust, P.hook(call.provider, "room", call=call.pk, role="customer"))
        return name
    child = call.child_sid
    if not child:
        raise RoomError("The call isn't fully connected yet. Try again in a moment.")
    _save_meta(call, room=name, cust_sid=cust, agent_sid=agent, parts=[])
    role = "customer" if call.kind == "manual" else "agent"
    pv.redirect(child, P.hook(call.provider, "room", call=call.pk, role=role))
    return name


def _target(user, to):
    """(twilio 'to', label, kind, user) for a number, user:<id> or team member list."""
    from core.models import User
    to = str(to or "").strip()
    if to.startswith("user:"):
        u = User.objects.filter(pk=int(to[5:] or 0) if to[5:].isdigit() else 0, is_active=True).first()
        if not u:
            raise RoomError("Pick a teammate.")
        return [(f"client:{S.user_identity(u)}", u.display_name or u.username, "user", u)]
    if to.startswith("team:"):
        from core.models import Team
        t = Team.objects.filter(pk=int(to[5:] or 0) if to[5:].isdigit() else 0).first()
        if not t:
            raise RoomError("Pick a team.")
        people = {x.pk: x for x in list(t.members.filter(is_active=True)) + list(t.managers.filter(is_active=True)) if x.pk != user.pk}
        if not people:
            raise RoomError(f"Nobody else is on {t.name}.")
        return [(f"client:{S.user_identity(u)}", u.display_name or u.username, "user", u) for u in people.values()][:10]
    n = S.norm(to)
    if not n:
        raise RoomError("That number doesn't look right.")
    if PhoneSettings.load().dnc_check and S.is_dnc(n):
        raise RoomError("That number is on the Do Not Call list.")
    return [(n, S.pretty(n), "number", None)]


def add(call, user, to, transfer=False):
    """Ring someone into the call. With transfer=True the rep drops off once they answer.
    to: a phone number, user:<id> (their browser phone) or team:<id> (everyone on the team rings; first to answer gets it)."""
    targets = _target(user, to)
    room = open_room(call)
    call.refresh_from_db()
    group = secrets.token_hex(4) if len(targets) > 1 else ""
    pv = P.get(call.provider)
    client = pv.client()
    parts = list((call.meta or {}).get("parts") or [])
    started = 0
    for dest, label, kind, u in targets:
        key = secrets.token_hex(4)
        cb = P.hook(call.provider, "room-part", call=call.pk, part=key)
        try:
            p = client.conferences(room).participants.create(
                from_=our_number(call), to=dest, label=key, early_media=True, beep="false", timeout=RING_SECS,
                end_conference_on_exit=False, status_callback=cb, status_callback_method="POST",
                status_callback_event=["ringing", "answered", "completed"])
        except Exception as e:
            log.warning("adding %s to %s failed: %s", dest, room, e)
            if len(targets) == 1:
                raise RoomError(str(pv._err(e)))
            continue
        parts.append({"key": key, "sid": p.call_sid, "to": dest, "label": label, "kind": kind, "user": u.pk if u else None,
                      "status": "ringing", "group": group, "transfer": bool(transfer), "by": user.pk, "at": timezone.now().isoformat()})
        started += 1
    if not started:
        raise RoomError("Couldn't ring anyone.")
    _save_meta(call, parts=parts)
    if call.lead_id:
        who = ", ".join(t[1] for t in targets)
        S.log_activity(call.lead_id, "call", f"Transferring the call to {who}" if transfer else f"Added {who} to the call", user=user, touch=False)
    return parts


def part_status(call, key, status, sid=""):
    """A participant's call changed state (webhook)."""
    call.refresh_from_db()
    m = call.meta or {}
    parts = list(m.get("parts") or [])
    me = next((p for p in parts if p["key"] == key), None)
    if not me:
        return
    if status in ("in-progress", "answered"):
        me["status"] = "in-call"
        if me.get("group"):  # first to answer: stop ringing the others
            for p in parts:
                if p["group"] == me["group"] and p["key"] != key and p["status"] == "ringing":
                    P.get(call.provider).hangup(p["sid"])
                    p["status"] = "cancelled"
        if me.get("transfer"):
            leave(call, keep_meta=True)
            if me.get("user"):
                Call.objects.filter(pk=call.pk).update(user_id=me["user"])
            if call.lead_id:
                S.log_activity(call.lead_id, "call", f"Call transferred to {me['label']}", touch=False)
    elif status in ("completed", "busy", "no-answer", "failed", "canceled"):
        if me["status"] == "ringing":
            me["status"] = "no-answer" if status != "completed" else "missed"
        elif me["status"] != "cancelled":
            me["status"] = "left"
    _save_meta(call, parts=parts)


def leave(call, keep_meta=False):
    """The rep drops off the call; the room carries on with everyone else."""
    m = call.meta or {}
    agent = m.get("agent_sid")
    if call.kind == "dialer":
        return  # the agent was never in the room
    if agent:
        P.get(call.provider).hangup(agent)
        _save_meta(call, agent_sid="", agent_left=timezone.now().isoformat())


def hold(call, on):
    """Put the customer on hold (they hear music) or take them off."""
    m = call.meta or {}
    if not m.get("room"):
        open_room(call)
        call.refresh_from_db()
        m = call.meta
    client = P.get(call.provider).client()
    confs = client.conferences.list(friendly_name=m["room"], status="in-progress", limit=1)
    if not confs:
        raise RoomError("The call is still moving to the conference. Try again in a moment.")
    try:
        client.conferences(confs[0].sid).participants(m["cust_sid"]).update(hold=bool(on))
    except Exception as e:
        raise RoomError(str(P.get(call.provider)._err(e)))
    _save_meta(call, held=bool(on))


def remove(call, key):
    m = call.meta or {}
    p = next((x for x in m.get("parts") or [] if x["key"] == key), None)
    if not p:
        raise RoomError("They're not on this call.")
    P.get(call.provider).hangup(p["sid"])


def room_json(call):
    m = call.meta or {}
    return {"room": bool(m.get("room")), "held": bool(m.get("held")), "agentLeft": bool(m.get("agent_left")),
            "parts": [{k: p.get(k) for k in ("key", "label", "kind", "status", "transfer")} for p in m.get("parts") or []
                      if p.get("status") not in ("cancelled",)]}


def active_call_for(user):
    """The live call this person is on (for the browser phone's Transfer button)."""
    q = Call.objects.filter(ended_at__isnull=True, status="in-progress").order_by("-pk")
    c = q.filter(user=user, kind__in=["manual", "inbound"]).first()
    if c:
        return c
    s = AgentSession.objects.filter(user=user).exclude(state="offline").first()
    return q.filter(kind="dialer", agent=s).first() if s else None
