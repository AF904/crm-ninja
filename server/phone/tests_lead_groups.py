"""Several Lead Groups loaded into one dialer campaign, listed with their counts."""
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import Record, User
from phone.models import DialerCampaign, DialerLead


class LeadGroupTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser("boss", password="x")
        for i, n in enumerate(["A1", "A2", "B1", "AB"]):
            Record.objects.create(collection="leads", rid=n, owner=self.boss, data={"name": n, "contacts": [{"name": n, "phone": f"+190255501{i}0"}]})
        Record.objects.create(collection="leads", rid="NP", owner=self.boss, data={"name": "No phone", "contacts": [{"name": "X"}]})
        self.camp = DialerCampaign.objects.create(name="Tow", owner=self.boss)
        self.c = APIClient()
        self.c.force_authenticate(self.boss)

    def add(self, groups, replace=False):
        r = self.c.post(f"/api/dialer/campaigns/{self.camp.id}/leads", {"groups": groups, "replace": replace}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def detail(self):
        return self.c.get(f"/api/dialer/campaigns/{self.camp.id}").json()

    def test_two_groups_in_one_add(self):
        j = self.add([{"id": "g1", "name": "Scrape 4", "leadIds": ["A1", "A2", "AB", "NP"]},
                      {"id": "g2", "name": "Scrape 5", "leadIds": ["B1", "AB"]}])
        self.assertEqual((j["added"], j["noPhone"], j["already"]), (4, 1, 0))
        self.assertEqual(DialerLead.objects.get(lead_id="AB").source_group, "g1")  # first group wins, called once
        gs = {g["id"]: g for g in self.detail()["leadGroups"]}
        self.assertEqual([g["name"] for g in self.detail()["leadGroups"]], ["Scrape 4", "Scrape 5"])
        self.assertEqual((gs["g1"]["inQueue"], gs["g1"]["waiting"], gs["g2"]["inQueue"]), (3, 3, 1))

    def test_adding_later_keeps_earlier_groups(self):
        self.add([{"id": "g1", "name": "Scrape 4", "leadIds": ["A1"]}])
        j = self.add([{"id": "g2", "name": "Scrape 5", "leadIds": ["B1", "A1"]}])
        self.assertEqual((j["added"], j["already"]), (1, 1))
        self.assertEqual([g["id"] for g in j["leadGroups"]], ["g1", "g2"])
        listed = self.c.get("/api/dialer/campaigns").json()
        rows = listed if isinstance(listed, list) else listed.get("campaigns", [])
        self.assertEqual([g["name"] for g in rows[0]["leadGroups"]], ["Scrape 4", "Scrape 5"])

    def test_replace_and_clear_reset_the_list(self):
        self.add([{"id": "g1", "name": "Scrape 4", "leadIds": ["A1"]}])
        j = self.add([{"id": "g2", "name": "Scrape 5", "leadIds": ["B1"]}], replace=True)
        self.assertEqual([g["id"] for g in j["leadGroups"]], ["g2"])
        self.c.post(f"/api/dialer/campaigns/{self.camp.id}/action", {"action": "clear"}, format="json")
        self.assertEqual(self.detail()["leadGroups"], [])

    def test_remove_one_group(self):
        self.add([{"id": "g1", "name": "Scrape 4", "leadIds": ["A1", "A2"]}, {"id": "g2", "name": "Scrape 5", "leadIds": ["B1"]}])
        DialerLead.objects.filter(lead_id="A2").update(status="connected")  # on a call: stays
        r = self.c.post(f"/api/dialer/campaigns/{self.camp.id}/action", {"action": "removegroup", "group": "g1"}, format="json").json()
        self.assertEqual(r["removed"], 1)
        self.assertEqual(sorted(DialerLead.objects.values_list("lead_id", flat=True)), ["A2", "B1"])
        self.assertEqual([g["id"] for g in r["leadGroups"]], ["g2"])

    def test_removing_a_group_keeps_call_history(self):
        from phone.models import Call
        self.add([{"id": "g1", "name": "Scrape 4", "leadIds": ["A1", "A2"]}])
        dl = DialerLead.objects.get(lead_id="A1")
        dl.status = "done"
        dl.save()
        call = Call.objects.create(campaign=self.camp, dialer_lead=dl, lead_id="A1", direction="out")
        r = self.c.post(f"/api/dialer/campaigns/{self.camp.id}/action", {"action": "removegroup", "group": "g1"}, format="json").json()
        self.assertEqual(r["removed"], 2)
        self.assertEqual(r["leadGroups"], [])
        call.refresh_from_db()
        self.assertEqual((call.lead_id, call.dialer_lead_id), ("A1", None))

    def test_old_single_list_body_still_works(self):
        r = self.c.post(f"/api/dialer/campaigns/{self.camp.id}/leads", {"leadIds": ["A1", "B1"]}, format="json").json()
        self.assertEqual(r["added"], 2)
        self.assertEqual([g["name"] for g in r["leadGroups"]], ["Picked on the Leads page"])
