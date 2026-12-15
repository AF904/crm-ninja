"""Start calling from the Leads / Calls list, one-click results and Skip."""
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.models import Record, User
from phone import dialer as D
from phone.models import AgentSession, Call, DialerCampaign, DialerLead, PhoneNumber, PhoneProvider


class HoursTests(TestCase):
    """Start calling (the normal phone calling a list) asks whether it's inside calling hours where each number is."""
    def setUp(self):
        self.c = APIClient()
        self.c.force_authenticate(User.objects.create_user("rep", password="x", role="rep"))

    def at(self, utc_hour):
        from unittest import mock
        import datetime
        t = datetime.datetime(2026, 12, 15, utc_hour, 25, tzinfo=datetime.timezone.utc)
        return mock.patch("django.utils.timezone.now", return_value=t)

    def test_california_early_morning_is_outside(self):
        with self.at(14):  # 6:25 AM in California
            j = self.c.get("/api/phone/hours", {"n": "+17607802572"}).json()
        self.assertEqual((j["inHours"], j["local"], j["tz"]), (False, "6:25 AM", "America/Los_Angeles"))

    def test_california_afternoon_is_inside(self):
        with self.at(22):  # 2:25 PM in California
            self.assertTrue(self.c.get("/api/phone/hours", {"n": "+17607802572"}).json()["inHours"])

    def test_no_number(self):
        self.assertEqual(self.c.get("/api/phone/hours").status_code, 400)


@override_settings(PHONE_SKIP_SIGNATURE=True)
class SkipTests(TestCase):
    def setUp(self):
        self.rep = User.objects.create_user("rep", password="x", role="rep")
        self.p = PhoneProvider.objects.create(name="Practice", kind="practice", enabled=True)
        self.camp = DialerCampaign.objects.create(name="Q", mode="power", provider=self.p, owner=self.rep, status="running", quick=True,
                                                  calling_hours=False, max_attempts=1, retry_on=[])
        Record.objects.create(collection="leads", rid="L1", data={"name": "Acme", "contacts": [{"phone": "+19025550142"}]})
        self.dl = DialerLead.objects.create(campaign=self.camp, lead_id="L1", phones=[{"phone": "+19025550142", "name": ""}], phone="+19025550142",
                                            status="connected")
        self.s = AgentSession.objects.create(user=self.rep, campaign=self.camp, state="wrap", current_lead=self.dl)
        self.call = Call.objects.create(provider=self.p, kind="dialer", campaign=self.camp, dialer_lead=self.dl, agent=self.s,
                                        to_number="+19025550142", lead_id="L1", status="completed")
        AgentSession.objects.filter(pk=self.s.pk).update(current_call=self.call)
        self.c = APIClient()
        self.c.force_authenticate(self.rep)

    def test_skip_in_wrap_up(self):
        j = self.c.post("/api/dialer/agent/skip", {}, format="json").json()
        self.assertEqual(j["state"], "ready")
        self.dl.refresh_from_db()
        self.call.refresh_from_db()
        self.assertEqual((self.dl.status, self.call.disposition), ("skipped", "Skipped"))

    def test_skip_while_ringing(self):
        AgentSession.objects.filter(pk=self.s.pk).update(state="reserved")
        Call.objects.filter(pk=self.call.pk).update(status="ringing")
        self.dl.status = "dialing"
        self.dl.save()
        j = self.c.post("/api/dialer/agent/skip", {}, format="json").json()
        self.assertEqual(j["state"], "ready")
        self.dl.refresh_from_db()
        self.assertEqual(self.dl.status, "skipped")

    def test_nothing_to_skip(self):
        AgentSession.objects.filter(pk=self.s.pk).update(state="ready", current_lead=None, current_call=None)
        self.assertEqual(self.c.post("/api/dialer/agent/skip", {}, format="json").status_code, 400)
