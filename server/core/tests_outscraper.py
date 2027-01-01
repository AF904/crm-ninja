"""Outscraper lead finder (core/outscraper.py): only new, unique websites are looked up (paid for), and the leads and
Lead Groups come out right. Outscraper itself is never called: _req is replaced with canned answers."""
from unittest import mock

from django.test import TestCase
from rest_framework.test import APIClient

from core import outscraper as OS
from core.models import Config, Record, User


def place(name, site="", phone="", pid="", status="OPERATIONAL"):
    return {"name": name, "site": site, "phone": phone, "place_id": pid or name, "full_address": f"1 Main St, Town, CA",
            "street": "1 Main St", "city": "Town", "us_state": "California", "postal_code": "90001",
            "category": "Gas station", "business_status": status, "query": "gas station, Town, CA"}


PLACES = [
    place("Joe's Fuel", "https://www.joesfuel.com/", "(619) 555-0101"),
    place("Joe's Fuel 2", "http://joesfuel.com/about", "(619) 555-0102"),        # same site: one lookup for both
    place("Exxon 1", "https://www.exxon.com/en/station/1", "(619) 555-0103"),     # brand list
    place("Valley Gas", "https://valleygas.net", "(619) 555-0104"),
    place("Quick Stop A", "https://bigchainco.com/a", "(619) 555-0105"),          # shared by 3 places in this search
    place("Quick Stop B", "https://bigchainco.com/b", "(619) 555-0106"),
    place("Quick Stop C", "https://bigchainco.com/c", "(619) 555-0107"),
    place("Known Site", "https://knownsite.com", "(619) 555-0108"),               # a lead already has this website
    place("Already Lead", "https://newsite.com", "+1 619-555-0199"),              # same phone as a lead
    place("No Site Gas", "", "(619) 555-0109"),
    place("Closed Gas", "https://closedgas.com", "(619) 555-0110", status="CLOSED_PERMANENTLY"),
    place("Fb Gas", "https://www.facebook.com/fbgas", "(619) 555-0111"),          # platform
]

CONTACTS = [
    {"query": "joesfuel.com", "emails": [{"value": "joe@joesfuel.com"}, {"value": "info@joesfuel.com"}],
     "contacts": [{"full_name": "Joe Smith", "title": "Owner", "emails": [{"value": "joe@joesfuel.com"}]}]},
    {"query": "valleygas.net", "emails": [{"value": "Owner@ValleyGas.net"}, {"value": "logo@2x.png"}]},
]


class FakeOutscraper:
    def __init__(self):
        self.calls = []

    def __call__(self, key, method, path, params=None, body=None):
        self.calls.append((method, path, params, body))
        if path == "/requests" and key == "bad":
            raise OS.OutscraperError("Outscraper didn't accept that API key.")
        if path == "/requests":
            return {"data": []}
        if path == "/google-maps-search":
            return {"id": "search1", "status": "Pending"}
        if path == "/leads-and-contacts":
            return {"id": "contacts1", "status": "Pending"}
        if path == "/requests/search1":
            return {"id": "search1", "status": "Success", "data": [PLACES]}
        if path == "/requests/contacts1":
            return {"id": "contacts1", "status": "Success", "data": [[c] for c in CONTACTS]}
        raise AssertionError(path)


class HelpersTests(TestCase):
    def test_domain_of(self):
        self.assertEqual(OS.domain_of("https://www.JoesFuel.com/about?x=1"), "joesfuel.com")
        self.assertEqual(OS.domain_of("joesfuel.com"), "joesfuel.com")
        self.assertEqual(OS.domain_of("http://joes.wixsite.com/fuel"), "joes.wixsite.com")
        self.assertEqual(OS.domain_of(""), "")
        self.assertEqual(OS.domain_of("not a site"), "")

    def test_is_chain(self):
        self.assertTrue(OS.is_chain("exxon.com", ["exxon.com"]))
        self.assertTrue(OS.is_chain("stations.exxon.com", ["exxon.com"]))
        self.assertFalse(OS.is_chain("myexxon.com", ["exxon.com"]))

    def test_website_field_names(self):
        self.assertEqual(OS.slim_place({"name": "A", "website": "https://a.com"})["site"], "https://a.com")
        self.assertEqual(OS.slim_place({"name": "A", "site": "https://a.com", "website": ""})["site"], "https://a.com")
        self.assertEqual(OS.slim_place({"name": "A", "website": "https://maps.google.com/?cid=1"})["site"], "")

    def test_contacts_from_shapes(self):
        cs = OS.contacts_from(CONTACTS[0])
        self.assertEqual(cs[0], {"name": "Joe Smith", "title": "Owner", "email": "joe@joesfuel.com"})
        self.assertEqual([c["email"] for c in cs], ["joe@joesfuel.com", "info@joesfuel.com"])
        self.assertEqual([c["email"] for c in OS.contacts_from(CONTACTS[1])], ["owner@valleygas.net"])  # no image names
        self.assertEqual([c["email"] for c in OS.contacts_from({"query": "x.com", "email_1": "a@x.com", "email_2": "b@x.com"})],
                         ["a@x.com", "b@x.com"])


class FlowBase(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("boss", password="x", role="admin")
        self.c = APIClient()
        self.c.force_authenticate(self.admin)
        Record.objects.create(collection="leads", rid="old1", data={"name": "Old", "url": "https://knownsite.com",
                              "contacts": [{"email": "sam@oldco.com", "phone": "619-555-0199"}]})
        self.fake = FakeOutscraper()
        p1 = mock.patch.object(OS, "_req", self.fake)
        p2 = mock.patch.object(OS, "_thread", side_effect=lambda fn, *a: fn(*a))  # run the steps right away
        p1.start(), p2.start()
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)

    def save_key(self):
        r = self.c.post("/api/admin/outscraper/key", {"key": "os_secret9876"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["hint"], "9876")
        self.assertNotIn("os_secret9876", str(Config.objects.get(key="outscraperkey").data))



class FlowTests(FlowBase):
    def test_search_review_enrich_import(self):
        self.save_key()
        r = self.c.post("/api/admin/outscraper/job", {"action": "search", "queries": ["gas station, Town, CA"],
                                                       "limit": 100, "name": "Gas CA"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["state"], "review")
        s = r.data["summary"]
        self.assertEqual((s["places"], s["new"], s["chain"], s["crm"], s["dupe"], s["nosite"], s["closed"]),
                         (12, 3, 5, 1, 1, 1, 1))
        self.assertEqual(s["domains"], 2)  # joesfuel.com once, valleygas.net
        self.assertEqual({x["domain"] for x in s["shared"]}, {"exxon.com", "bigchainco.com", "facebook.com"})
        self.assertNotIn("places", r.data)
        # nothing has been paid for beyond the search
        self.assertFalse(any(c[1] == "/leads-and-contacts" for c in self.fake.calls))

        r = self.c.post("/api/admin/outscraper/job", {"action": "enrich", "with_no_email": True}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["state"], "done", r.data)
        looked = [c for c in self.fake.calls if c[1] == "/leads-and-contacts"]
        self.assertEqual(len(looked), 1)
        self.assertEqual(sorted(looked[0][2]["query"]), ["joesfuel.com", "valleygas.net"])

        leads = {x.data["name"]: x.data for x in Record.objects.filter(collection="leads").exclude(rid="old1")}
        self.assertNotIn("Already Lead", leads)
        self.assertNotIn("Closed Gas", leads)
        self.assertEqual(len(leads), 10)
        joe = leads["Joe's Fuel"]
        self.assertEqual(joe["contacts"][0]["email"], "joe@joesfuel.com")
        self.assertEqual(joe["contacts"][0]["name"], "Joe Smith")
        self.assertEqual(joe["contacts"][0]["otherEmails"], ["info@joesfuel.com"])
        self.assertEqual(joe["contacts"][0]["phone"], "(619) 555-0101")
        self.assertEqual(leads["Joe's Fuel 2"]["contacts"][0]["email"], "joe@joesfuel.com")  # shared site, shared email
        self.assertEqual(leads["Exxon 1"]["contacts"][0]["email"], "")
        self.assertIn("Outscraper", joe["tags"])
        self.assertEqual(joe["custom"], {"close_group": "Gas CA"})  # the Group field is the search name
        from core import access
        self.assertIn("close_group", [f["k"] for f in access.settings_row().data["fields"]])
        self.assertEqual(joe["state"], "California")

        res = r.data["result"]
        self.assertEqual(res["leads"], 10)
        self.assertEqual(res["unique"], 2)  # Joe's Fuel (not its twin) and Valley Gas
        groups = {g.data["name"]: g.data for g in Record.objects.filter(collection="views")}
        uniq = [v for k, v in groups.items() if k.endswith("(unique emails)")][0]
        names = {Record.objects.get(collection="leads", rid=i).data["name"] for i in uniq["filter"]["ids"].split(",")}
        self.assertEqual(names, {"Joe's Fuel", "Valley Gas"})
        hist = self.c.get("/api/admin/outscraper/settings").data["history"]
        self.assertEqual(hist[0]["leads"], 10)

    def test_overrides_and_cap(self):
        self.save_key()
        self.c.post("/api/admin/outscraper/job", {"action": "search", "queries": ["gas station, Town, CA"]}, format="json")
        r = self.c.post("/api/admin/outscraper/job", {"action": "review", "overrides": ["bigchainco.com"]}, format="json")
        self.assertEqual(r.data["summary"]["domains"], 3)
        self.assertIn("bigchainco.com", {x["domain"] for x in r.data["summary"]["shared"]})  # still listed, to untick
        r = self.c.post("/api/admin/outscraper/job", {"action": "enrich", "max_domains": 1, "with_no_email": False}, format="json")
        looked = [c for c in self.fake.calls if c[1] == "/leads-and-contacts"]
        self.assertEqual(len(looked[0][2]["query"]), 1)
        # without "places with no email", only leads that got an email are added
        self.assertTrue(all(x.data["contacts"][0]["email"] for x in Record.objects.filter(collection="leads").exclude(rid="old1")))

    def test_chain_list_setting(self):
        r = self.c.post("/api/admin/outscraper/settings", {"chains": ["https://www.valleygas.net/", "exxon.com"]}, format="json")
        self.assertEqual(r.data["chains"], ["exxon.com", "valleygas.net"])
        r = self.c.post("/api/admin/outscraper/settings", {"chains_reset": True}, format="json")
        self.assertEqual(r.data["chains"], OS.DEFAULT_CHAINS)

    def test_needs_key_and_bad_key_not_saved(self):
        r = self.c.post("/api/admin/outscraper/job", {"action": "search", "queries": ["x"]}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.c.post("/api/admin/outscraper/key", {"key": "bad"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Config.objects.filter(key="outscraperkey").exists())

    def test_reps_cannot_use(self):
        rep = User.objects.create_user("rep", password="x", role="rep")
        c = APIClient()
        c.force_authenticate(rep)
        for path in ("key", "settings", "job"):
            self.assertEqual(c.get("/api/admin/outscraper/" + path).status_code, 403)


class RefetchTests(FlowBase):
    def test_refetch_reads_the_same_search_again(self):
        self.save_key()
        self.c.post("/api/admin/outscraper/job", {"action": "search", "queries": ["gas stations, Town, CA"]}, format="json")
        sent = [c for c in self.fake.calls if c[1] == "/google-maps-search"]
        self.assertEqual(len(sent), 1)
        body = sent[0][3]
        self.assertEqual((body["skipPlaces"], body["async"], body["dropDuplicates"], body["enrichment"]), (0, True, False, ""))
        self.assertIn("results per search: [12]", OS.job()["log"][-1])
        r = self.c.post("/api/admin/outscraper/job", {"action": "refetch"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["state"], "review")
        self.assertEqual(r.data["summary"]["places"], 12)
        # read again from the same request: no second search
        self.assertEqual(len([c for c in self.fake.calls if c[1] == "/google-maps-search"]), 1)

    def test_refetch_refuses_old_search(self):
        from datetime import timedelta
        from django.utils import timezone
        self.save_key()
        self.c.post("/api/admin/outscraper/job", {"action": "search", "queries": ["gas stations, Town, CA"]}, format="json")
        OS.update(searched_at=(timezone.now() - timedelta(hours=3)).isoformat())
        r = self.c.post("/api/admin/outscraper/job", {"action": "refetch"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("2 hours", r.data["detail"])


class StopTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("boss", password="x", role="admin")
        self.c = APIClient()
        self.c.force_authenticate(self.admin)

    def test_stop_flag_ends_the_wait(self):
        OS.save_job({"state": "searching", "search_id": "s9", "stop": True})
        with mock.patch.object(OS, "_req", return_value={"status": "Pending"}), mock.patch.object(OS.time, "sleep"):
            with self.assertRaises(OS.OutscraperError):
                OS.poll("k", "s9")

    def test_stop_a_search_that_is_not_running_any_more(self):
        from datetime import timedelta
        from django.utils import timezone
        OS.save_job({"state": "searching", "search_id": "s9"})
        d = OS.job()
        d["updated"] = (timezone.now() - timedelta(seconds=45)).isoformat()  # silent longer than a live step
        Config.objects.filter(key="outscraperjob").update(data=d)
        r = self.c.post("/api/admin/outscraper/job", {"action": "stop"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["state"], "error")
        # then it can be discarded
        self.assertEqual(self.c.post("/api/admin/outscraper/job", {"action": "discard"}, format="json").status_code, 200)

    def test_stop_a_running_search_sets_the_flag(self):
        OS.save_job({"state": "searching", "search_id": "s9"})
        r = self.c.post("/api/admin/outscraper/job", {"action": "stop"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(OS.job()["stop"])

    def test_stop_flag_does_not_look_like_progress(self):
        OS.save_job({"state": "searching", "search_id": "s9"})
        before = OS.job()["updated"]
        self.c.post("/api/admin/outscraper/job", {"action": "stop"}, format="json")
        self.assertEqual(OS.job()["updated"], before)


class GroupEmailTests(FlowBase):
    def lead(self, rid, name, url="", email="", phone=""):
        Record.objects.create(collection="leads", rid=rid, data={"name": name, "url": url, "tags": ["Outscraper", "Macon"],
                              "contacts": [{"name": "", "email": email, "phone": phone}]})

    def test_find_emails_for_a_lead_group(self):
        self.save_key()
        self.lead("g1", "Joe's Fuel", "https://joesfuel.com")
        self.lead("g2", "Joe's Fuel 2", "http://www.joesfuel.com/x")      # same website: one lookup
        self.lead("g3", "Valley Gas", "https://valleygas.net")
        self.lead("g4", "Has One", "https://hasone.com", email="me@hasone.com")
        self.lead("g5", "No Site")
        self.lead("g6", "Exxon 1", "https://exxon.com")
        self.lead("g7", "Known", "https://oldco.com")                        # sam@oldco.com is already in the CRM
        Record.objects.create(collection="views", rid="v1", data={"name": "Macon", "filter": {
            "q": "", "ids": "g1,g2,g3,g4,g5,g6,g7", "mode": "and", "rules": []}})
        r = self.c.post("/api/admin/outscraper/job", {"action": "group", "view_id": "v1"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        s = r.data["summary"]
        self.assertEqual((s["leads"], s["new"], s["has"], s["nosite"], s["chain"], s["crm"], s["domains"]), (7, 3, 1, 1, 1, 1, 2))
        self.assertFalse(any(c[1] == "/leads-and-contacts" for c in self.fake.calls))  # nothing paid yet
        r = self.c.post("/api/admin/outscraper/job", {"action": "enrich"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["state"], "done", r.data)
        self.assertEqual(r.data["result"]["updated"], 3)
        self.assertEqual(r.data["result"]["unique"], 2)  # the two Joe's Fuel leads share one email
        g1 = Record.objects.get(rid="g1").data
        self.assertEqual(g1["contacts"][0]["email"], "joe@joesfuel.com")
        self.assertEqual(g1["contacts"][0]["otherEmails"], ["info@joesfuel.com"])
        self.assertEqual(Record.objects.get(rid="g3").data["contacts"][0]["email"], "owner@valleygas.net")
        self.assertEqual(Record.objects.get(rid="g4").data["contacts"][0]["email"], "me@hasone.com")  # untouched
        self.assertEqual(Record.objects.filter(collection="leads").count(), 8)  # no leads added
        self.assertTrue(Record.objects.filter(collection="views", data__name__startswith="Macon (emails found").exists())

    def test_reread_fills_websites_on_added_leads(self):
        self.save_key()
        r = self.c.post("/api/admin/outscraper/job", {"action": "search", "queries": ["gas station, Town, CA"],
                                                       "limit": 100, "name": "Gas CA"}, format="json")
        joe = next(p for p in OS.job()["places"] if p["name"] == "Joe's Fuel")
        # a lead this search added earlier, before the website was read
        Record.objects.create(collection="leads", rid="early", data={"name": "Joe's Fuel", "url": "", "placeId": joe["place_id"],
                              "tags": ["Outscraper", "Gas CA"], "contacts": [{"email": "", "phone": joe["phone"]}]})
        OS.update(state="done")
        r = self.c.post("/api/admin/outscraper/job", {"action": "refetch"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        d = Record.objects.get(rid="early").data
        self.assertIn("joesfuel.com", d["url"])
        self.assertEqual(d["custom"], {"close_group": "Gas CA"})


class CostAndIntoTests(FlowBase):
    def test_tier_cost(self):
        self.assertEqual(OS.tier_cost(0, 500), 0)
        self.assertAlmostEqual(OS.tier_cost(0, 1000), 1.5)       # 500 free, 500 at $3 per 1,000
        self.assertAlmostEqual(OS.tier_cost(400, 200), 0.3)      # 100 free, 100 paid
        self.assertAlmostEqual(OS.tier_cost(99_500, 1000), 2.0)  # 500 at $3, 500 at $1

    def test_costs_over_30_days(self):
        from django.utils import timezone
        from datetime import timedelta
        now = timezone.now()
        OS.save_settings(history=[
            {"name": "B", "at": now.isoformat(), "places": 400, "domains": 0},
            {"name": "G", "kind": "group", "at": (now - timedelta(days=1)).isoformat(), "places": 117, "domains": 10},
            {"name": "A", "at": (now - timedelta(days=2)).isoformat(), "places": 300, "domains": 0},
            {"name": "Old", "at": (now - timedelta(days=40)).isoformat(), "places": 5000, "domains": 0},
        ])
        c = OS.costs()
        self.assertEqual(c["last30"]["places"], 700)   # the group lookup's leads aren't Google Maps places
        self.assertEqual(c["by_at"][now.isoformat()]["search_cost"], 0.6)  # 200 of the 400 past the free 500
        self.assertEqual(c["last30"]["cost"], 0.6)
        self.assertEqual(c["last30"]["free_places_left"], 0)

    def test_add_the_leads_to_an_existing_group(self):
        self.save_key()
        Record.objects.create(collection="views", rid="mine", data={"name": "Gas CA first", "filter": {
            "q": "", "ids": "old1", "mode": "and", "rules": []}})
        Record.objects.create(collection="views", rid="mineu", data={"name": "Gas CA first (unique emails)", "filter": {
            "q": "", "ids": "", "mode": "and", "rules": []}})
        r = self.c.get("/api/admin/outscraper/settings")
        self.assertIn("mine", [g["id"] for g in r.data["groups"]])
        self.c.post("/api/admin/outscraper/job", {"action": "search", "queries": ["gas station, Town, CA"],
                                                   "limit": 100, "name": "Gas CA"}, format="json")
        r = self.c.post("/api/admin/outscraper/job", {"action": "enrich", "with_no_email": True, "into": "mine"}, format="json")
        self.assertEqual(r.data["state"], "done", r.data)
        ids = Record.objects.get(rid="mine").data["filter"]["ids"].split(",")
        self.assertEqual(ids[0], "old1")
        self.assertEqual(len(ids), 1 + r.data["result"]["leads"])
        self.assertTrue(Record.objects.get(rid="mineu").data["filter"]["ids"])
        self.assertFalse(Record.objects.filter(collection="views", data__name__startswith="Gas CA Outscraper").exists())
