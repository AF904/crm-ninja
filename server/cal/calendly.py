"""Calendly bookings come in as appointments (webhook subscription, organization scope).

Connect: an admin pastes a Calendly personal access token. We look up the organization, make a signing key,
and subscribe to invitee.created / invitee.canceled. Each delivery is checked against the signature."""
import datetime
import hashlib
import hmac
import logging
import secrets
import time
import uuid

import requests
from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core.models import Record, User
from .models import Appointment, CalendarAccount, CalSettings

log = logging.getLogger("cal")
API = "https://api.calendly.com"
TOLERANCE = 5 * 60


class CalendlyError(Exception):
    pass


def _req(method, path, token, **kw):
    try:
        r = requests.request(method, path if path.startswith("http") else API + path, timeout=20,
                             headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, **kw)
    except requests.RequestException as e:
        raise CalendlyError(f"Couldn't reach Calendly: {e}")
    if r.status_code == 401:
        raise CalendlyError("Calendly didn't accept that token.")
    if r.status_code >= 400:
        try:
            msg = r.json().get("message") or r.json().get("title")
        except ValueError:
            msg = r.text[:200]
        raise CalendlyError(f"Calendly: {msg or r.status_code}")
    return r.json() if r.content else {}


def hook_url():
    return settings.PUBLIC_URL.rstrip("/") + "/cal/calendly"


def connect(token):
    s = CalSettings.get()
    me = _req("GET", "/users/me", token)["resource"]
    key = secrets.token_urlsafe(32)
    if s.calendly_webhook and s.calendly_token:
        try:
            _req("DELETE", s.calendly_webhook, s.calendly_token)
        except CalendlyError:
            pass
    sub = _req("POST", "/webhook_subscriptions", token, json={
        "url": hook_url(), "events": ["invitee.created", "invitee.canceled"], "organization": me["current_organization"],
        "scope": "organization", "signing_key": key})["resource"]
    s.calendly_token, s.calendly_signing_key, s.calendly_webhook, s.calendly_error = token, key, sub["uri"], ""
    s.save()
    return me.get("name") or me.get("email") or "Calendly"


def disconnect():
    s = CalSettings.get()
    if s.calendly_webhook and s.calendly_token:
        try:
            _req("DELETE", s.calendly_webhook, s.calendly_token)
        except CalendlyError as e:
            log.warning("removing the Calendly webhook failed: %s", e)
    s.calendly_token = s.calendly_signing_key = ""
    s.calendly_webhook = ""
    s.save()


def verify(raw, header, key, now=None):
    """Calendly-Webhook-Signature: t=<unix>,v1=<hex hmac-sha256 of 't.body'>"""
    if not key or not header:
        return False
    parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
    t, sig = parts.get("t", ""), parts.get("v1", "")
    if not t.isdigit() or abs((now or time.time()) - int(t)) > TOLERANCE:
        return False
    want = hmac.new(key.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, sig)


def owner_for(emails):
    emails = [e.lower() for e in emails if e]
    if not emails:
        return None
    u = User.objects.filter(is_active=True).filter(Q(email__iexact=emails[0]) | Q(email__in=emails)).first()
    if u:
        return u
    a = CalendarAccount.objects.filter(email__in=emails).select_related("user").first()
    if a:
        return a.user
    from mail.models import MailAccount
    m = MailAccount.objects.filter(email__in=emails).select_related("user").first()
    return m.user if m else None


def find_or_make_lead(email, name, phone, s, owner):
    from mail.engine import email_index
    lead = email_index().get((email or "").lower(), "")
    if lead or not s.calendly_new_leads or not (email or name):
        return lead
    rid = "cl" + uuid.uuid4().hex[:12]
    now = int(time.time() * 1000)
    Record.objects.create(collection="leads", rid=rid, created_by=owner, data={
        "name": name or email, "source": "Calendly", "owner": str(owner.pk) if owner else "", "createdAt": now, "updatedAt": now,
        "contacts": [{"name": name or "", "email": email or "", "phone": phone or ""}]})
    return rid


def handle(body):
    """One webhook delivery (already verified). Returns what happened."""
    from . import sync
    ev, p = body.get("event"), body.get("payload") or {}
    uri = p.get("uri") or ""
    if ev == "invitee.canceled":
        ap = Appointment.objects.filter(calendly_uri=uri).first()
        if ap and ap.status != "cancelled":
            ap.status = "cancelled"
            ap.description = (ap.description + "\n" if ap.description else "") + f"Cancelled in Calendly: {(p.get('cancellation') or {}).get('reason') or ''}".strip()
            ap.save()
            sync.sync_task(ap)
            sync.log_booked(ap, "Meeting cancelled" if not p.get("rescheduled") else "Meeting rescheduled")
        return "cancelled"
    if ev != "invitee.created":
        return "ignored"
    if Appointment.objects.filter(calendly_uri=uri).exists():
        return "duplicate"
    s = CalSettings.get()
    se = p.get("scheduled_event") or {}
    hosts = [m.get("user_email") for m in se.get("event_memberships") or []]
    owner = owner_for(hosts)
    loc = se.get("location") or {}
    phone = p.get("text_reminder_number") or ""
    qa = "\n".join(f"{x.get('question')}: {x.get('answer')}" for x in p.get("questions_and_answers") or [])
    start, end = parse_datetime(se.get("start_time") or ""), parse_datetime(se.get("end_time") or "")
    if not start:
        return "no time"
    lead = find_or_make_lead(p.get("email"), p.get("name"), phone, s, owner)
    ap = Appointment.objects.create(
        owner=owner, created_by=owner, source="calendly", calendly_uri=uri, lead_id=lead,
        title=f"{se.get('name') or 'Meeting'} with {p.get('name') or p.get('email')}", start=start, end=end or start + datetime.timedelta(minutes=30),
        location=loc.get("location") or "", meet_url=loc.get("join_url") or "", description=qa,
        contact_name=p.get("name") or "", contact_email=p.get("email") or "", contact_phone=phone)
    sync.changed(ap, created=True)
    return "created"
