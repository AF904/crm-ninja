"""The AI agent books meetings on a calendar during a call, and puts its callbacks on the calendar.

Free times come from the host's appointments in the CRM. Their Google / Outlook events are already pulled in
(cal.sync, every two minutes), so checking is a quick database query while the caller waits. A booking is
re-checked with the host's row locked, so two AI calls at once can't take the same time.

The new appointment is made like any other (cal.sync.changed): it gets a task for the host and a line on the lead's
timeline, and the worker writes it to the host's calendar, which adds a Google Meet / Teams link and emails the
contact the invitation."""
import datetime
import re
import zoneinfo

from django.db import transaction
from django.utils import timezone

from core.models import Record, User
from .models import Appointment, CalendarAccount

STEP = datetime.timedelta(minutes=30)
LOOK_AHEAD_DAYS = 21
CALLER_HOURS = (8, 20)  # never offer a time before 8 am or after 8 pm where the caller is
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.I)


class BookingError(Exception):
    """Something to tell the AI (and so the caller)."""


def _zone(name):
    try:
        return zoneinfo.ZoneInfo(name) if name else None
    except Exception:
        return None


def caller_zone(phone):
    from phone.services import tz_of
    return _zone(tz_of(phone) if phone else "") or timezone.get_current_timezone()


def spoken(t, phone):
    """'Tuesday, December 16 at 10 AM' / '10:30 AM', in the caller's time."""
    lt = t.astimezone(caller_zone(phone))
    clock = lt.strftime("%I %p" if lt.minute == 0 else "%I:%M %p").lstrip("0")
    return f"{lt:%A, %B} {lt.day} at {clock}"


def host_for(c, lead_id):
    """Whose calendar: the campaign's pick, else the lead's owner, else the campaign owner."""
    if c.ai_book_user_id:
        u = User.objects.filter(pk=c.ai_book_user_id, is_active=True).first()
        if u:
            return u
    rec = Record.objects.filter(collection="leads", rid=lead_id).select_related("owner").first() if lead_id else None
    if rec and rec.owner and rec.owner.is_active:
        return rec.owner
    return c.owner


def _hm(s, default):
    try:
        h, m = (int(x) for x in (s or default).split(":"))
        return datetime.time(h, m)
    except (ValueError, TypeError):
        h, m = (int(x) for x in default.split(":"))
        return datetime.time(h, m)


def busy(host, start, end, skip=None):
    qs = Appointment.objects.filter(owner=host, status="scheduled", all_day=False, start__lt=end, end__gt=start)
    if skip:
        qs = qs.exclude(pk=skip)
    return qs.exists()


def fits(c, start, phone, now=None):
    """'' when start is a time the campaign allows, else why not (for the AI)."""
    now = now or timezone.now()
    tz = timezone.get_current_timezone()
    end = start + datetime.timedelta(minutes=c.ai_book_minutes or 30)
    ls, le = start.astimezone(tz), end.astimezone(tz)
    if start < now + datetime.timedelta(hours=c.ai_book_notice or 0):
        return "That's too soon."
    if start > now + datetime.timedelta(days=LOOK_AHEAD_DAYS + 1):
        return "That's too far ahead."
    if ls.weekday() not in (c.ai_book_days or [0, 1, 2, 3, 4]) or ls.date() != le.date():
        return "We don't have meetings that day."
    if ls.time() < _hm(c.ai_book_start, "09:00") or le.time() > _hm(c.ai_book_end, "17:00"):
        return "That's outside our meeting hours."
    cl = start.astimezone(caller_zone(phone))
    if not CALLER_HOURS[0] <= cl.hour < CALLER_HOURS[1]:
        return "That's very early or late for them."
    return ""


def open_times(c, host, phone, on_date=None, part="any", n=4, now=None):
    """Up to n free start times, earliest first, spread over days (a morning and an afternoon a day).
    on_date: the caller's local date to start from. part: morning / afternoon / any, in the caller's time."""
    now = now or timezone.now()
    tz, ctz = timezone.get_current_timezone(), caller_zone(phone)
    length = datetime.timedelta(minutes=c.ai_book_minutes or 30)
    day = max(now.astimezone(tz).date(), on_date or datetime.date.min)
    out = []
    taken = list(Appointment.objects.filter(owner=host, status="scheduled", all_day=False, end__gt=now,
                                            start__lt=now + datetime.timedelta(days=LOOK_AHEAD_DAYS + 2)).values_list("start", "end"))
    for _ in range(LOOK_AHEAD_DAYS):
        per_day = {}
        t = datetime.datetime.combine(day, _hm(c.ai_book_start, "09:00"), tzinfo=tz)
        last = datetime.datetime.combine(day, _hm(c.ai_book_end, "17:00"), tzinfo=tz) - length
        while t <= last:
            local = t.astimezone(ctz)
            p = "morning" if local.hour < 12 else "afternoon"
            if (part in ("any", p) and p not in per_day and not fits(c, t, phone, now)
                    and not any(s < t + length and e > t for s, e in taken)):
                per_day[p] = t
            t += STEP
        out += sorted(per_day.values())
        if len(out) >= n:
            break
        day += datetime.timedelta(days=1)
    return out[:n]


def parse_start(s):
    s = str(s or "").strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        t = datetime.datetime.fromisoformat(s)
    except ValueError:
        raise BookingError("That start time wasn't one from find_meeting_times. Look the times up again.")
    if t.tzinfo is None:
        raise BookingError("Use a start time exactly as find_meeting_times gave it.")
    return t.astimezone(datetime.timezone.utc)


def _lead_contact(lead_id, phone):
    """(lead data, the contact whose number we called or the first one)."""
    from phone import services as S
    rec = Record.objects.filter(collection="leads", rid=lead_id).first() if lead_id else None
    d = (rec.data or {}) if rec else {}
    cs = [x for x in d.get("contacts") or [] if isinstance(x, dict)]
    c = next((x for x in cs if phone and phone in [S.norm(p) for p in [x.get("phone")] + list(x.get("otherPhones") or []) if p]), None)
    return rec, d, c or (cs[0] if cs else {})


def title_for(c, lead_name):
    from voiceai.brain import fill, tidy
    t = tidy(fill(c.ai_book_title or "Intro call: {{lead.name}}", {"lead.name": lead_name or ""}))
    return (t.rstrip(":").strip() or "Intro call")[:300]


def book(a, start, email="", name="", notes=""):
    """Book a meeting for AI call a at start (UTC datetime). Returns the Appointment. Raises BookingError."""
    from mail.aifollow import put_email
    from . import sync
    c = a.campaign
    if not c or not c.ai_book:
        raise BookingError("Booking meetings isn't turned on for this campaign.")
    rec, d, contact = _lead_contact(a.lead_id, a.phone)
    email = (email or "").replace(" ", "").strip(".").lower() or (contact.get("email") or "").lower()
    if not EMAIL_RE.match(email or ""):
        raise BookingError("I need their email address for the invitation. Ask for it, read it back letter by letter, then book again with it.")
    host = host_for(c, a.lead_id)
    if not host:
        raise BookingError("There's nobody whose calendar this can go on. Offer to have someone email them to set a time.")
    why = fits(c, start, a.phone)
    end = start + datetime.timedelta(minutes=c.ai_book_minutes or 30)
    with transaction.atomic():
        User.objects.select_for_update().filter(pk=host.pk).first()  # one booking at a time per host
        if why or busy(host, start, end):
            others = open_times(c, host, a.phone, on_date=start.astimezone(caller_zone(a.phone)).date())
            alt = "; ".join(f"{spoken(t, a.phone)} (start: {t.isoformat()})" for t in others[:3])
            raise BookingError((why or "That time was just taken.") + (f" Open times near it: {alt}." if alt else " Offer to have someone email them."))
        video = CalendarAccount.objects.filter(user=host, enabled=True, push=True).exists()
        who = name or contact.get("name") or a.contact_name or ""
        test = a.kind == "test"
        ap = Appointment.objects.create(
            owner=host, title=("[Test] " if test else "") + title_for(c, d.get("name") or a.lead_name), start=start, end=end,
            lead_id=a.lead_id, contact_name=who[:200], contact_email=email[:200], contact_phone=a.phone or "",
            source="ai", video=video, invite=True, meet_url="" if video else (c.ai_book_link or ""),
            description=(f"Booked by the AI agent on a call with {who or 'the contact'}" + (f" ({d.get('name')})" if d.get("name") else "") + "."
                         + (f"\n\n{notes.strip()}" if (notes or "").strip() else ""))[:4000],
            created_by=c.owner)
    if rec and email:  # keep the address on the lead
        data = dict(rec.data or {})
        cs = [dict(x) for x in data.get("contacts") or [] if isinstance(x, dict)]
        data["contacts"] = put_email(cs, email, a.phone, who)
        rec.data = data
        rec.save(update_fields=["data", "updated_at"])
    sync.changed(ap, created=True)
    return ap


# ---------------------------------------------------------------- callbacks on the calendar
CALLBACK_MINUTES = 15


def callback_on_calendar(dl, at, task_rid):
    """The AI agreed to call back at `at`: put it on the calendar as well, linked to the AI's own callback task
    (the task stays the AI's; the dialer still makes the call)."""
    c = dl.campaign
    if not c.ai_callback_calendar:
        return None
    host = host_for(c, dl.lead_id)
    if not host:
        return None
    from phone import services as S
    ap = Appointment.objects.create(
        owner=host, title=f"AI agent calls back {dl.contact_name or dl.lead_name}"[:300], start=at,
        end=at + datetime.timedelta(minutes=CALLBACK_MINUTES), lead_id=dl.lead_id, contact_name=(dl.contact_name or "")[:200],
        contact_phone=dl.phone or "", source="ai", remind=False, task_rid=task_rid,
        description=f"The AI agent ({c.name}) calls {S.pretty(dl.phone)} back at this time. Moving this event doesn't move the call.",
        created_by=c.owner, needs_push=True)
    return ap


def close_callbacks(task_rids, how):
    """The AI's callback tasks were closed: mark their calendar entries done (called back) or cancelled (rescheduled)."""
    if not task_rids:
        return
    for ap in Appointment.objects.filter(task_rid__in=list(task_rids), source="ai", status="scheduled"):
        ap.status = how
        ap.needs_push = True
        ap.save(update_fields=["status", "needs_push", "updated_at"])
