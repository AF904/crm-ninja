import datetime
import hashlib
import hmac
import json
import time
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import Record, User
from . import calendly as CL
from . import providers as CP
from . import sync
from .models import Appointment, CalendarAccount, CalSettings


def mkuser(name, role="admin"):
    return User.objects.create_user(username=name, email=f"{name}@ex.com", password="x" * 12, role=role)


class AppointmentApiTests(TestCase):
    def setUp(self):
        self.u = mkuser("ann")
        self.c = APIClient()
        self.c.force_authenticate(self.u)
        Record.objects.create(collection="leads", rid="L1", data={"name": "Acme", "contacts": [{"name": "Bo Lee", "email": "bo@acme.com", "phone": "+15125550100"}]})

    def test_create_makes_task_and_fills_contact(self):
        s = timezone.now() + datetime.timedelta(days=1)
        r = self.c.post("/api/cal/events", {"title": "Demo", "start": s.isoformat(), "leadId": "L1"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        a = Appointment.objects.get()
        self.assertEqual(a.contact_email, "bo@acme.com")
        self.assertEqual(a.end - a.start, datetime.timedelta(minutes=30))
        self.assertTrue(a.needs_push)
        t = Record.objects.get(collection="tasks", rid=a.task_rid)
        self.assertEqual(t.data["leadId"], "L1")
        self.assertFalse(t.data["done"])
        self.assertTrue(Record.objects.filter(collection="activities", lead_id="L1").exists())
        # cancelling closes the task
        r = self.c.put(f"/api/cal/events/{a.pk}", {"status": "cancelled"}, format="json")
        self.assertEqual(r.status_code, 200)
        t.refresh_from_db()
        self.assertTrue(t.data["done"])
        got = self.c.get("/api/cal/events", {"start": (s - datetime.timedelta(days=1)).isoformat(), "end": (s + datetime.timedelta(days=1)).isoformat()}).json()
        self.assertEqual(got, [])

    def test_rep_cant_edit_others(self):
        rep = mkuser("rob", "rep")
        a = Appointment.objects.create(owner=self.u, title="Mine", start=timezone.now(), end=timezone.now())
        c = APIClient()
        c.force_authenticate(rep)
        self.assertEqual(c.put(f"/api/cal/events/{a.pk}", {"title": "x"}, format="json").status_code, 404)

    def test_validation(self):
        r = self.c.post("/api/cal/events", {"title": "", "start": timezone.now().isoformat()}, format="json")
        self.assertEqual(r.status_code, 400)


class ReminderTests(TestCase):
    def test_closest_reminder_only_once(self):
        u = mkuser("ann")
        s = CalSettings.get()
        s.email_reminders, s.sms_reminders = [1440, 60], []
        s.save()
        now = timezone.now()
        a = Appointment.objects.create(owner=u, title="Call", start=now + datetime.timedelta(minutes=30), end=now + datetime.timedelta(minutes=60), contact_email="x@y.com")
        with mock.patch.object(sync, "send_reminder", return_value="ok") as m:
            self.assertEqual(sync.reminders(now), 1)
            self.assertEqual(sync.reminders(now), 0)
        self.assertEqual(m.call_count, 1)
        a.refresh_from_db()
        self.assertEqual(sorted(a.reminders_sent), ["email:1440", "email:60"])

    def test_email_reminder_queues_message(self):
        from mail.models import MailAccount, Message
        u = mkuser("ann")
        MailAccount.objects.create(user=u, email="ann@ex.com", provider="other")
        a = Appointment.objects.create(owner=u, title="Call", start=timezone.now() + datetime.timedelta(hours=2), end=timezone.now() + datetime.timedelta(hours=3),
                                       contact_email="bo@acme.com", contact_name="Bo Lee")
        self.assertTrue(sync.send_reminder(a, "email", CalSettings.get()).startswith("queued"))
        m = Message.objects.get()
        self.assertEqual(m.folder, "outbox")
        self.assertIn("Hi Bo", m.html)


@override_settings(PUBLIC_URL="https://crm.example.com")
class SyncTests(TestCase):
    def setUp(self):
        self.u = mkuser("ann")
        self.acct = CalendarAccount.objects.create(user=self.u, provider="google", email="ann@gmail.com")
        Record.objects.create(collection="leads", rid="L1", data={"name": "Acme", "contacts": [{"email": "bo@acme.com"}]})

    def ev(self, **kw):
        s = timezone.now().replace(microsecond=0) + datetime.timedelta(days=2)
        return {"id": "g1", "etag": "e1", "cancelled": False, "title": "Lunch", "start": s, "end": s + datetime.timedelta(hours=1),
                "all_day": False, "location": "", "description": "", "meet_url": "", "attendees": ["bo@acme.com"], "crm_id": "", **kw}

    def test_pull_creates_updates_and_cancels(self):
        sync.apply_event(self.acct, self.ev())
        a = Appointment.objects.get()
        self.assertEqual((a.source, a.lead_id, a.owner_id), ("google", "L1", self.u.pk))
        sync.apply_event(self.acct, self.ev(etag="e2", title="Lunch moved"))
        a.refresh_from_db()
        self.assertEqual(a.title, "Lunch moved")
        self.assertEqual(Appointment.objects.count(), 1)
        sync.apply_event(self.acct, {"id": "g1", "cancelled": True})
        a.refresh_from_db()
        self.assertEqual(a.status, "cancelled")

    def test_push_writes_to_each_connected_calendar(self):
        ms = CalendarAccount.objects.create(user=self.u, provider="microsoft", email="ann@outlook.com")
        a = Appointment.objects.create(owner=self.u, title="Demo", start=timezone.now(), end=timezone.now(), needs_push=True)
        with mock.patch.object(CP.Google, "push", return_value={"id": "G", "etag": "1"}), \
                mock.patch.object(CP.Microsoft, "push", return_value={"id": "M", "etag": "2"}):
            sync.push(a)
        a.refresh_from_db()
        self.assertEqual(a.ext, {f"a{self.acct.pk}": {"id": "G", "etag": "1"}, f"a{ms.pk}": {"id": "M", "etag": "2"}})
        self.assertFalse(a.needs_push)
        # our own event coming back doesn't duplicate
        sync.apply_event(self.acct, self.ev(id="G", etag="1", crm_id=str(a.pk)))
        self.assertEqual(Appointment.objects.count(), 1)

    def test_google_event_parse(self):
        e = CP.Google.parse({"id": "x", "summary": "S", "start": {"date": "2026-12-20"}, "end": {"date": "2026-12-21"},
                             "extendedProperties": {"private": {"crmAppointment": "7"}}})
        self.assertTrue(e["all_day"])
        self.assertEqual(e["crm_id"], "7")

    def test_oauth_url_and_state(self):
        s = CalSettings.get()
        s.google_client_id, s.google_client_secret = "cid", "sec"
        s.save()
        c = APIClient()
        c.force_authenticate(self.u)
        url = c.get("/api/cal/connect/google").json()["url"]
        self.assertIn("redirect_uri=https%3A%2F%2Fcrm.example.com%2Fcal%2Foauth%2Fgoogle%2Fcallback", url)
        self.assertIn("access_type=offline", url)
        self.assertEqual(CalSettings.get().google_client_secret, "sec")
        self.assertNotIn("sec", CalSettings.get().google_client_secret_enc)


class CalendlyTests(TestCase):
    def setUp(self):
        self.u = mkuser("ann")
        s = CalSettings.get()
        s.calendly_signing_key = "k3y"
        s.save()

    def post(self, body, key="k3y", t=None):
        raw = json.dumps(body).encode()
        t = str(int(t or time.time()))
        sig = hmac.new(key.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
        return self.client.post("/cal/calendly", raw, content_type="application/json", HTTP_CALENDLY_WEBHOOK_SIGNATURE=f"t={t},v1={sig}")

    def booking(self):
        return {"event": "invitee.created", "payload": {"uri": "https://api.calendly.com/inv/1", "email": "new@guy.com", "name": "New Guy",
                "text_reminder_number": "+15125550111",
                "scheduled_event": {"name": "Intro", "start_time": "2026-12-20T15:00:00.000000Z", "end_time": "2026-12-20T15:30:00.000000Z",
                                    "event_memberships": [{"user_email": "ann@ex.com"}], "location": {"join_url": "https://zoom.us/j/1"}}}}

    def test_booking_and_cancel(self):
        r = self.post(self.booking())
        self.assertEqual(r.status_code, 200, r.content)
        a = Appointment.objects.get()
        self.assertEqual((a.owner_id, a.source, a.contact_phone, a.meet_url), (self.u.pk, "calendly", "+15125550111", "https://zoom.us/j/1"))
        self.assertTrue(Record.objects.filter(collection="leads", rid=a.lead_id).exists())
        self.assertFalse(a.needs_push)
        self.assertEqual(self.post(self.booking()).content, b"duplicate")
        self.post({"event": "invitee.canceled", "payload": {"uri": "https://api.calendly.com/inv/1", "cancellation": {"reason": "busy"}}})
        a.refresh_from_db()
        self.assertEqual(a.status, "cancelled")

    def test_bad_signature_and_stale(self):
        self.assertEqual(self.post(self.booking(), key="nope").status_code, 403)
        self.assertEqual(self.post(self.booking(), t=time.time() - 3600).status_code, 403)
        self.assertFalse(Appointment.objects.exists())
