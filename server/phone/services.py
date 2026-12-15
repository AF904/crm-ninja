"""Shared phone helpers: number formatting, matching numbers to leads, Do Not Call,
calling hours, writing calls and texts to the lead's timeline, and sending texts."""
import datetime
import logging
import time
import uuid
import zoneinfo

import phonenumbers
from phonenumbers import geocoder, timezone as pn_tz
from django.db.models import Q
from django.utils import timezone

from core.models import Record, User
from . import providers as P
from .models import DncEntry, PhoneNumber, PhoneProvider, PhoneSettings, Sms

log = logging.getLogger("phone")


def norm(n, country=None):
    """'(555) 123-4567' -> '+15551234567'. Returns '' if it isn't a phone number."""
    n = str(n or "").strip()
    if not n:
        return ""
    if n.startswith("client:"):
        return n
    try:
        p = phonenumbers.parse(n, country or PhoneSettings.load().default_country or "US")
    except phonenumbers.NumberParseException:
        return ""
    if not phonenumbers.is_possible_number(p):
        return ""
    return phonenumbers.format_number(p, phonenumbers.PhoneNumberFormat.E164)


def pretty(n):
    try:
        p = phonenumbers.parse(n, None)
        return phonenumbers.format_number(p, phonenumbers.PhoneNumberFormat.NATIONAL if p.country_code == 1 else phonenumbers.PhoneNumberFormat.INTERNATIONAL)
    except Exception:
        return n


def region_of(n):
    try:
        return geocoder.description_for_number(phonenumbers.parse(n, None), "en") or ""
    except Exception:
        return ""


def area_code(n):
    return n[2:5] if n.startswith("+1") and len(n) == 12 else ""


def tz_of(n):
    try:
        zs = [z for z in pn_tz.time_zones_for_number(phonenumbers.parse(n, None)) if z != "Etc/Unknown"]
        return zs[0] if zs else ""
    except Exception:
        return ""


def _hm(s, d):
    try:
        h, m = str(s or d).split(":")
        return int(h) * 60 + int(m)
    except ValueError:
        h, m = d.split(":")
        return int(h) * 60 + int(m)


def in_hours(n, start="08:00", end="21:00", days=None, now=None):
    """Is it inside calling hours where this number is? Unknown time zone: use ours."""
    now = now or timezone.now()
    z = tz_of(n)
    try:
        local = now.astimezone(zoneinfo.ZoneInfo(z)) if z else timezone.localtime(now)
    except Exception:
        local = timezone.localtime(now)
    if days and local.weekday() not in days:
        return False
    m = local.hour * 60 + local.minute
    return _hm(start, "08:00") <= m < _hm(end, "21:00")


def next_open(n, start="08:00", end="21:00", days=None):
    """When calling hours next open for this number (checks every 15 minutes, up to 8 days)."""
    t = timezone.now()
    for _ in range(8 * 96):
        t += datetime.timedelta(minutes=15)
        if in_hours(n, start, end, days, t):
            return t
    return timezone.now() + datetime.timedelta(days=1)


def is_dnc(n):
    return bool(n) and DncEntry.objects.filter(number=n).exists()


def add_dnc(n, reason="", source="manual", user=None):
    n = norm(n)
    if n:
        DncEntry.objects.get_or_create(number=n, defaults={"reason": reason[:120], "source": source, "added_by": user})
    return n


# ---------------- leads by phone number ----------------
_IDX = {"at": 0, "map": {}}


def lead_index(force=False):
    """{'+15551234567': (lead_id, lead_name, contact_name)} for every contact number, refreshed every 30 seconds."""
    if not force and time.time() - _IDX["at"] < 30:
        return _IDX["map"]
    m = {}
    country = PhoneSettings.load().default_country or "US"
    for rid, d in Record.objects.filter(collection="leads").values_list("rid", "data"):
        d = d or {}
        for c in d.get("contacts") or []:
            if not isinstance(c, dict):
                continue
            for ph in [c.get("phone")] + list(c.get("otherPhones") or []):
                n = norm(ph, country)
                if n and n not in m:
                    m[n] = (rid, d.get("name") or "", c.get("name") or "")
    _IDX.update(at=time.time(), map=m)
    return m


def match_lead(n):
    return lead_index().get(n) or ("", "", "")


def lead_phones(data, all_numbers=True):
    """[{phone, name}] from a lead's contacts, in order, without repeats."""
    out, seen = [], set()
    country = PhoneSettings.load().default_country or "US"
    for c in (data or {}).get("contacts") or []:
        if not isinstance(c, dict):
            continue
        for ph in [c.get("phone")] + list(c.get("otherPhones") or []):
            n = norm(ph, country)
            if n and n not in seen:
                seen.add(n)
                out.append({"phone": n, "name": c.get("name") or ""})
            if out and not all_numbers:
                return out
    return out


def ai_consent(lead_id, phone):
    """Did the contact with this number tick "Agreed to AI calls" on the lead?"""
    rec = Record.objects.filter(collection="leads", rid=lead_id).first() if lead_id and phone else None
    country = PhoneSettings.load().default_country or "US"
    for c in ((rec.data or {}).get("contacts") or []) if rec else []:
        if isinstance(c, dict) and c.get("consent") and phone in [norm(x, country) for x in [c.get("phone")] + list(c.get("otherPhones") or [])]:
            return True
    return False


# ---------------- line type (landline / cell) and the AI / recorded-call consent rule ----------------
LANDLINE_TYPES = ("landline", "tollFree")   # VoIP numbers are treated like cell phones


def line_type(n):
    """'landline', 'mobile', 'fixedVoip', ... or '' when unknown. Looked up once with Twilio and saved."""
    from .models import LineType
    n = norm(n)
    if not n:
        return ""
    got = LineType.objects.filter(number=n).first()
    if got:
        return got.type
    if not PhoneSettings.load().line_lookup:
        return ""
    p = PhoneProvider.objects.filter(kind="twilio", enabled=True).order_by("id").first()
    if not p:
        return ""
    try:
        r = P.get(p).client().lookups.v2.phone_numbers(n).fetch(fields="line_type_intelligence")
        info = r.line_type_intelligence or {}
    except Exception as e:  # don't save: try again next time
        log.warning("line type lookup for %s failed: %s", n, e)
        return ""
    t = str(info.get("type") or "unknown")[:20]
    LineType.objects.update_or_create(number=n, defaults={"type": t, "carrier": str(info.get("carrier_name") or "")[:150]})
    return t


def call_allowed(c, lead_id, phone):
    """AI and voice broadcast campaigns: may this number get an artificial-voice / recorded call?
    Yes with the contact's consent; also for landlines when the campaign allows that (business landlines)."""
    if not c.ai_consent_only:
        return True
    if ai_consent(lead_id, phone):
        return True
    return bool(c.consent_landlines) and line_type(phone) in LANDLINE_TYPES


# ---------------- timeline ----------------
def log_activity(lead_id, type_, text, outcome="", user=None, extra=None, touch=True):
    """Add an entry to the lead's activity timeline (the same one the CRM screen shows)."""
    if not lead_id:
        return ""
    rid = uuid.uuid4().hex
    data = {"leadId": lead_id, "type": type_, "text": text, "outcome": outcome or "", "by": str(user.id) if user else "",
            "at": int(time.time() * 1000), **(extra or {})}
    Record.objects.create(collection="activities", rid=rid, data=data, lead_id=lead_id, created_by=user)
    if touch and type_ in ("call", "sms", "email", "meeting"):
        rec = Record.objects.filter(collection="leads", rid=lead_id).first()
        if rec:
            rec.data = {**(rec.data or {}), "lastContact": data["at"], "updatedAt": data["at"]}
            rec.save(update_fields=["data", "updated_at"])
    return rid


def set_stage(lead_id, stage, user=None):
    rec = Record.objects.filter(collection="leads", rid=lead_id).first()
    if not rec or not stage or (rec.data or {}).get("stage") == stage:
        return
    old = (rec.data or {}).get("stage")
    now = int(time.time() * 1000)
    d = {**rec.data, "stage": stage, "updatedAt": now}
    from core.access import settings_row
    st = {s.get("k"): s for s in ((settings_row().data or {}).get("stages") or [])}
    if (st.get(stage) or {}).get("t") == "won":
        d["wonAt"] = now
    rec.data = d
    rec.save(update_fields=["data", "updated_at"])
    names = {k: v.get("n") for k, v in st.items()}
    log_activity(lead_id, "stage", f"{names.get(old, old)} → {names.get(stage, stage)}", user=user, touch=False)


# ---------------- providers & numbers ----------------
def default_provider(kind_needed=None):
    qs = PhoneProvider.objects.filter(enabled=True).order_by("-is_default", "id")
    for p in qs:
        a = P.get(p)
        if kind_needed == "browser" and not p.can_browser_call:
            continue
        if kind_needed == "dialer" and not a.dialer:
            continue
        if kind_needed == "sms" and not a.sms:
            continue
        return p
    return None


def my_numbers(user, need="voice"):
    qs = PhoneNumber.objects.filter(provider__enabled=True, **{need: True}).select_related("provider")
    return sorted(qs, key=lambda n: (n.owner_id != user.id, n.number))


def caller_id_for(user, provider=None, to=""):
    nums = [n for n in my_numbers(user, "voice") if provider is None or n.provider_id == provider.pk]
    own = [n for n in nums if n.owner_id == user.id]
    if own:
        return own[0].number
    ac = area_code(to)
    same = [n for n in nums if ac and area_code(n.number) == ac]
    return (same or nums or [None])[0].number if (same or nums) else ""


def me_info(user):
    """What the phone part of the screen needs to know about this person."""
    s = PhoneSettings.load()
    prov = default_provider()
    browser = default_provider("browser")
    out = {"enabled": bool(prov), "browser": bool(browser), "browserKind": browser.kind if browser else "",
           "sms": bool(default_provider("sms")), "dialer": bool(default_provider("dialer")),
           "numbers": [{"id": n.id, "number": n.number, "label": n.label, "mine": n.owner_id == user.id, "sms": n.sms, "voice": n.voice}
                       for n in my_numbers(user, "voice")[:50]],
           "record": s.record_calls, "country": s.default_country, "hours": {"start": s.hours_start, "end": s.hours_end},
           "unreadSms": Sms.objects.filter(direction="in", read=False).filter(Q(user=user) | Q(user__isnull=True)).count()}
    return out


def send_sms(user, to, body, lead_id="", frm="", batch="", queue=False, media=None):
    """Send (or queue) a text. Returns the Sms row. Raises ProviderError when it can't be sent."""
    s = PhoneSettings.load()
    to_n = norm(to)
    if not to_n:
        raise P.ProviderError("That isn't a phone number.")
    if s.dnc_check and is_dnc(to_n):
        raise P.ProviderError(f"{pretty(to_n)} is on the Do Not Call list.")
    num = None
    if frm:
        num = PhoneNumber.objects.filter(Q(number=norm(frm)) | Q(pk=int(frm) if str(frm).isdigit() else 0), sms=True).select_related("provider").first()
    if not num:
        # reply from the number the person last texted us on, else my number, else any
        last = Sms.objects.filter(Q(from_number=to_n) | Q(to_number=to_n)).order_by("-at").first()
        mine = last.to_number if last and last.direction == "in" else last.from_number if last else ""
        num = PhoneNumber.objects.filter(number=mine, sms=True, provider__enabled=True).select_related("provider").first() if mine else None
        num = num or next(iter(my_numbers(user, "sms")), None)
    if not num:
        raise P.ProviderError("No phone number can send texts. An admin can add one under Admin > Phone.")
    if not lead_id:
        lead_id = match_lead(to_n)[0]
    lead_name = ""
    if lead_id:
        rec = Record.objects.filter(collection="leads", rid=lead_id).first()
        lead_name = (rec.data or {}).get("name", "") if rec else ""
    first = not Sms.objects.filter(Q(from_number=to_n) | Q(to_number=to_n)).exists()
    text = body.strip()
    if first and s.sms_opt_out_text and batch:
        text = f"{text}\n{s.sms_opt_out_text}"
    m = Sms.objects.create(provider=num.provider, direction="out", from_number=num.number, to_number=to_n, body=text, media=media or [],
                           status="queued", user=user, lead_id=lead_id, lead_name=lead_name, batch=batch)
    if not queue:
        deliver_sms(m)
    return m


def deliver_sms(m):
    try:
        m.sid = P.checked(m.provider, lambda a: a.send_sms(m.from_number, m.to_number, m.body, m.media or None)) or m.sid
        m.status = "sent"
        m.error = ""
    except P.ProviderError as e:
        m.status = "failed"
        m.error = str(e)
    m.save()
    if m.status == "sent" and m.lead_id:
        log_activity(m.lead_id, "sms", m.body, "Sent", user=m.user, extra={"smsId": m.id})
    if m.status == "failed" and not m.batch:
        raise P.ProviderError(m.error)
    return m


def receive_sms(provider, frm, to, body, sid="", media=None, at=None):
    frm, to = norm(frm), norm(to)
    if sid and Sms.objects.filter(sid=sid).exists():
        return None
    lead_id, lead_name, _ = match_lead(frm)
    num = PhoneNumber.objects.filter(number=to).first()
    owner = num.owner if num else None
    m = Sms.objects.create(provider=provider, sid=sid, direction="in", from_number=frm, to_number=to, body=body or "",
                           media=media or [], status="received", lead_id=lead_id, lead_name=lead_name, read=False, user=owner)
    if at:
        Sms.objects.filter(pk=m.pk).update(at=at)
    word = (body or "").strip().upper()
    if word in ("STOP", "STOPALL", "UNSUBSCRIBE", "CANCEL", "END", "QUIT"):
        add_dnc(frm, "Texted " + word, "sms_stop")
    if lead_id:
        log_activity(lead_id, "sms", body or "(picture)", "Received", extra={"smsId": m.id})
    return m


def user_identity(user):
    return f"u{user.pk}"


def user_from_identity(identity):
    s = str(identity or "")
    if s.startswith("client:"):
        s = s[7:]
    if s.startswith("u") and s[1:].isdigit():
        return User.objects.filter(pk=int(s[1:])).first()
    return None
