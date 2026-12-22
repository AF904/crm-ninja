"""Each lead's timeline summary (last call, last email, email opened, count) and the slimmer activity API."""
import io

from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import Record, User


def act(rid, lead, **data):
    return Record.objects.create(collection="activities", rid=rid, lead_id=lead, data={"leadId": lead, **data})


class SummaryTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("own", password="x", role=User.Role.OWNER)
        self.c = APIClient()
        self.c.force_authenticate(self.owner)
        Record.objects.create(collection="leads", rid="L1", data={"name": "Acme"})
        Record.objects.create(collection="leads", rid="L2", data={"name": "Beta"})

    def meta(self, rid):
        return Record.objects.get(collection="leads", rid=rid).meta

    def test_kept_current_on_save_and_delete(self):
        self.assertEqual(self.meta("L1"), {"call": 0, "email": 0, "open": 0, "n": 0})
        act("a1", "L1", type="call", at=1000)
        act("a2", "L1", type="call", at=3000)
        act("a3", "L1", type="email", at=2000, outcome="Sent", openedAt=2500)
        act("a4", "L1", type="email", at=9000, outcome="Received reply")  # a reply isn't an email we sent
        act("a5", "L1", type="note", at=9999, text="hi")
        self.assertEqual(self.meta("L1"), {"call": 3000, "email": 2000, "open": 2500, "n": 5})
        Record.objects.get(rid="a2").delete()
        self.assertEqual(self.meta("L1")["call"], 1000)
        self.assertEqual(self.meta("L2")["n"], 0)

    def test_queryset_delete_and_email_without_outcome(self):
        act("e1", "L1", type="email", at=4000)
        self.assertEqual(self.meta("L1")["email"], 4000)
        Record.objects.filter(collection="activities", lead_id="L1").delete()
        self.assertEqual(self.meta("L1"), {"call": 0, "email": 0, "open": 0, "n": 0})

    def test_moving_an_activity_updates_both_leads(self):
        a = act("m1", "L1", type="call", at=5000)
        a.lead_id = "L2"
        a.data = {**a.data, "leadId": "L2"}
        a.save()
        self.assertEqual((self.meta("L1")["call"], self.meta("L2")["call"]), (0, 5000))

    def test_lead_created_after_its_timeline(self):
        act("x1", "L3", type="call", at=7000)
        Record.objects.create(collection="leads", rid="L3", data={"name": "Late"})
        self.assertEqual(self.meta("L3")["call"], 7000)

    def test_summary_change_shows_in_next_sync(self):
        j = self.c.get("/api/leads/?sync=1").json()
        act("s1", "L1", type="call", at=6000)
        rows = {r["id"]: r["data"] for r in self.c.get("/api/leads/", {"since": j["cursor"]}).json()["rows"]}
        self.assertEqual(rows["L1"]["_t"]["call"], 6000)

    def test_page_cannot_store_the_summary(self):
        r = self.c.put("/api/leads/L1", {"data": {"name": "Acme 2", "_t": {"call": 1}}}, format="json")
        self.assertEqual(r.status_code, 200)
        rec = Record.objects.get(rid="L1")
        self.assertNotIn("_t", rec.data)
        self.assertEqual(rec.meta["call"], 0)

    def test_rebuild_command(self):
        act("r1", "L1", type="call", at=8000)
        Record.objects.filter(rid="L1").update(meta={})
        call_command("rebuild_lead_summaries", stdout=io.StringIO())
        self.assertEqual(self.meta("L1")["call"], 8000)


class ActivityApiTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("own", password="x", role=User.Role.OWNER)
        self.rep = User.objects.create_user("rep", password="x", role="rep")
        self.other = User.objects.create_user("rep2", password="x", role="rep")
        Record.objects.create(collection="leads", rid="L1", data={"name": "Mine", "owner": str(self.rep.pk)}, owner=self.rep)
        Record.objects.create(collection="leads", rid="L2", data={"name": "Theirs", "owner": str(self.other.pk)}, owner=self.other)
        act("a1", "L1", type="call", at=1000, text="Talked about Pricing", by="7")
        act("a2", "L2", type="note", at=5000, text="pricing secret")
        act("a3", "L1", type="note", at=9000, text="later")
        self.c = APIClient()
        self.c.force_authenticate(self.owner)

    def test_by_lead(self):
        j = self.c.get("/api/activities/", {"leads": "L1"}).json()
        self.assertEqual(sorted(r["id"] for r in j), ["a1", "a3"])

    def test_after_and_slim(self):
        j = self.c.get("/api/activities/", {"after": 4000, "slim": 1}).json()
        self.assertEqual(sorted(r["id"] for r in j), ["a2", "a3"])
        self.assertNotIn("text", j[0]["data"])
        self.assertIn("at", j[0]["data"])
        self.assertEqual(self.c.get("/api/activities/", {"after": "x"}).status_code, 400)

    def test_search_finds_leads_any_case(self):
        self.assertEqual(self.c.get("/api/activity-search", {"q": "PRICING"}).json()["leads"], ["L1", "L2"])
        self.assertEqual(self.c.get("/api/activity-search", {"q": ""}).json()["leads"], [])

    def test_search_and_timeline_respect_access(self):
        c = APIClient()
        c.force_authenticate(self.rep)
        self.assertEqual(c.get("/api/activity-search", {"q": "pricing"}).json()["leads"], ["L1"])
        self.assertEqual(c.get("/api/activities/", {"leads": "L2"}).json(), [])
