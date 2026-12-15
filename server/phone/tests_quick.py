"""Start calling from the Leads / Calls list, one-click results and Skip."""
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.models import Record, User
from phone import dialer as D
from phone.models import AgentSession, Call, DialerCampaign, DialerLead, PhoneNumber, PhoneProvider


@override_settings(PHONE_SKIP_SIGNATURE=True)
class QuickListTests(TestCase):
    def setUp(self):
        self.rep = User.objects.create_user("rep", password="x", role="rep")
        self.p = PhoneProvider.objects.create(name="Practice", kind="practice", enabled=True)
        self.num = PhoneNumber.objects.create(provider=self.p, number="+19025550100", dialer=True)
        for i, n in enumerate(["L1", "L2", "L3"]):
            Record.objects.create(collection="leads", rid=n, owner=self.rep,
                                  data={"name": f"Lead {n}", "contacts": [{"name": f"C{i}", "phone": f"+1902555014{i}"}]})
        Record.objects.create(collection="leads", rid="L4", owner=self.rep, data={"name": "No phone", "contacts": [{"name": "X"}]})
        self.c = APIClient()
        self.c.force_authenticate(self.rep)

    def start(self, **body):
        return self.c.post("/api/dialer/quick", body, format="json")

    def test_leads_in_the_given_order(self):
        r = self.start(leadIds=["L3", "L1", "L4", "L2"], name="Morning")
        self.assertEqual(r.status_code, 200, r.content)
        j = r.json()
        self.assertEqual((j["queued"], j["skippedNoPhone"], j["state"]), (3, 1, "ready"))
        c = DialerCampaign.objects.get(quick=True)
        self.assertEqual((c.mode, c.status, c.max_attempts, c.retry_on, c.amd), ("power", "running", 1, [], False))
        self.assertTrue(c.name.startswith("Morning"))
        self.assertEqual(list(c.agents.all()), [self.rep])
        due = D.due_leads(c, 10)
        self.assertEqual([x.lead_id for x in due], ["L3", "L1", "L2"])

    def test_progress_and_called_leads(self):
        self.start(leadIds=["L1", "L2", "L3"])
        c = DialerCampaign.objects.get(quick=True)
        c.queue.filter(lead_id="L1").update(status="done", last_disposition="Not interested")
        c.queue.filter(lead_id="L2").update(status="failed", last_result="no-answer")
        j = self.c.get("/api/dialer/agent").json()
        self.assertEqual(j["progress"], {"total": 3, "finished": 2})
        self.assertNotIn("doneLeads", j)
        j = self.c.get("/api/dialer/agent?done=1").json()
        self.assertEqual(j["doneLeads"], {"L1": "Not interested", "L2": "No answer"})

    def test_only_leads_they_can_see(self):
        other = User.objects.create_user("other", password="x", role="rep")
        Record.objects.create(collection="leads", rid="L9", owner=other, data={"name": "Theirs", "contacts": [{"phone": "+19025550199"}]})
        j = self.start(leadIds=["L9", "L1"]).json()
        self.assertEqual(j["queued"], 1)

    def test_viewer_and_no_provider(self):
        v = User.objects.create_user("v", password="x", role="viewer")
        self.c.force_authenticate(v)
        self.assertEqual(self.start(leadIds=["L1"]).status_code, 403)
        self.c.force_authenticate(self.rep)
        self.num.dialer = False
        self.num.save()
        r = self.start(leadIds=["L1"])
        self.assertEqual(r.status_code, 400)
        self.assertIn("caller ID", r.json()["detail"])
        self.p.enabled = False
        self.p.save()
        self.assertEqual(self.start(leadIds=["L1"]).status_code, 400)

    def test_from_calls_unique_numbers_newest_first(self):
        Call.objects.create(provider=self.p, user=self.rep, kind="manual", direction="out", to_number="+19025550140", lead_id="L1", lead_name="Lead L1")
        Call.objects.create(provider=self.p, user=self.rep, kind="manual", direction="in", from_number="+19025550177", contact_name="Walk-in")
        Call.objects.create(provider=self.p, user=self.rep, kind="manual", direction="out", to_number="+19025550140", lead_id="L1")
        j = self.start(calls={"mine": "1"}).json()
        self.assertEqual(j["queued"], 2)
        c = DialerCampaign.objects.get(quick=True)
        rows = list(c.queue.order_by("id").values_list("phone", "lead_id"))
        self.assertEqual(rows, [("+19025550140", "L1"), ("+19025550177", "")])

    def test_new_list_ends_the_old_one_and_signing_out_finishes_it(self):
        self.start(leadIds=["L1"])
        self.start(leadIds=["L2"])
        self.assertEqual(DialerCampaign.objects.filter(quick=True, status="running").count(), 1)
        self.assertEqual(AgentSession.objects.exclude(state="offline").count(), 1)
        self.c.post("/api/dialer/agent/state", {"action": "leave"}, format="json")
        self.assertFalse(DialerCampaign.objects.filter(quick=True, status="running").exists())

    def test_hidden_from_other_people(self):
        self.start(leadIds=["L1"])
        boss = User.objects.create_user("boss", password="x", role="admin")
        self.c.force_authenticate(boss)
        names = [c["name"] for c in self.c.get("/api/dialer/campaigns").json()["campaigns"]]
        self.assertFalse(any(n.startswith("Calling") for n in names))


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
