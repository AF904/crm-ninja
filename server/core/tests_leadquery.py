"""The server's filter engine (core/leadquery.py) must pick exactly the leads the page's own filters pick.

testdata/filter_parity.json holds varied test leads, thousands of filters and every sort column, with the answers
the page's JavaScript gave (made by testdata/gen_filter_parity.js, which runs index.html's own code). Every filter
and sort is run here through the server and compared.
"""
import json
import math
from pathlib import Path

from django.db import connection
from django.test import TestCase
from rest_framework.test import APIClient

from core import fieldscan, leadquery
from core.models import Config, Record, User

DATA = Path(__file__).parent / "testdata" / "filter_parity.json"


def unbits(h):
    """The lead ids in a hex bit string (gen_filter_parity.js: bits)."""
    return {f"L{i * 4 + b}" for i, ch in enumerate(h) for b in range(4) if int(ch, 16) & (8 >> b)}


def js_lt(x, y):
    """x < y the JavaScript way, for the values sortVal gives (numbers and text)."""
    if isinstance(x, str) and isinstance(y, str):
        return x.encode("utf-16-be") < y.encode("utf-16-be")

    def num(v):
        if isinstance(v, bool):
            return float(v)
        if isinstance(v, (int, float)):
            return float(v)
        try:
            return float(str(v).strip() or 0)
        except ValueError:
            return math.nan
    a, b = num(x), num(y)
    return a < b


class FilterParityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.J = json.loads(DATA.read_text(encoding="utf-8"))
        J = cls.J
        for uid, nm in J["names"].items():
            User.objects.create(id=int(uid), username="u" + uid, name=nm,
                                role=User.Role.OWNER if uid == "1003" else User.Role.REP)
        cls.admin = User.objects.get(id=1003)
        Config.objects.update_or_create(key="main", defaults={"data": J["cfg"]})
        for l in J["leads"]:
            d = {k: v for k, v in l.items() if k != "id"}
            Record.objects.create(collection="leads", rid=l["id"], data=d)
        for t in J["tasks"]:
            Record.objects.create(collection="tasks", rid=t["id"], lead_id=t["leadId"], data={k: v for k, v in t.items() if k != "id"})
        for a in J["acts"]:
            Record.objects.create(collection="activities", rid=a["id"], lead_id=a["leadId"], data={k: v for k, v in a.items() if k != "id"})
        fieldscan.rebuild()

    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("server filtering needs Postgres")
        self.ctx = leadquery.make_ctx(self.admin, self.J["tz"], self.J["now"])

    def test_every_filter_matches_the_page(self):
        bad = []
        for f in self.J["filters"]:
            got = set(leadquery.all_ids(self.ctx, f["f"]))
            want = unbits(f["admin"])
            if got != want:
                bad.append(f"{f['label']}: server has {sorted(got - want)[:6]} extra, misses {sorted(want - got)[:6]}")
        self.assertEqual(bad[:40], [], f"{len(bad)} of {len(self.J['filters'])} filters differ")

    def test_every_sort_orders_like_the_page(self):
        bad = []
        vals_of = {s["k"]: s["vals"] for s in self.J["sorts"] if s.get("vals")}
        for s in self.J["sorts"]:
            got = leadquery.all_ids(self.ctx, {}, s["k"], s["dir"])
            vals = vals_of[s["k"]]
            emp = lambda v: v is None or v == ""  # noqa: E731
            for a, b in zip(got, got[1:]):
                x, y = vals.get(a), vals.get(b)
                if emp(x) != emp(y):
                    if emp(x):
                        bad.append(f"{s['k']} {s['dir']}: blank {a} before {b}={y!r}")
                        break
                    continue
                if emp(x):
                    continue
                if (js_lt(y, x) if s["dir"] > 0 else js_lt(x, y)):
                    bad.append(f"{s['k']} {s['dir']}: {a}={x!r} before {b}={y!r}")
                    break
            if len(got) != s["n"]:
                bad.append(f"{s['k']}: {len(got)} leads, page has {s['n']}")
        self.assertEqual(bad, [])

    def test_summary_matches_the_page(self):
        want = self.J["summary"]
        got = leadquery.summary(self.ctx, self.J["since"])
        for k in want["stages"]:
            self.assertEqual(got["stages"][k]["n"], want["stages"][k]["n"], k)
            self.assertAlmostEqual(got["stages"][k]["value"], want["stages"][k]["value"], 3, k)
        self.assertEqual(set(got["stages"]), set(want["stages"]))
        self.assertEqual(got["open"]["n"], want["open"]["n"])
        self.assertAlmostEqual(got["open"]["value"], want["open"]["value"], 3)
        self.assertAlmostEqual(got["wonMonth"], want["wonMonth"], 3)
        self.assertEqual(got["newLeads"], want["newLeads"])
        self.assertEqual(got["won"]["n"], want["won"]["n"])
        self.assertAlmostEqual(got["won"]["value"], want["won"]["value"], 3)
        for o, w in want["owners"].items():
            g = got["owners"][o]
            self.assertEqual((g["n"], g["open"]), (w["n"], w["open"]), o)
            self.assertAlmostEqual(g["val"], w["val"], 3)
            self.assertAlmostEqual(g["won"], w["won"], 3)
        self.assertEqual(got["statuses"], want["statuses"])
        self.assertEqual(got["tags"], sorted(want["tags"]))
        self.assertEqual(sorted(got["sources"]), sorted(want["sources"]))
        for kind in ("lead", "contact"):
            for k, n in want["used"][kind].items():
                self.assertEqual(got["used"][kind].get(k, 0), n, f"{kind} {k}")

    def test_board_matches_the_page(self):
        want = self.J["summary"]["board"]
        got = leadquery.board(self.ctx, {"rules": [{"f": "value", "op": "nempty"}]}, 5)
        self.assertEqual(set(got), set(want))
        for k, w in want.items():
            self.assertEqual(got[k]["n"], w["n"], k)
            self.assertAlmostEqual(got[k]["value"], w["value"], 3)
            # newest first (the page's own order is muddled where updatedAt isn't a number, so only numbers are compared)
            nums = [w["upd"][i] if isinstance(w["upd"][i], (int, float)) else 0 for i in got[k]["ids"]]
            self.assertEqual(nums, sorted(nums, reverse=True), k)
            best = sorted((v if isinstance(v, (int, float)) else 0 for v in w["upd"].values()), reverse=True)[:5]
            self.assertEqual(nums, best, k)

    def test_slim_list(self):
        rows = json.loads(leadquery.slim(self.ctx))
        self.assertEqual(len(rows), len(self.J["leads"]))
        one = next(r for r in rows if r["id"] == "L0")
        self.assertIn("contacts", one)

    def test_counts_match_filters(self):
        fs = {str(i): f["f"] for i, f in enumerate(self.J["filters"][:120])}
        got = leadquery.counts(self.ctx, fs)
        want = {str(i): len(unbits(f["admin"])) for i, f in enumerate(self.J["filters"][:120])}
        self.assertEqual(got, want)


class LeadQueryApiTests(TestCase):
    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("server filtering needs Postgres")
        self.owner = User.objects.create_user("own", password="x", role=User.Role.OWNER)
        self.rep = User.objects.create_user("rep", password="x", role=User.Role.REP)
        Config.objects.update_or_create(key="main", defaults={"data": {"fields": [{"k": "secret", "n": "Secret", "view": "admin"}]}})
        for i in range(30):
            Record.objects.create(collection="leads", rid=f"L{i:02d}", owner=self.rep if i < 10 else None,
                                  data={"name": f"Acme {i}", "value": i, "owner": str(self.rep.id) if i < 10 else "",
                                        "custom": {"secret": "hush" if i == 3 else "", "pumps": i % 4}})
        self.c = APIClient()

    def test_page_sort_and_ids(self):
        self.c.force_authenticate(self.owner)
        j = self.c.post("/api/leads/query", {"filter": {"rules": [{"f": "value", "op": "gte", "v": "5"}]},
                                             "sort": "value", "dir": -1, "limit": 10, "offset": 5, "ids": True}, format="json").json()
        self.assertEqual(j["total"], 25)
        self.assertEqual([r["id"] for r in j["rows"]], [f"L{i:02d}" for i in range(24, 14, -1)])
        self.assertEqual(len(j["ids"]), 25)
        self.assertIn("_t", j["rows"][0]["data"])

    def test_rep_sees_own_leads_and_no_hidden_values(self):
        self.c.force_authenticate(self.rep)
        j = self.c.post("/api/leads/query", {"filter": {}, "limit": 100}, format="json").json()
        self.assertEqual(j["total"], 30)  # own 10 + 20 unassigned (reps see unassigned by default)
        self.assertTrue(all("secret" not in r["data"].get("custom", {}) for r in j["rows"]))
        # a hidden field can't be filtered or searched on
        j = self.c.post("/api/leads/query", {"filter": {"rules": [{"f": "c:secret", "op": "is", "v": "hush"}]}}, format="json").json()
        self.assertEqual(j["total"], 30)
        j = self.c.post("/api/leads/query", {"filter": {"q": "hush"}}, format="json").json()
        self.assertEqual(j["total"], 0)
        self.c.force_authenticate(self.owner)
        j = self.c.post("/api/leads/query", {"filter": {"q": "hush"}}, format="json").json()
        self.assertEqual(j["total"], 1)

    def test_counts_and_fields(self):
        self.c.force_authenticate(self.owner)
        j = self.c.post("/api/leads/counts", {"filters": {"a": {}, "b": {"rules": [{"f": "c:pumps", "op": "eq", "v": "0"}]}}}, format="json").json()
        self.assertEqual(j["counts"], {"a": 30, "b": 8})
        k = self.c.get("/api/leads/fields").json()
        self.assertEqual(k["cust"]["pumps"], "num")

    def test_new_keys_join_the_field_list(self):
        fieldscan.rebuild()
        Record.objects.create(collection="leads", rid="N1", data={"name": "n", "custom": {"fresh": "2026-01-02"}})
        self.assertEqual(fieldscan.kinds()["cust"]["fresh"], "date")
