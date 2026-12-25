"""Round 1: lead Status, Import from Close (helpers), text templates, email attachments."""
import os
import tempfile
import urllib.parse
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core import closeimport as CI
from core.models import Record, User


class CloseHelpersTests(TestCase):
    STATUSES = {"stat_a": "Interested", "stat_b": "Call Back"}

    def q(self, *conds):
        return {"type": "and", "queries": [{"type": "object_type", "object_type": "lead"}, *conds]}

    def status_cond(self, *ids, negate=False):
        c = {"type": "field_condition", "field": {"type": "regular_field", "object_type": "lead", "field_name": "status_id"},
             "condition": {"type": "reference", "reference_type": "status.lead", "object_ids": list(ids)}}
        if negate:
            c["negate"] = True
        return c

    GROUP = "cf_group"
    DEFS = {"cf_group": {"id": "cf_group", "name": "Group", "type": "text"},
            "cf_trucks": {"id": "cf_trucks", "name": "# Trucks in Fleet", "type": "number"}}

    def cf_text(self, text, mode="beginning_of_words", negate=False):
        c = {"type": "field_condition", "field": {"type": "custom_field", "custom_field_id": self.GROUP},
             "condition": {"type": "text", "mode": mode, "value": text}}
        if negate:
            c["negate"] = True
        return c

    def conv(self, query):
        return CI.close_filter(query, self.STATUSES, self.DEFS)

    def test_statuses_are_live(self):
        self.assertEqual(self.conv(self.q(self.status_cond("stat_a")))["rules"], [{"f": "status", "op": "any", "v": ["Interested"]}])
        self.assertEqual(self.conv(self.q(self.status_cond("stat_a", "stat_b")))["rules"],
                         [{"f": "status", "op": "any", "v": ["Interested", "Call Back"]}])
        self.assertEqual(self.conv(self.q(self.status_cond("stat_a", negate=True)))["rules"], [{"f": "status", "op": "none", "v": ["Interested"]}])

    def test_group_field_and_not(self):
        f = self.conv(self.q(self.cf_text("wsaa 2026 attendee"), self.cf_text("do not send", negate=True)))
        self.assertEqual(f["mode"], "and")
        self.assertEqual(f["ids"], "")
        self.assertEqual(f["rules"], [{"f": "c:close_group", "op": "bw", "v": "wsaa 2026 attendee"},
                                      {"f": "c:close_group", "op": "nbw", "v": "do not send"}])

    def test_or_and_negated_group(self):
        either = {"type": "or", "queries": [self.cf_text("tow"), self.status_cond("stat_b")]}
        self.assertEqual(self.conv(self.q(either))["mode"], "or")
        neither = {"type": "and", "negate": True, "queries": [self.cf_text("tow"), self.status_cond("stat_b")]}
        f = self.conv(self.q(neither))
        self.assertEqual(f["mode"], "or")
        self.assertEqual(f["rules"], [{"f": "c:close_group", "op": "nbw", "v": "tow"}, {"f": "status", "op": "none", "v": ["Call Back"]}])

    def test_email_opens_and_dates(self):
        opens = {"type": "field_condition", "field": {"type": "regular_field", "object_type": "lead", "field_name": "num_email_opens"},
                 "condition": {"type": "number_range", "gt": 0}}
        year = {"type": "field_condition", "field": {"type": "regular_field", "object_type": "lead", "field_name": "last_outgoing_email_date"},
                "condition": {"type": "moment_range",
                              "on_or_after": {"type": "start_end_of_predefined_relative_period", "range": "this-year", "which": "start"},
                              "before": {"type": "start_end_of_predefined_relative_period", "range": "this-year", "which": "end"}}}
        last30 = {"type": "field_condition", "field": {"type": "regular_field", "object_type": "lead", "field_name": "last_call_created"},
                  "condition": {"type": "moment_range", "on_or_after": {"type": "offset", "direction": "past", "offset": {"days": 30}}}}
        fixed = {"type": "field_condition", "field": {"type": "regular_field", "object_type": "lead", "field_name": "date_created"},
                 "condition": {"type": "moment_range", "on_or_after": {"type": "fixed_local_date", "value": "2025-01-01", "which": "start"},
                               "before": {"type": "fixed_local_date", "value": "2025-02-01", "which": "start"}}}
        self.assertEqual(self.conv(self.q(opens, year, last30, fixed))["rules"], [
            {"f": "emailOpened", "op": "nempty"},
            {"f": "lastEmail", "op": "period", "v": "this-year"},
            {"f": "lastCall", "op": "last", "v": "30"},
            {"f": "createdAt", "op": "between", "v": "2025-01-01", "v2": "2025-01-31"}])

    def test_name_and_number(self):
        name = {"type": "field_condition", "field": {"type": "regular_field", "object_type": "lead", "field_name": "name"},
                "condition": {"type": "text", "mode": "full_words", "value": "fuel"}}
        trucks = {"type": "field_condition", "field": {"type": "custom_field", "custom_field_id": "cf_trucks"},
                  "condition": {"type": "number_range", "gte": 5, "lt": 20}}
        self.assertEqual(self.conv(self.q(name, trucks))["rules"], [
            {"f": "name", "op": "fw", "v": "fuel"},
            {"g": 1, "mode": "and", "rules": [{"f": "c:close_num_trucks_in_fleet", "op": "gte", "v": "5"},
                                               {"f": "c:close_num_trucks_in_fleet", "op": "lt", "v": "20"}]}])

    def test_unsupported_parts_stay_fixed(self):
        related = {"type": "has_related", "related_object_type": "activity.created", "related_query": {}}
        for q in [self.q(related), self.q(self.status_cond("stat_x")), self.q({"type": "text", "mode": "phrase", "value": "tow"}),
                  self.q(), None]:
            with self.assertRaises(CI.Unsupported):
                self.conv(q)

    def test_lead_from_close(self):
        L = {"id": "lead_1", "display_name": "Acme Towing", "status_label": "Interested", "description": "big fleet",
             "url": "https://acme.test", "date_created": "2025-01-02T03:04:05.000000+00:00",
             "addresses": [{"address_1": "1 Main", "city": "Tampa", "state": "FL", "zipcode": "33601"}],
             "contacts": [{"name": "Jo Smith", "title": "Owner", "phones": [{"phone": "+18135550100"}, {"phone": "+18135550101"}],
                           "emails": [{"email": "jo@acme.test"}], "urls": []}],
             "custom": {"# Trucks in Fleet": 12, "Industry": "Towing", "Empty": ""}}
        d = CI.lead_from_close(L)
        self.assertEqual(d["status"], "Interested")
        self.assertEqual(d["closeId"], "lead_1")
        self.assertEqual(d["contacts"][0]["phone"], "+18135550100")
        self.assertEqual(d["contacts"][0]["otherPhones"], ["+18135550101"])
        self.assertEqual(d["address"], "1 Main, Tampa, FL 33601")
        self.assertEqual((d["street"], d["city"], d["state"], d["zip"]), ("1 Main", "Tampa", "FL", "33601"))
        self.assertEqual(d["custom"], {"close_num_trucks_in_fleet": 12, "close_industry": "Towing"})


class ClosePhoneTests(TestCase):
    """Every number on a Close contact comes over, with its label, and re-importing fills in what's missing."""
    CLOSE = {"id": "lead_9", "display_name": "Rio Linda Gas", "contacts": [
        {"name": "Bailey", "phones": [{"phone": "+19169915421", "type": "office"}, {"phone": "+14088050108", "type": "mobile"}],
         "emails": [{"email": "rl@gas.test"}]},
        {"name": "Night Manager", "phones": [{"phone": "+19165550000", "type": "mobile"}], "emails": []}]}

    def test_all_numbers_and_labels(self):
        c = CI.lead_from_close(self.CLOSE)["contacts"][0]
        self.assertEqual([c["phone"]] + c["otherPhones"], ["+19169915421", "+14088050108"])
        self.assertEqual(c["phoneTypes"], {"+19169915421": "office", "+14088050108": "mobile"})

    def test_merge_adds_missing_without_removing(self):
        d = {"contacts": [{"name": "bailey", "phone": "+1 916-991-5421", "otherPhones": [], "email": "rl@gas.test", "notes": "keep me"},
                          {"name": "Someone we added", "phone": "+15555550123"}]}
        self.assertTrue(CI.merge_contacts(d, self.CLOSE))
        b, extra, night = d["contacts"]
        self.assertEqual(b["phone"], "+1 916-991-5421")            # what's there stays as typed
        self.assertEqual(b["otherPhones"], ["+14088050108"])       # the missing mobile is added
        self.assertEqual(b["notes"], "keep me")
        self.assertEqual(b["phoneTypes"]["+14088050108"], "mobile")
        self.assertEqual(extra["name"], "Someone we added")
        self.assertEqual(night["phone"], "+19165550000")           # a missing contact is added
        self.assertFalse(CI.merge_contacts(d, self.CLOSE))         # nothing more to do the second time


class CloseCustomFieldTests(TestCase):
    """Close's lead custom fields become Settings fields, and their values reach leads imported before."""
    DEFS = {"cf_g": {"id": "cf_g", "name": "Group", "type": "text"},
            "cf_i": {"id": "cf_i", "name": "Industry", "type": "choices", "choices": ["Finance", "Media"]},
            "cf_d": {"id": "cf_d", "name": "Signed", "type": "date"}}

    def test_values_from_both_key_styles(self):
        L = {"id": "lead_1", "custom": {"Group": "Gas Stations"}, "custom.cf_i": "Media", "custom.cf_d": "2025-03-04T00:00:00",
             "custom.cf_unknown": "x"}
        self.assertEqual(CI.custom_values(L, self.DEFS),
                         {"close_group": "Gas Stations", "close_industry": "Media", "close_signed": "2025-03-04"})

    def test_fill_never_overwrites(self):
        d = {"custom": {"close_group": "Typed here", "close_status": "Interested"}}
        self.assertTrue(CI.fill_custom(d, {"custom.cf_g": "From Close", "custom.cf_i": "Finance"}, self.DEFS))
        self.assertEqual(d["custom"], {"close_group": "Typed here", "close_status": "Interested", "close_industry": "Finance"})
        self.assertFalse(CI.fill_custom(d, {"custom.cf_i": "Finance"}, self.DEFS))

    def test_field_defs_added_once_and_settings_kept(self):
        from core.models import Config
        Config.objects.create(key="main", data={"statuses": ["A"], "fields": [
            {"k": "close_industry", "n": "Industry (ours)", "type": "select", "options": ["Finance"], "hidden": True}]})
        self.assertEqual(CI.sync_field_defs(self.DEFS), (2, 3))
        f = {x["k"]: x for x in Config.objects.get(key="main").data["fields"]}
        self.assertEqual(f["close_industry"]["n"], "Industry (ours)")
        self.assertTrue(f["close_industry"]["hidden"])
        self.assertEqual(f["close_industry"]["options"], ["Finance", "Media"])
        self.assertEqual((f["close_group"]["n"], f["close_group"]["type"]), ("Group", "text"))
        self.assertEqual(f["close_signed"]["type"], "date")
        self.assertEqual(Config.objects.get(key="main").data["statuses"], ["A"])
        self.assertEqual(CI.sync_field_defs(self.DEFS), (0, 3))

    def test_run_fills_in_leads_imported_before(self):
        Record.objects.create(collection="leads", rid="r1", data={"name": "Old", "closeId": "lead_1", "custom": {"close_status": "X"}})
        Record.objects.create(collection="leads", rid="r2", data={"name": "Not from Close"})
        defs = list(self.DEFS.values())

        def get_all(key, path, limit=100):
            return defs if path.startswith("/custom_field/lead") else []

        def req(key, method, path, body=None, raw=False):
            assert path.startswith("/lead/?") and "custom.cf_g" in path
            return {"data": [{"id": "lead_1", "custom.cf_g": "Gas Stations Lead Finder"}]}
        with mock.patch.object(CI, "get_all", side_effect=get_all), mock.patch.object(CI, "_req", side_effect=req):
            CI.run("k", None, ["fields"], [], False)
        self.assertTrue(CI.job_row().data.get("ok"), CI.job_row().data)
        self.assertEqual(Record.objects.get(rid="r1").data["custom"], {"close_status": "X", "close_group": "Gas Stations Lead Finder"})
        self.assertNotIn("custom", Record.objects.get(rid="r2").data)


class CloseImportApiTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("boss", password="x", role="admin")
        self.rep = User.objects.create_user("rep", password="x", role="rep")
        self.c = APIClient()

    def test_reps_cannot_import(self):
        self.c.force_authenticate(self.rep)
        self.assertEqual(self.c.post("/api/admin/close/check", {"key": "k"}, format="json").status_code, 403)
        self.assertEqual(self.c.get("/api/admin/close/import").status_code, 403)

    def test_bad_key_is_explained(self):
        self.c.force_authenticate(self.admin)
        with mock.patch.object(CI, "check_key", side_effect=CI.CloseError("Close didn't accept that API key.")):
            r = self.c.post("/api/admin/close/check", {"key": "nope"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("API key", r.data["detail"])

    def test_smart_views_become_lead_groups(self):
        """A one-status Smart View becomes a live group; another becomes a fixed list, bringing missing leads."""
        Record.objects.create(collection="leads", rid="r1", data={"name": "Here already", "closeId": "lead_1"})
        statuses = [{"id": "stat_a", "label": "Interested"}]
        views = [{"id": "save_live", "name": "Interested ones", "type": "lead",
                  "query": {"type": "and", "queries": [{"type": "field_condition", "field": {"type": "regular_field", "field_name": "status_id"},
                                                        "condition": {"type": "reference", "object_ids": ["stat_a"]}}]}},
                 {"id": "save_fixed", "name": "Tow show", "type": "lead", "query": {"type": "text"}}]

        def get_all(key, path, limit=100):
            return statuses if path.startswith("/status") else views if path.startswith("/saved_search") else []

        def req(key, method, path, body=None, raw=False):
            assert path.startswith("/lead/?")
            return {"data": [{"id": "lead_2", "display_name": "New one", "status_label": "Interested", "contacts": []}]}

        with mock.patch.object(CI, "get_all", side_effect=get_all), \
                mock.patch.object(CI, "search_ids", return_value=["lead_1", "lead_2"]), \
                mock.patch.object(CI, "_req", side_effect=req):
            CI.run("key", self.admin.pk, ["views"], [], True)
        job = CI.job_row().data
        self.assertTrue(job["ok"], job)
        groups = {r.data["name"]: r.data for r in Record.objects.filter(collection="views")}
        self.assertEqual(groups["Interested ones"]["filter"]["rules"], [{"f": "status", "op": "any", "v": ["Interested"]}])
        new = Record.objects.get(collection="leads", data__closeId="lead_2")
        self.assertEqual(set(groups["Tow show"]["filter"]["ids"].split(",")), {"r1", new.rid})
        # running again updates instead of copying
        with mock.patch.object(CI, "get_all", side_effect=get_all), \
                mock.patch.object(CI, "search_ids", return_value=["lead_1", "lead_2"]), \
                mock.patch.object(CI, "_req", side_effect=req):
            CI.run("key", self.admin.pk, ["views"], [], True)
        self.assertEqual(Record.objects.filter(collection="views").count(), 2)
        self.assertEqual(Record.objects.filter(collection="leads").count(), 2)

    def test_live_view_brings_missing_leads(self):
        """A Smart View kept as a live filter still brings over its leads that aren't in CRM Ninja yet,
        and leaves the ones already here alone."""
        Record.objects.create(collection="leads", rid="r1", data={"name": "Here already", "closeId": "lead_1"})
        defs = {"cf_grp": {"id": "cf_grp", "name": "Group", "type": "text"}}
        # the shape Close's API sends: the structured search in s_query, "query" only as text
        views = [{"id": "save_grp", "name": "Google Scrape", "type": "lead",
                  "query": 'custom.Group:"merchantServiceGoogle"',
                  "s_query": {"query": {"type": "and", "queries": [
                      {"type": "object_type", "object_type": "lead"},
                      {"type": "field_condition",
                       "field": {"type": "custom_field", "custom_field_id": "cf_grp"},
                       "condition": {"type": "text", "mode": "beginning_of_words", "value": "merchantServiceGoogle"}}]},
                      "sort": [], "results_limit": None}}]
        asked = []

        def get_all(key, path, limit=100):
            return views if path.startswith("/saved_search") else []

        def req(key, method, path, body=None, raw=False):
            asked.append(urllib.parse.parse_qs(urllib.parse.urlparse(path).query)["id__in"][0])
            return {"data": [{"id": "lead_2", "display_name": "New one", "contacts": [],
                              "custom.cf_grp": "MerchantServiceGoogleScrape"}]}

        with mock.patch.object(CI, "get_all", side_effect=get_all), \
                mock.patch.object(CI, "close_fields", return_value=defs), \
                mock.patch.object(CI, "search_ids", return_value=["lead_1", "lead_2"]), \
                mock.patch.object(CI, "_req", side_effect=req):
            CI.run("key", self.admin.pk, ["views"], [], True)
        job = CI.job_row().data
        self.assertTrue(job["ok"], job)
        self.assertEqual(asked, ["lead_2"])  # only the missing lead is fetched
        group = Record.objects.get(collection="views").data
        self.assertEqual(group["filter"]["ids"], "")  # still a live filter, not a fixed list
        self.assertTrue(group["filter"]["rules"])
        new = Record.objects.get(collection="leads", data__closeId="lead_2")
        self.assertEqual(list(new.data["custom"].values()), ["MerchantServiceGoogleScrape"])
        self.assertEqual(job["summary"]["leads_added"], 1)
        # without "bring leads" nothing is fetched
        asked.clear()
        with mock.patch.object(CI, "get_all", side_effect=get_all), \
                mock.patch.object(CI, "close_fields", return_value=defs), \
                mock.patch.object(CI, "search_ids", return_value=["lead_1", "lead_3"]), \
                mock.patch.object(CI, "_req", side_effect=req):
            CI.run("key", self.admin.pk, ["views"], [], False)
        self.assertEqual(asked, [])


class CloseKeyTests(TestCase):
    """The Close API key is saved encrypted once it works, used when none is pasted, and can be forgotten."""

    def setUp(self):
        self.admin = User.objects.create_user("boss", password="x", role="admin")
        self.c = APIClient()
        self.c.force_authenticate(self.admin)

    def test_save_use_forget(self):
        from core.models import Config
        self.assertEqual(self.c.get("/api/admin/close/key").data, {"saved": False})
        with mock.patch.object(CI, "check_key", return_value={"org": "Zero Fee"}) as ck, \
                mock.patch.object(CI, "list_views", return_value=[]):
            r = self.c.post("/api/admin/close/check", {"key": "api_secret1234"}, format="json")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.data["key"]["hint"], "1234")
            self.assertNotIn("api_secret1234", str(Config.objects.get(key="closekey").data))  # stored encrypted
            self.assertNotIn("api_secret1234", str(self.c.get("/api/admin/close/key").data))
            # no key pasted: the saved one is used
            self.assertEqual(self.c.post("/api/admin/close/check", {}, format="json").status_code, 200)
            self.assertEqual(ck.call_args[0][0], "api_secret1234")
        with mock.patch.object(CI, "start") as st:
            self.assertEqual(self.c.post("/api/admin/close/import", {"parts": ["views"], "views": ["save_1"]}, format="json").status_code, 200)
            self.assertEqual(st.call_args[0][0], "api_secret1234")
        self.assertEqual(self.c.delete("/api/admin/close/key").data, {"saved": False})
        self.assertFalse(Config.objects.filter(key="closekey").exists())
        r = self.c.post("/api/admin/close/check", {}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_bad_key_is_not_saved(self):
        from core.models import Config
        with mock.patch.object(CI, "check_key", side_effect=CI.CloseError("Close didn't accept that API key.")):
            self.c.post("/api/admin/close/check", {"key": "nope"}, format="json")
        self.assertFalse(Config.objects.filter(key="closekey").exists())

    def test_reps_cannot_see_or_forget(self):
        rep = User.objects.create_user("rep", password="x", role="rep")
        c = APIClient()
        c.force_authenticate(rep)
        self.assertEqual(c.get("/api/admin/close/key").status_code, 403)
        self.assertEqual(c.delete("/api/admin/close/key").status_code, 403)


class CloseBigSmartViewTests(TestCase):
    def test_reads_past_closes_paging_limit(self):
        """A Smart View bigger than one Close search can page through is read in windows, every lead once."""
        leads = [{"id": f"lead_{i}", "date_created": f"2025-01-{i + 1:02d}T00:00:00+00:00"} for i in range(13)]
        calls = []

        def req(key, method, path, body=None, raw=False):
            calls.append(body)
            rows = leads
            for q in body["query"]["queries"]:
                if q["type"] == "field_condition":
                    since = q["condition"]["on_or_after"]["value"]
                    rows = [x for x in rows if x["date_created"] >= since]
            if body.get("sort"):
                rows = sorted(rows, key=lambda x: x["date_created"])
            else:
                rows = list(reversed(rows))  # Close's own order: not by date
            at = int(body.get("cursor") or 0)
            page = rows[at:at + 2]
            return {"data": page, "cursor": str(at + 2) if at + 2 < len(rows) else None}

        with mock.patch.object(CI, "SEARCH_WINDOW", 4), mock.patch.object(CI, "_req", side_effect=req):
            ids = CI.search_ids("key", "save_big")
        self.assertEqual(sorted(ids), sorted(x["id"] for x in leads))
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(any(b.get("sort") for b in calls))

    def test_small_view_is_one_plain_search(self):
        def req(key, method, path, body=None, raw=False):
            self.assertNotIn("sort", body)
            return {"data": [{"id": "lead_1"}, {"id": "lead_2"}], "cursor": None}

        with mock.patch.object(CI, "_req", side_effect=req):
            self.assertEqual(CI.search_ids("key", "save_small"), ["lead_1", "lead_2"])


class SmsTemplateTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("ann", password="x", role="rep", name="Ann Lee")
        self.c = APIClient()
        self.c.force_authenticate(self.u)

    def test_crud(self):
        r = self.c.post("/api/phone/sms/templates", {"name": "Hi", "body": "Hi {{contact.first_name}}"}, format="json")
        self.assertEqual(r.status_code, 200)
        tid = r.data["id"]
        self.assertEqual(len(self.c.get("/api/phone/sms/templates").data), 1)
        self.c.put(f"/api/phone/sms/templates/{tid}", {"body": "Hello"}, format="json")
        self.assertEqual(self.c.get("/api/phone/sms/templates").data[0]["body"], "Hello")
        other = User.objects.create_user("bob", password="x", role="rep")
        c2 = APIClient()
        c2.force_authenticate(other)
        self.assertEqual(c2.delete(f"/api/phone/sms/templates/{tid}").status_code, 403)
        self.assertEqual(self.c.delete(f"/api/phone/sms/templates/{tid}").status_code, 200)

    def test_merge_fields(self):
        from phone.views import fill_sms
        lead = {"name": "Acme Towing"}
        c = {"name": "Jo Smith"}
        self.assertEqual(fill_sms("Hey {{ contact.first_name }}, it's {{ user.first_name }} re {{lead.name}}", self.u, lead, c),
                         "Hey Jo, it's Ann re Acme Towing")
        self.assertEqual(fill_sms("Hi {{first_name}} at {{company}}", self.u, lead, c), "Hi Jo at Acme Towing")


class AttachmentTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.ov = override_settings(MAIL_FILES_DIR=self.tmp)
        self.ov.enable()
        self.u = User.objects.create_user("ann", password="x", role="rep")
        self.c = APIClient()
        self.c.force_authenticate(self.u)

    def tearDown(self):
        self.ov.disable()

    def test_upload_template_and_mime(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from mail import providers
        from mail.models import MailAccount
        r = self.c.post("/api/mail/files", {"file": SimpleUploadedFile("rates.pdf", b"%PDF-1.4 hi", content_type="application/pdf")})
        self.assertEqual(r.status_code, 200)
        f = r.data
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, f["path"])))
        t = self.c.post("/api/mail/templates", {"name": "With file", "html": "<p>Hi</p>", "files": [f, {"name": "x", "path": "../../etc/passwd"}]}, format="json").data
        self.assertEqual([x["name"] for x in t["files"]], ["rates.pdf"])
        self.assertEqual(self.c.get("/api/mail/files/" + f["path"]).status_code, 200)
        self.assertEqual(self.c.get("/api/mail/files/nothere/x.pdf").status_code, 404)
        acct = MailAccount(email="ann@test.com", provider="other")
        m = providers.build_mime(acct, to=["a@b.com"], cc=[], bcc=[], subject="s", html="<p>x</p>", text="x", files=t["files"])
        names = [p.get_filename() for p in m.iter_attachments()]
        self.assertEqual(names, ["rates.pdf"])


class SyncTests(TestCase):
    """The leads page loads everything once, then only what changed."""

    def setUp(self):
        self.owner = User.objects.create_user("own", password="x", role=User.Role.OWNER)
        self.c = APIClient()
        self.c.force_authenticate(self.owner)
        for i in range(3):
            Record.objects.create(collection="leads", rid=f"l{i}", data={"name": f"Lead {i}"})

    def test_plain_list_unchanged(self):
        j = self.c.get("/api/leads/").json()
        self.assertEqual(len(j), 3)

    def test_full_then_changes_only(self):
        j = self.c.get("/api/leads/?sync=1").json()
        self.assertEqual((len(j["rows"]), j["count"], j["full"]), (3, 3, True))
        # nothing changed since a moment from now
        from django.utils import timezone
        later = (timezone.now() + __import__("datetime").timedelta(seconds=1)).isoformat()
        j2 = self.c.get("/api/leads/", {"since": later}).json()
        self.assertEqual((j2["rows"], j2["count"], j2["full"]), ([], 3, False))
        # a change shows up in the next look
        Record.objects.filter(rid="l1").first().save()
        j3 = self.c.get("/api/leads/", {"since": j["cursor"]}).json()
        self.assertIn("l1", [r["id"] for r in j3["rows"]])
        # a delete shows up as a lower count
        Record.objects.filter(rid="l2").delete()
        self.assertEqual(self.c.get("/api/leads/", {"since": later}).json()["count"], 2)

    def test_bad_since(self):
        self.assertEqual(self.c.get("/api/leads/?since=nope").status_code, 400)


class CloseAttachmentTests(TestCase):
    """Template attachments: Close lists them on app.close.com, which refuses API keys."""

    def test_file_url_moves_to_api_host(self):
        self.assertEqual(CI.file_url("https://app.close.com/go/file/abc/x.pdf?y=1"), "https://api.close.com/go/file/abc/x.pdf?y=1")
        self.assertEqual(CI.file_url("https://files.example.com/x.pdf"), "https://files.example.com/x.pdf")
        self.assertIsNone(CI.file_url(None))

    def test_key_is_not_sent_on_to_a_redirect(self):
        seen = {}

        class R:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b"%PDF"

        def fake_open(req, timeout=None):
            seen["auth"] = req.get_header("Authorization")
            seen["redirected"] = req.headers.get("Authorization")
            seen["url"] = req.full_url
            return R()

        with tempfile.TemporaryDirectory() as d, override_settings(MAIL_FILES_DIR=d), \
                mock.patch.object(CI.urllib.request, "urlopen", side_effect=fake_open):
            out = CI.save_attachment("k", {"url": "https://app.close.com/go/file/abc/", "filename": "slick.pdf"})
        self.assertEqual(seen["url"], "https://api.close.com/go/file/abc/")
        self.assertTrue(seen["auth"].startswith("Basic "))
        self.assertIsNone(seen["redirected"])  # urllib copies req.headers to the redirect; the key isn't there
        self.assertEqual(out["name"], "slick.pdf")
        self.assertEqual(out["size"], 4)
