"""Google Calendar and Microsoft 365 (Graph) over plain HTTPS: OAuth, events in and out.

Each person connects as many calendars as they like (none, one or several, any mix). Tokens are stored
encrypted and refreshed as needed. Events map to Appointments both ways."""
import datetime
import logging
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from .models import CalSettings

log = logging.getLogger("cal")
TIMEOUT = 20


class CalError(Exception):
    pass


def redirect_uri(provider):
    return settings.PUBLIC_URL.rstrip("/") + f"/cal/oauth/{provider}/callback"


def _iso(d):
    return d.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _http(method, url, ok=(200, 201, 204), **kw):
    try:
        r = requests.request(method, url, timeout=TIMEOUT, **kw)
    except requests.RequestException as e:
        raise CalError(f"Couldn't reach the calendar service: {e}")
    if r.status_code not in ok:
        try:
            j = r.json()
            msg = (j.get("error") or {}).get("message") if isinstance(j.get("error"), dict) else j.get("error_description") or j.get("error")
        except ValueError:
            msg = r.text[:200]
        e = CalError(msg or f"HTTP {r.status_code}")
        e.status = r.status_code
        raise e
    return r


# ---------------------------------------------------------------- base
class Base:
    kind = ""

    def __init__(self, acct=None):
        self.a = acct
        self.s = CalSettings.get()

    # oauth
    def configured(self):
        raise NotImplementedError

    def auth_url(self, state):
        raise NotImplementedError

    def exchange(self, code):
        """-> dict(access_token, refresh_token, expires_in, email)"""
        raise NotImplementedError

    def save_tokens(self, tok):
        a = self.a
        a.access_token = tok["access_token"]
        if tok.get("refresh_token"):
            a.refresh_token = tok["refresh_token"]
        a.expires_at = timezone.now() + datetime.timedelta(seconds=int(tok.get("expires_in") or 3600) - 60)
        if a.pk:
            a.save(update_fields=["access_token_enc", "refresh_token_enc", "expires_at"])

    def token(self):
        a = self.a
        if a.access_token and a.expires_at and a.expires_at > timezone.now():
            return a.access_token
        if not a.refresh_token:
            raise CalError("Connect this calendar again (the sign-in expired).")
        self.save_tokens(self.refresh())
        return a.access_token

    def headers(self):
        return {"Authorization": f"Bearer {self.token()}"}


# ---------------------------------------------------------------- Google
class Google(Base):
    kind = "google"
    API = "https://www.googleapis.com/calendar/v3"
    SCOPES = "openid email https://www.googleapis.com/auth/calendar.events"

    def configured(self):
        return bool(self.s.google_client_id and self.s.google_client_secret)

    def auth_url(self, state):
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
            "client_id": self.s.google_client_id, "redirect_uri": redirect_uri("google"), "response_type": "code",
            "scope": self.SCOPES, "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true", "state": state})

    def exchange(self, code):
        tok = _http("POST", "https://oauth2.googleapis.com/token", data={
            "code": code, "client_id": self.s.google_client_id, "client_secret": self.s.google_client_secret,
            "redirect_uri": redirect_uri("google"), "grant_type": "authorization_code"}).json()
        info = _http("GET", "https://openidconnect.googleapis.com/v1/userinfo", headers={"Authorization": f"Bearer {tok['access_token']}"}).json()
        return {**tok, "email": info.get("email") or ""}

    def refresh(self):
        return _http("POST", "https://oauth2.googleapis.com/token", data={
            "refresh_token": self.a.refresh_token, "client_id": self.s.google_client_id, "client_secret": self.s.google_client_secret,
            "grant_type": "refresh_token"}).json()

    def _cal(self):
        from urllib.parse import quote
        return f"{self.API}/calendars/{quote(self.a.calendar_id or 'primary', safe='')}/events"

    def body(self, ap):
        if ap.all_day:
            when = {"start": {"date": ap.start.date().isoformat()}, "end": {"date": (ap.end.date() if ap.end.date() > ap.start.date() else ap.start.date() + datetime.timedelta(days=1)).isoformat()}}
        else:
            when = {"start": {"dateTime": _iso(ap.start)}, "end": {"dateTime": _iso(ap.end)}}
        att = [{"email": e} for e in ([ap.contact_email] if ap.contact_email else []) + list(ap.attendees or [])]
        return {"summary": ap.title, "location": ap.location, "description": ap.description, **when,
                **({"attendees": att} if att else {}), "status": "cancelled" if ap.status == "cancelled" else "confirmed",
                "extendedProperties": {"private": {"crmAppointment": str(ap.pk)}},
                **({"conferenceData": {"createRequest": {"requestId": f"crm-{ap.pk}-{int(ap.start.timestamp())}",
                                                         "conferenceSolutionKey": {"type": "hangoutsMeet"}}}}
                   if ap.video and not ap.meet_url else {})}

    def push(self, ap, ext):
        """Create or update the event. Returns {id, etag} (and meet_url when Google made a Meet link).
        Attendees get Google's invitation only for appointments marked invite (the CRM sends its own reminders)."""
        h = self.headers()
        q = f"?sendUpdates={'all' if ap.invite else 'none'}&conferenceDataVersion=1"
        if ext.get("id"):
            r = _http("PATCH", f"{self._cal()}/{ext['id']}{q}", headers=h, json=self.body(ap), ok=(200, 404, 410))
            if r.status_code in (404, 410):
                ext = {}
            else:
                return self._out(r.json())
        return self._out(_http("POST", f"{self._cal()}{q}", headers=h, json=self.body(ap)).json())

    @staticmethod
    def _out(j):
        return {"id": j["id"], "etag": j.get("etag", ""), **({"meet_url": j["hangoutLink"]} if j.get("hangoutLink") else {})}

    def delete(self, ext):
        if ext.get("id"):
            _http("DELETE", f"{self._cal()}/{ext['id']}?sendUpdates=none", headers=self.headers(), ok=(200, 204, 404, 410))

    def pull(self):
        """Changed events since last time: (events, new sync token). Each event: dict for upsert."""
        h = self.headers()
        params = {"singleEvents": "true", "maxResults": 250, "showDeleted": "true"}
        if self.a.sync_token:
            params["syncToken"] = self.a.sync_token
        else:
            params["timeMin"] = _iso(timezone.now() - datetime.timedelta(days=30))
        out, page = [], None
        while True:
            if page:
                params["pageToken"] = page
            r = _http("GET", self._cal(), headers=h, params=params, ok=(200, 410))
            if r.status_code == 410:  # sync token too old: start over
                self.a.sync_token = ""
                return self.pull()
            j = r.json()
            out += [self.parse(e) for e in j.get("items", [])]
            page = j.get("nextPageToken")
            if not page:
                return out, j.get("nextSyncToken", "")

    @staticmethod
    def parse(e):
        def when(x):
            x = x or {}
            if x.get("dateTime"):
                return parse_datetime(x["dateTime"]), False
            if x.get("date"):
                d = parse_date(x["date"])
                return timezone.make_aware(datetime.datetime.combine(d, datetime.time())), True
            return None, False
        s, all_day = when(e.get("start"))
        en, _ = when(e.get("end"))
        crm = ((e.get("extendedProperties") or {}).get("private") or {}).get("crmAppointment", "")
        return {"id": e.get("id"), "etag": e.get("etag", ""), "cancelled": e.get("status") == "cancelled", "title": e.get("summary") or "(no title)",
                "start": s, "end": en or s, "all_day": all_day, "location": e.get("location") or "", "description": e.get("description") or "",
                "meet_url": e.get("hangoutLink") or "", "attendees": [a.get("email") for a in e.get("attendees") or [] if a.get("email") and not a.get("self")],
                "crm_id": crm}


# ---------------------------------------------------------------- Microsoft
class Microsoft(Base):
    kind = "microsoft"
    API = "https://graph.microsoft.com/v1.0"
    SCOPES = "offline_access openid email User.Read Calendars.ReadWrite"

    def _auth(self, path):
        return f"https://login.microsoftonline.com/{self.s.ms_tenant or 'common'}/oauth2/v2.0/{path}"

    def configured(self):
        return bool(self.s.ms_client_id and self.s.ms_client_secret)

    def auth_url(self, state):
        return self._auth("authorize") + "?" + urlencode({
            "client_id": self.s.ms_client_id, "redirect_uri": redirect_uri("microsoft"), "response_type": "code",
            "scope": self.SCOPES, "response_mode": "query", "prompt": "select_account", "state": state})

    def exchange(self, code):
        tok = _http("POST", self._auth("token"), data={
            "client_id": self.s.ms_client_id, "client_secret": self.s.ms_client_secret, "code": code,
            "redirect_uri": redirect_uri("microsoft"), "grant_type": "authorization_code", "scope": self.SCOPES}).json()
        me = _http("GET", f"{self.API}/me", headers={"Authorization": f"Bearer {tok['access_token']}"}).json()
        return {**tok, "email": me.get("mail") or me.get("userPrincipalName") or ""}

    def refresh(self):
        return _http("POST", self._auth("token"), data={
            "client_id": self.s.ms_client_id, "client_secret": self.s.ms_client_secret, "refresh_token": self.a.refresh_token,
            "grant_type": "refresh_token", "scope": self.SCOPES}).json()

    def _events(self):
        return f"{self.API}/me/calendars/{self.a.calendar_id}/events" if self.a.calendar_id not in ("", "primary") else f"{self.API}/me/events"

    def body(self, ap):
        if ap.all_day:
            end = ap.end if ap.end.date() > ap.start.date() else ap.start + datetime.timedelta(days=1)
            when = {"isAllDay": True, "start": {"dateTime": ap.start.date().isoformat() + "T00:00:00", "timeZone": "UTC"},
                    "end": {"dateTime": end.date().isoformat() + "T00:00:00", "timeZone": "UTC"}}
        else:
            when = {"isAllDay": False, "start": {"dateTime": _iso(ap.start)[:-1], "timeZone": "UTC"}, "end": {"dateTime": _iso(ap.end)[:-1], "timeZone": "UTC"}}
        att = [{"emailAddress": {"address": e}, "type": "required"} for e in ([ap.contact_email] if ap.contact_email else []) + list(ap.attendees or [])]
        return {"subject": ap.title, "body": {"contentType": "text", "content": ap.description or ""},
                "location": {"displayName": ap.location or ""}, **when, **({"attendees": att} if att else {}),
                **({"isOnlineMeeting": True, "onlineMeetingProvider": "teamsForBusiness"} if ap.video and not ap.meet_url else {}),
                "singleValueExtendedProperties": [{"id": "String {66f5a359-4659-4830-9070-00047ec6ac6e} Name crmAppointment", "value": str(ap.pk)}]}

    def push(self, ap, ext):
        h = {**self.headers(), "Prefer": 'outlook.timezone="UTC"'}
        if ext.get("id"):
            r = _http("PATCH", f"{self.API}/me/events/{ext['id']}", headers=h, json=self.body(ap), ok=(200, 404))
            if r.status_code != 404:
                return self._out(r.json())
        return self._out(_http("POST", self._events(), headers=h, json=self.body(ap)).json())

    @staticmethod
    def _out(j):
        url = ((j.get("onlineMeeting") or {}).get("joinUrl")) or ""
        return {"id": j["id"], "etag": j.get("changeKey", ""), **({"meet_url": url} if url else {})}

    def delete(self, ext):
        if ext.get("id"):
            _http("DELETE", f"{self.API}/me/events/{ext['id']}", headers=self.headers(), ok=(200, 204, 404))

    def pull(self):
        h = {**self.headers(), "Prefer": 'outlook.timezone="UTC", odata.maxpagesize=200'}
        url = self.a.sync_token or (f"{self.API}/me/calendarView/delta?" + urlencode({
            "startDateTime": _iso(timezone.now() - datetime.timedelta(days=30)), "endDateTime": _iso(timezone.now() + datetime.timedelta(days=365))}))
        out = []
        while url:
            r = _http("GET", url, headers=h, ok=(200, 410))
            if r.status_code == 410:
                self.a.sync_token = ""
                return self.pull()
            j = r.json()
            out += [self.parse(e) for e in j.get("value", [])]
            url = j.get("@odata.nextLink")
            if j.get("@odata.deltaLink"):
                return out, j["@odata.deltaLink"]
        return out, ""

    @staticmethod
    def parse(e):
        if "@removed" in e:
            return {"id": e.get("id"), "cancelled": True}

        def when(x):
            if not x or not x.get("dateTime"):
                return None
            d = parse_datetime(x["dateTime"][:19])
            return timezone.make_aware(d, datetime.timezone.utc) if d and timezone.is_naive(d) else d
        s = when(e.get("start"))
        crm = next((p.get("value") for p in e.get("singleValueExtendedProperties") or [] if "crmAppointment" in (p.get("id") or "")), "")
        return {"id": e.get("id"), "etag": e.get("changeKey", ""), "cancelled": bool(e.get("isCancelled")), "title": e.get("subject") or "(no title)",
                "start": s, "end": when(e.get("end")) or s, "all_day": bool(e.get("isAllDay")),
                "location": (e.get("location") or {}).get("displayName") or "", "description": (e.get("bodyPreview") or ""),
                "meet_url": ((e.get("onlineMeeting") or {}).get("joinUrl")) or "",
                "attendees": [(a.get("emailAddress") or {}).get("address") for a in e.get("attendees") or [] if (a.get("emailAddress") or {}).get("address")],
                "crm_id": crm or ""}


KINDS = {"google": Google, "microsoft": Microsoft}


def get(acct):
    return KINDS[acct.provider](acct)
