"""Talking to phone companies. One class per kind of provider, all with the same methods.

- Twilio: calls in the browser, the dialer, texts, recordings, numbers (search and buy).
- voip.ms: texts (sent and received), call history, and calling from your own SIP phone.
  voip.ms has no API to start calls, so browser calling and the dialer need Twilio.
- Practice: pretend calls and texts, for training agents and trying the dialer for free."""
import datetime
import random
import uuid

import requests
from django.conf import settings
from django.utils import timezone


class ProviderError(Exception):
    pass


def hook(provider, name, **q):
    """Public URL of one of our webhooks for this provider."""
    base = settings.PUBLIC_URL.rstrip("/")
    qs = "&".join(f"{k}={v}" for k, v in q.items() if v not in (None, ""))
    return f"{base}/tw/{provider.pk}/{name}" + (f"?{qs}" if qs else "")


class Base:
    browser = False
    dialer = False
    sms = True
    voice = True

    def __init__(self, p):
        self.p = p

    def test(self):
        return "ok"

    def setup(self):
        return {}

    def numbers(self):
        return []

    def route_number(self, sid, number):
        pass

    def search(self, area_code="", country="US", contains=""):
        raise ProviderError("This provider can't search for numbers here.")

    def buy(self, number):
        raise ProviderError("This provider can't buy numbers here.")

    def send_sms(self, frm, to, body, media=None):
        raise ProviderError("This provider can't send texts.")

    def call(self, frm, to, url, status_url, timeout=25, record=False, rec_url="", amd=False, amd_mode="Enable"):
        raise ProviderError("This provider can't start calls from the CRM. Use Twilio for the dialer and browser calling.")

    def hangup(self, sid):
        pass

    def redirect(self, sid, url):
        pass

    def token(self, identity):
        raise ProviderError("Browser calling needs a Twilio provider.")

    def recording(self, url):
        raise ProviderError("No recordings here.")

    def fetch_sms(self, since):
        return []

    def fetch_calls(self, since):
        return []


# ---------------- Twilio ----------------
class Twilio(Base):
    browser = True
    dialer = True

    def client(self):
        if not (self.p.account and self.p.secret):
            raise ProviderError("Enter the Twilio Account SID and Auth Token.")
        from twilio.rest import Client
        return Client(self.p.account, self.p.secret)

    def _err(self, e):
        msg = getattr(e, "msg", None) or str(e)
        code = getattr(e, "code", None)
        if getattr(e, "status", None) == 401:
            return ProviderError("Twilio didn't accept the Account SID or Auth Token.")
        return ProviderError(f"Twilio: {msg}" + (f" (error {code})" if code else ""))

    def test(self):
        try:
            acc = self.client().api.v2010.accounts(self.p.account).fetch()
        except ProviderError:
            raise
        except Exception as e:
            raise self._err(e)
        return f"Connected to {acc.friendly_name} ({acc.type}, {acc.status})"

    def setup(self):
        """Create the API key and TwiML App that browser calling needs, and point the app at us."""
        c = self.client()
        out = {}
        try:
            if not (self.p.api_key_sid and self.p.api_secret):
                k = c.new_keys.create(friendly_name="CRM Ninja")
                self.p.api_key_sid, self.p.api_secret = k.sid, k.secret
                out["key"] = "created"
            url = hook(self.p, "client")
            if self.p.app_sid:
                try:
                    c.applications(self.p.app_sid).update(voice_url=url, voice_method="POST")
                    out["app"] = "updated"
                except Exception:
                    self.p.app_sid = ""
            if not self.p.app_sid:
                app = c.applications.create(friendly_name="CRM Ninja browser phone", voice_url=url, voice_method="POST")
                self.p.app_sid = app.sid
                out["app"] = "created"
        except ProviderError:
            raise
        except Exception as e:
            raise self._err(e)
        self.p.save()
        return out

    def numbers(self):
        try:
            rows = self.client().incoming_phone_numbers.list(limit=500)
        except ProviderError:
            raise
        except Exception as e:
            raise self._err(e)
        return [{"number": n.phone_number, "sid": n.sid, "label": n.friendly_name or "",
                 "voice": bool((n.capabilities or {}).get("voice", True)), "sms": bool((n.capabilities or {}).get("sms", True)),
                 "routed": bool(n.voice_url and "/tw/" in n.voice_url)} for n in rows]

    def route_number(self, sid, number):
        try:
            self.client().incoming_phone_numbers(sid).update(
                voice_url=hook(self.p, "inbound"), voice_method="POST",
                status_callback=hook(self.p, "status"), status_callback_method="POST",
                sms_url=hook(self.p, "sms"), sms_method="POST")
        except Exception as e:
            raise self._err(e)

    def search(self, area_code="", country="US", contains=""):
        try:
            kw = {"limit": 20}
            if area_code:
                kw["area_code"] = int(area_code)
            if contains:
                kw["contains"] = contains
            rows = self.client().available_phone_numbers(country).local.list(**kw)
        except Exception as e:
            raise self._err(e)
        return [{"number": r.phone_number, "region": r.region or "", "locality": r.locality or ""} for r in rows]

    def buy(self, number):
        try:
            n = self.client().incoming_phone_numbers.create(
                phone_number=number, friendly_name="CRM Ninja", voice_url=hook(self.p, "inbound"), voice_method="POST",
                sms_url=hook(self.p, "sms"), sms_method="POST", status_callback=hook(self.p, "status"))
        except Exception as e:
            raise self._err(e)
        return {"number": n.phone_number, "sid": n.sid}

    def send_sms(self, frm, to, body, media=None):
        try:
            kw = {"from_": frm, "to": to, "body": body, "status_callback": hook(self.p, "sms-status")}
            if media:
                kw["media_url"] = media
            m = self.client().messages.create(**kw)
        except Exception as e:
            raise self._err(e)
        return m.sid

    def call(self, frm, to, url, status_url, timeout=25, record=False, rec_url="", amd=False, amd_mode="Enable"):
        kw = {"from_": frm, "to": to, "url": url, "method": "POST", "status_callback": status_url,
              "status_callback_event": ["initiated", "ringing", "answered", "completed"], "status_callback_method": "POST",
              "timeout": timeout}
        if record:
            kw.update(record=True, recording_status_callback=rec_url, recording_status_callback_method="POST")
        if amd:
            kw["machine_detection"] = amd_mode
            kw["machine_detection_timeout"] = 5 if amd_mode == "Enable" else 30
        try:
            c = self.client().calls.create(**kw)
        except Exception as e:
            raise self._err(e)
        return c.sid

    def hangup(self, sid):
        try:
            self.client().calls(sid).update(status="completed")
        except Exception:
            pass

    def redirect(self, sid, url):
        try:
            self.client().calls(sid).update(url=url, method="POST")
        except Exception as e:
            raise self._err(e)

    def token(self, identity):
        if not (self.p.api_key_sid and self.p.api_secret and self.p.app_sid):
            raise ProviderError("Browser calling isn't set up yet. An admin needs to click Set up on the Twilio provider.")
        from twilio.jwt.access_token import AccessToken
        from twilio.jwt.access_token.grants import VoiceGrant
        t = AccessToken(self.p.account, self.p.api_key_sid, self.p.api_secret, identity=identity, ttl=3600)
        t.add_grant(VoiceGrant(outgoing_application_sid=self.p.app_sid, incoming_allow=True))
        tok = t.to_jwt()
        return tok.decode() if isinstance(tok, bytes) else tok

    def recording(self, url):
        r = requests.get(url + (".mp3" if not url.endswith(".mp3") else ""), auth=(self.p.account, self.p.secret), stream=True, timeout=30)
        if r.status_code >= 400:
            raise ProviderError("Twilio wouldn't send that recording.")
        return r

    def validate(self, url, params, signature):
        from twilio.request_validator import RequestValidator
        return RequestValidator(self.p.secret).validate(url, params, signature)


# ---------------- voip.ms ----------------
class Voipms(Base):
    """voip.ms REST API. The server's IP address must be allowed in voip.ms > Main Menu > SOAP and REST/JSON API."""
    URL = "https://voip.ms/api/v1/rest.php"

    def _get(self, method, **params):
        if not (self.p.account and self.p.secret):
            raise ProviderError("Enter the voip.ms API username (your login email) and API password.")
        try:
            r = requests.get(self.URL, params={"api_username": self.p.account, "api_password": self.p.secret, "method": method, **params}, timeout=20)
            j = r.json()
        except Exception as e:
            raise ProviderError(f"Couldn't reach voip.ms: {e}")
        st = j.get("status")
        if st != "success":
            hints = {"invalid_credentials": "voip.ms didn't accept the API username or password.",
                     "ip_not_enabled": "voip.ms blocked this server. Add the server's IP address in voip.ms under Main Menu > SOAP and REST/JSON API.",
                     "api_not_enabled": "The voip.ms API is off. Turn it on under Main Menu > SOAP and REST/JSON API.",
                     "no_sms": "No texts found."}
            if st == "no_sms" or st == "no_cdr":
                return {}
            raise ProviderError(hints.get(st, f"voip.ms said: {st}"))
        return j

    def test(self):
        j = self._get("getBalance")
        bal = (j.get("balance") or {}).get("current_balance")
        return f"Connected to voip.ms. Balance: ${float(bal or 0):.2f}"

    def numbers(self):
        j = self._get("getDIDsInfo")
        out = []
        for d in j.get("dids") or []:
            n = "+1" + str(d.get("did")) if len(str(d.get("did"))) == 10 else "+" + str(d.get("did"))
            out.append({"number": n, "sid": str(d.get("did")), "label": d.get("description") or "",
                        "voice": True, "sms": str(d.get("sms_enabled")) == "1", "routed": True})
        return out

    @staticmethod
    def _did(n):
        n = "".join(ch for ch in n if ch.isdigit())
        return n[1:] if len(n) == 11 and n.startswith("1") else n

    def send_sms(self, frm, to, body, media=None):
        if media:
            j = self._get("sendMMS", did=self._did(frm), dst=self._did(to), message=body[:2048], media1=media[0])
        else:
            parts = [body[i:i + 160] for i in range(0, len(body), 160)] or [""]
            j = {}
            for part in parts:
                j = self._get("sendSMS", did=self._did(frm), dst=self._did(to), message=part)
        return str(j.get("sms") or j.get("mms") or "")

    def fetch_sms(self, since):
        tz = timezone.get_current_timezone()
        start = timezone.localtime(since, tz).strftime("%Y-%m-%d")
        end = timezone.localtime(timezone.now(), tz).strftime("%Y-%m-%d")
        j = self._get("getSMS", type=1, **{"from": start, "to": end, "limit": 500})
        out = []
        for m in j.get("sms") or []:
            out.append({"sid": "vms-" + str(m.get("id")), "from": "+1" + m.get("contact", "") if len(m.get("contact", "")) == 10 else m.get("contact", ""),
                        "to": "+1" + m.get("did", "") if len(m.get("did", "")) == 10 else m.get("did", ""),
                        "body": m.get("message") or "", "at": m.get("date")})
        return out

    def fetch_calls(self, since):
        start = timezone.localtime(since).strftime("%Y-%m-%d")
        end = timezone.localtime(timezone.now()).strftime("%Y-%m-%d")
        j = self._get("getCDR", date_from=start, date_to=end, answered=1, noanswer=1, busy=1, failed=1, timezone=0)
        out = []
        for c in j.get("cdr") or []:
            out.append({"sid": "vms-" + str(c.get("uniqueid") or c.get("callerid", "") + c.get("date", "")),
                        "from": c.get("callerid", ""), "to": c.get("destination", ""), "status": (c.get("disposition") or "").lower(),
                        "duration": int(c.get("seconds") or 0), "at": c.get("date"), "description": c.get("description") or ""})
        return out


# ---------------- Practice ----------------
class Practice(Base):
    """Nothing is really dialed. The phone worker plays out each call: rings, then answered by a
    person, a machine, nobody, or busy. Good for training and for trying the dialer settings."""
    browser = True
    dialer = True

    def test(self):
        return "Practice mode is ready. No real calls or texts are made."

    def numbers(self):
        return [{"number": "+15550100" + str(i).zfill(3)[-3:], "sid": f"practice-{i}", "label": f"Practice line {i}",
                 "voice": True, "sms": True, "routed": True} for i in range(1, 4)]

    def route_number(self, sid, number):
        pass

    def search(self, area_code="", country="US", contains=""):
        ac = area_code or "555"
        return [{"number": f"+1{ac}01{random.randint(10000, 99999)}"[:12], "region": "Practice", "locality": "Practice"} for _ in range(5)]

    def buy(self, number):
        return {"number": number, "sid": "practice-" + uuid.uuid4().hex[:8]}

    def send_sms(self, frm, to, body, media=None):
        return "SMpractice" + uuid.uuid4().hex[:24]

    def call(self, frm, to, url, status_url, timeout=25, record=False, rec_url="", amd=False, amd_mode="Enable"):
        return "CApractice" + uuid.uuid4().hex[:24]

    def token(self, identity):
        return "practice"

    def recording(self, url):
        raise ProviderError("Practice calls aren't recorded.")


KINDS = {"twilio": Twilio, "voipms": Voipms, "practice": Practice}


def get(p):
    return KINDS[p.kind](p)


def checked(p, fn):
    """Run fn(adapter); remember the error (or clear it) on the provider."""
    a = get(p)
    try:
        out = fn(a)
        if p.last_error:
            p.last_error = ""
        p.last_check = timezone.now()
        p.save(update_fields=["last_error", "last_check"])
        return out
    except ProviderError as e:
        p.last_error = str(e)[:500]
        p.last_check = timezone.now()
        p.save(update_fields=["last_error", "last_check"])
        raise


def ago(**kw):
    return timezone.now() - datetime.timedelta(**kw)
