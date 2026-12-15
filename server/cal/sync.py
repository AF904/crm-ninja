"""Two-way calendar sync, appointment tasks and reminders. Run from the mail worker's loop (cal.sync.tick).

- Appointments made or changed in the CRM are written to every calendar their owner connected with "push" on.
- Events from connected calendars ("pull" on) come in as appointments. They are not copied on to the person's
  other calendars (that would duplicate their own calendars into each other).
- Appointments on a lead get a task for the owner, kept in step with the appointment.
- Reminders go to the contact by email and/or text before the appointment."""
import datetime
import logging
import time
import uuid
import zoneinfo

from django.db.models import Q
from django.utils import timezone

from core.models import Record
from . import providers as CP
from .models import Appointment, CalendarAccount, CalSettings

log = logging.getLogger("cal")
SYNC_EVERY = 120


def key(acct):
    return f"a{acct.pk}"


# ---------------------------------------------------------------- tasks and timeline
def local_when(ap, phone=""):
    z = ""
    if phone:
        from phone.services import tz_of
        z = tz_of(phone)
    try:
        t = ap.start.astimezone(zoneinfo.ZoneInfo(z)) if z else timezone.localtime(ap.start)
    except Exception:
        t = timezone.localtime(ap.start)
    if ap.all_day:
        return f"on {t:%A, %B} {t.day}"
    return f"on {t:%A, %B} {t.day} at {t:%I:%M %p}".replace("at 0", "at ")


def sync_task(ap):
    """Appointments on a lead (or made in the CRM / Calendly) show as a task for the owner."""
    if not (ap.lead_id or ap.source in ("crm", "calendly", "ai")):
        return
    rec = Record.objects.filter(collection="tasks", rid=ap.task_rid).first() if ap.task_rid else None
    if rec and (rec.data or {}).get("ai"):
        return  # an AI agent's callback on the calendar: the dialer owns that task
    local = timezone.localtime(ap.start)
    data = {"leadId": ap.lead_id, "text": f"📅 {ap.title}" + ("" if ap.all_day else f" at {local:%I:%M %p}".replace(" 0", " ")),
            "due": local.strftime("%Y-%m-%d"), "dueAt": int(ap.start.timestamp() * 1000), "owner": str(ap.owner_id or ""),
            "done": ap.status in ("done", "cancelled", "no_show"), "appointment": ap.pk}
    if rec:
        rec.data = {**(rec.data or {}), **data}
        rec.lead_id = ap.lead_id
        rec.save(update_fields=["data", "lead_id", "updated_at"])
        return
    rid = uuid.uuid4().hex
    Record.objects.create(collection="tasks", rid=rid, lead_id=ap.lead_id, created_by=ap.created_by or ap.owner,
                          data={**data, "createdAt": int(time.time() * 1000)})
    Appointment.objects.filter(pk=ap.pk).update(task_rid=rid)
    ap.task_rid = rid


def log_booked(ap, verb="Meeting booked"):
    if ap.lead_id:
        from phone.services import log_activity
        log_activity(ap.lead_id, "meeting", f"{verb}: {ap.title} {local_when(ap)}", verb, user=ap.created_by,
                     extra={"appointment": ap.pk})


def changed(ap, created=False, verb=""):
    """Call after an appointment is saved in the CRM."""
    if ap.source != "calendly":  # Calendly writes to the host's own calendar itself
        Appointment.objects.filter(pk=ap.pk).update(needs_push=True)
    sync_task(ap)
    if created:
        log_booked(ap)
    elif verb:
        log_booked(ap, verb)


# ---------------------------------------------------------------- push / pull
def push(ap):
    meet = ""
    accts = list(CalendarAccount.objects.filter(user_id=ap.owner_id, enabled=True, push=True)) if ap.owner_id else []
    ext = dict(ap.ext or {})
    if ap.source in ("google", "microsoft"):  # came from one calendar: changes go back there only
        accts = [a for a in accts if key(a) in ext]
    for a in accts:
        k = key(a)
        try:
            p = CP.get(a)
            if ap.status == "cancelled":
                p.delete(ext.get(k) or {})
                ext.pop(k, None)
            else:
                got = p.push(ap, ext.get(k) or {})
                if got.get("meet_url") and not (meet or ap.meet_url):
                    meet = got["meet_url"]  # one link: the next calendar gets this one instead of making its own
                got.pop("meet_url", None)
                ext[k] = got
                if meet and not ap.meet_url:
                    ap.meet_url = meet
                    Appointment.objects.filter(pk=ap.pk).update(meet_url=meet[:500])
        except CP.CalError as e:
            CalendarAccount.objects.filter(pk=a.pk).update(last_error=str(e)[:500])
            log.warning("push %s to %s failed: %s", ap.pk, a, e)
    Appointment.objects.filter(pk=ap.pk).update(ext=ext, needs_push=False)


def remove_everywhere(ap):
    for a in CalendarAccount.objects.filter(user_id=ap.owner_id, enabled=True):
        e = (ap.ext or {}).get(key(a))
        if e:
            try:
                CP.get(a).delete(e)
            except CP.CalError as err:
                log.warning("delete %s from %s failed: %s", ap.pk, a, err)


def lead_for_emails(emails):
    from mail.engine import email_index
    idx = email_index()
    return next((idx[e.lower()] for e in emails if e and e.lower() in idx), "")


def apply_event(acct, e):
    """One event from a connected calendar -> an Appointment."""
    k = key(acct)
    ap = Appointment.objects.filter(**{f"ext__{k}__id": e["id"]}).first()
    if not ap and e.get("crm_id", "").isdigit():
        ap = Appointment.objects.filter(pk=int(e["crm_id"]), owner=acct.user).first()
    if e.get("cancelled"):
        if ap and ap.status == "scheduled":
            ap.status = "cancelled"
            ap.ext = {x: v for x, v in (ap.ext or {}).items() if x != k}
            ap.save(update_fields=["status", "ext", "updated_at"])
            sync_task(ap)
            log_booked(ap, "Meeting cancelled")
        return
    if not e.get("start"):
        return
    if not ap:  # Calendly also writes to the host's calendar: link, don't duplicate
        ap = Appointment.objects.filter(owner=acct.user, source="calendly", start=e["start"]).exclude(status="cancelled").first()
    if ap and ((ap.ext or {}).get(k) or {}).get("etag") == e.get("etag") and e.get("etag"):
        return
    new = ap is None
    if new:
        ap = Appointment(owner=acct.user, source=acct.provider, created_by=acct.user)
        ap.lead_id = lead_for_emails(e.get("attendees") or [])
        if ap.lead_id:
            ap.contact_email = next((x for x in e["attendees"] if x), "")
    moved = not new and (ap.start != e["start"])
    for f in ("title", "start", "end", "all_day", "location", "description", "meet_url"):
        if f in e and (f != "description" or new or ap.source != "crm"):
            setattr(ap, f, e[f] if e[f] is not None else getattr(ap, f))
    if not new and ap.source != "calendly" and ap.status == "cancelled":
        ap.status = "scheduled"
    ap.ext = {**(ap.ext or {}), k: {"id": e["id"], "etag": e.get("etag", "")}}
    if moved:
        ap.reminders_sent = []
    ap.save()
    sync_task(ap)
    if new and ap.lead_id:
        log_booked(ap)


def sync_account(acct):
    p = CP.get(acct)
    try:
        events, token = p.pull()
    except CP.CalError as e:
        CalendarAccount.objects.filter(pk=acct.pk).update(last_error=str(e)[:500], last_sync=timezone.now())
        return 0
    for e in events:
        try:
            apply_event(acct, e)
        except Exception:
            log.exception("calendar event %s from %s", e.get("id"), acct)
    CalendarAccount.objects.filter(pk=acct.pk).update(sync_token=token or acct.sync_token, last_sync=timezone.now(), last_error="")
    return len(events)


# ---------------------------------------------------------------- reminders
def fill(text, ap, owner_name):
    first = (ap.contact_name or "").split(" ")[0] or "there"
    vals = {"first_name": first, "name": ap.contact_name or "", "title": ap.title, "when": local_when(ap, ap.contact_phone),
            "where": (f" Location: {ap.location}." if ap.location else "") + (f" Join: {ap.meet_url}" if ap.meet_url else ""),
            "owner": owner_name}
    for k, v in vals.items():
        text = text.replace("{{" + k + "}}", v)
    return text


def send_reminder(ap, kind, s):
    from mail.models import MailAccount, Message
    owner = ap.owner
    owner_name = (owner.display_name if owner else "") or "our team"
    if kind == "email":
        if not ap.contact_email:
            return "no email"
        acct = MailAccount.objects.filter(user=owner).order_by("id").first() if owner else None
        acct = acct or MailAccount.objects.filter(shared=True).order_by("id").first()
        if not acct:
            return "no mailbox"
        from mail import render
        html = fill(s.reminder_email, ap, owner_name)
        m = Message.objects.create(account=acct, user=owner, lead_id=ap.lead_id, direction="out", folder="outbox", scheduled_at=timezone.now(),
                                   from_addr=f"{acct.from_name} <{acct.email}>" if acct.from_name else acct.email, to=[ap.contact_email],
                                   subject=fill(s.reminder_subject, ap, owner_name)[:500], html=html, text=render.html_to_text(html), track=False)
        return f"queued {m.pk}"
    if kind == "sms":
        if not ap.contact_phone or not owner:
            return "no phone"
        from phone import services as S
        from phone.providers import ProviderError
        try:
            S.send_sms(owner, ap.contact_phone, fill(s.reminder_sms, ap, owner_name), lead_id=ap.lead_id)
        except ProviderError as e:
            return f"error {e}"
        return "sent"
    return "?"


def reminders(now=None):
    s = CalSettings.get()
    now = now or timezone.now()
    plan = [("email", int(m)) for m in s.email_reminders or []] + [("sms", int(m)) for m in s.sms_reminders or []]
    if not plan:
        return 0
    horizon = now + datetime.timedelta(minutes=max(m for _, m in plan) + 1)
    n = 0
    for ap in Appointment.objects.filter(status="scheduled", remind=True, start__gt=now, start__lte=horizon).select_related("owner"):
        sent = list(ap.reminders_sent or [])
        due = [(k, m) for k, m in plan if f"{k}:{m}" not in sent and now >= ap.start - datetime.timedelta(minutes=m)]
        # only the closest reminder of each kind (an appointment booked 30 minutes ahead doesn't get the 1-day one too)
        for kind in ("email", "sms"):
            mine = sorted([m for k, m in due if k == kind])
            if not mine:
                continue
            res = send_reminder(ap, kind, s)
            sent += [f"{kind}:{m}" for m in mine]
            log.info("reminder %s for appointment %s: %s", kind, ap.pk, res)
            n += 1
        if sent != list(ap.reminders_sent or []):
            Appointment.objects.filter(pk=ap.pk).update(reminders_sent=sent)
    return n


# ---------------------------------------------------------------- loop
_last = {}


def tick():
    CalSettings.objects.filter(key="main").update(worker_seen=timezone.now())
    for ap in Appointment.objects.filter(needs_push=True).order_by("updated_at")[:50]:
        try:
            push(ap)
        except Exception:
            log.exception("push appointment %s", ap.pk)
    now = time.time()
    for a in CalendarAccount.objects.filter(enabled=True, pull=True):
        if now - _last.get(a.pk, 0) >= SYNC_EVERY:
            _last[a.pk] = now
            try:
                sync_account(a)
            except Exception:
                log.exception("sync %s", a)
    reminders()


def visible(u):
    """Appointments this person may see: their own; managers and admins see everyone's."""
    if u.is_manager_role or u.is_admin_role:
        return Appointment.objects.all()
    from core.access import visible_lead_ids
    return Appointment.objects.filter(Q(owner=u) | Q(lead_id__in=visible_lead_ids(u), lead_id__gt=""))
