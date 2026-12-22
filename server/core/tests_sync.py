"""The sync API the page uses: the JSON Postgres writes must match the slow path, and deleted records are reported."""
from django.test import TestCase
from rest_framework.test import APIClient

from core import access
from core.models import Gone, Record, User


class SyncTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("own", password="x", role=User.Role.OWNER)
        self.rep = User.objects.create_user("rep", password="x", role=User.Role.REP)
        self.c = APIClient()
        self.c.force_authenticate(self.owner)
        Record.objects.create(collection="leads", rid="L1", owner=self.rep,
                              data={"name": "Acme \"Fuel\" é", "value": 1.5, "custom": {"secret": "s", "ok": 1},
                                    "contacts": [{"name": "Bo", "custom": {"cs": "x"}}]})
        Record.objects.create(collection="leads", rid="L2", data={"name": "Beta"})
        Record.objects.create(collection="tasks", rid="T1", lead_id="L1", data={"text": "call", "leadId": "L1"})

    def rows(self, client, url):
        j = client.get(url).json()
        return {r["id"]: r["data"] for r in (j["rows"] if isinstance(j, dict) else j)}, j

    def test_full_sync_shape(self):
        rows, j = self.rows(self.c, "/api/leads/?sync=1")
        self.assertEqual((j["count"], j["full"], j["gone"]), (2, True, []))
        self.assertEqual(rows["L1"]["name"], "Acme \"Fuel\" é")
        self.assertEqual(rows["L1"]["value"], 1.5)
        self.assertEqual(rows["L1"]["custom"], {"secret": "s", "ok": 1})
        self.assertEqual(rows["L1"]["_t"], {"call": 0, "email": 0, "open": 0, "n": 0})
        plain, _ = self.rows(self.c, "/api/leads/")
        self.assertEqual(plain, rows)
        tasks, _ = self.rows(self.c, "/api/tasks/?sync=1")
        self.assertEqual(tasks, {"T1": {"text": "call", "leadId": "L1"}})

    def test_empty_lead_and_odd_text(self):
        Record.objects.create(collection="leads", rid="E", data={})
        Record.objects.create(collection="leads", rid='Q"1', data={"name": "50% off, 'quoted' {x}", "n": None})
        rows, j = self.rows(self.c, "/api/leads/?sync=1")
        self.assertEqual(rows["E"], {"_t": {"call": 0, "email": 0, "open": 0, "n": 0}})
        self.assertEqual(rows['Q"1']["name"], "50% off, 'quoted' {x}")
        self.assertIsNone(rows['Q"1']["n"])
        Record.objects.filter(rid="E").update(meta={})
        rows, _ = self.rows(self.c, "/api/leads/?sync=1")
        self.assertEqual(rows["E"], {})

    def test_nothing_to_send(self):
        Record.objects.filter(collection="tasks").delete()
        rows, j = self.rows(self.c, "/api/tasks/?sync=1")
        self.assertEqual((rows, j["count"]), ({}, 0))
        self.assertEqual(self.c.get("/api/tasks/").json(), [])

    def test_rep_sees_only_their_leads(self):
        rc = APIClient()
        rc.force_authenticate(self.rep)
        rows, j = self.rows(rc, "/api/leads/?sync=1")
        self.assertEqual(set(rows), {"L1"} | ({"L2"} if access.settings_row().reps_see_unassigned else set()))
        self.assertEqual(j["count"], len(rows))

    def test_hidden_fields_still_hidden(self):
        cfg = access.settings_row()
        cfg.data = {**(cfg.data or {}), "fields": [{"k": "secret", "view": "admin"}], "contactFields": [{"k": "cs", "view": "admin"}]}
        cfg.save()
        rc = APIClient()
        rc.force_authenticate(self.rep)
        rows, _ = self.rows(rc, "/api/leads/?sync=1")
        self.assertEqual(rows["L1"]["custom"], {"ok": 1})
        self.assertEqual(rows["L1"]["contacts"][0]["custom"], {})
        self.assertIn("_t", rows["L1"])
        own, _ = self.rows(self.c, "/api/leads/?sync=1")
        self.assertEqual(own["L1"]["custom"]["secret"], "s")

    def test_deleted_records_are_listed(self):
        j = self.c.get("/api/leads/?sync=1").json()
        self.assertEqual(self.c.delete("/api/leads/L2").status_code, 200)
        n = self.c.get("/api/leads/", {"since": j["cursor"]}).json()
        self.assertEqual((n["gone"], n["count"]), (["L2"], 1))
        self.assertTrue(Gone.objects.filter(collection="leads", rid="L2").exists())

    def test_deleted_then_made_again_is_not_gone(self):
        j = self.c.get("/api/leads/?sync=1").json()
        Record.objects.get(rid="L2").delete()
        Record.objects.create(collection="leads", rid="L2", data={"name": "Beta again"})
        n = self.c.get("/api/leads/", {"since": j["cursor"]}).json()
        self.assertEqual(n["gone"], [])
        self.assertIn("L2", {r["id"] for r in n["rows"]})
