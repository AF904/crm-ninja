"""Speed check for the server filters: fills a scratch database with many copies of the parity test leads and times
typical queries. Run inside the web container against an EMPTY scratch database, never the real one:
  DATABASE_URL=postgres://.../crm_bench python manage.py shell < core/testdata/bench_leads.py
"""
import json, os, random, time
from pathlib import Path
from django.db import connection
from core import fieldscan, leadquery
from core.models import Config, Record, User

N = int(os.environ.get("BENCH_N", "100000"))
assert connection.settings_dict["NAME"].endswith("bench"), "only run this on a scratch database"
J = json.loads((Path("core/testdata/filter_parity.json")).read_text(encoding="utf-8"))
if Record.objects.filter(collection="leads").count() < N:
    Record.objects.all().delete()
    Config.objects.update_or_create(key="main", defaults={"data": J["cfg"]})
    for uid, nm in J["names"].items():
        User.objects.get_or_create(id=int(uid), defaults={"username": "u" + uid, "name": nm, "role": "owner"})
    rng = random.Random(1)
    base = J["leads"]
    batch = []
    for i in range(N):
        l = dict(base[i % len(base)])
        l["name"] = (l.get("name") or "") + f" {i}"
        batch.append(Record(collection="leads", rid=f"B{i}", data={k: v for k, v in l.items() if k != "id"},
                            meta={"call": rng.randint(0, 1) * J["now"], "email": 0, "open": 0, "n": 1}))
        if len(batch) == 5000:
            Record.objects.bulk_create(batch); batch = []
    if batch:
        Record.objects.bulk_create(batch)
    tb = []
    for i in range(N // 3):
        tb.append(Record(collection="tasks", rid=f"T{i}", lead_id=f"B{rng.randrange(N)}",
                         data={"leadId": "", "text": "call", "due": rng.choice(["2026-06-01", "2026-07-01", ""]), "done": rng.random() < 0.3}))
    Record.objects.bulk_create(tb, batch_size=5000)
    ab = [Record(collection="activities", rid=f"A{i}", lead_id=f"B{rng.randrange(N)}",
                 data={"type": "note", "text": rng.choice(["Talked about diesel prices", "Left voicemail", "price sheet sent"])})
          for i in range(N)]
    Record.objects.bulk_create(ab, batch_size=5000)
    with connection.cursor() as c:
        c.execute("ANALYZE core_record")
    fieldscan.rebuild()

u = User.objects.get(id=1003)
ctx = leadquery.make_ctx(u, "America/New_York")
cases = {
    "everything, newest first": ({}, "updatedAt"),
    "stage is Hot": ({"rules": [{"f": "stage", "op": "any", "v": ["hot"]}]}, "updatedAt"),
    "city contains aus": ({"rules": [{"f": "city", "op": "contains", "v": "aus"}]}, "name"),
    "search 'acme fuel'": ({"q": "acme"}, "updatedAt"),
    "search a rare word": ({"q": "o'neil"}, "updatedAt"),
    "search activity text 'diesel'": ({"q": "diesel"}, "updatedAt"),
    "last contact in 30 days + value > 100": ({"rules": [{"f": "lastContact", "op": "last", "v": "30"}, {"f": "value", "op": "gt", "v": "100"}]}, "value"),
    "contact email contains acme": ({"rules": [{"f": "cemail", "op": "contains", "v": "acme"}]}, "updatedAt"),
    "has overdue task": ({"rules": [{"f": "task", "op": "overdue"}]}, "next"),
    "custom gallons >= 1000, sort owner": ({"rules": [{"f": "c:gallons", "op": "gte", "v": "1000"}]}, "owner"),
    "this month created OR tag vip": ({"mode": "or", "rules": [{"f": "createdAt", "op": "period", "v": "this-month"}, {"f": "tags", "op": "any", "v": ["vip"]}]}, "created"),
}
for name, (f, sort) in cases.items():
    t = time.perf_counter()
    total, rids = leadquery.page(ctx, f, sort, -1, 0, 100)
    print(f"{(time.perf_counter() - t) * 1000:7.0f} ms  {total:7d} leads  {name}")
t = time.perf_counter()
n = leadquery.counts(ctx, {str(i): f for i, (f, _) in enumerate(list(cases.values()) * 3)})
print(f"{(time.perf_counter() - t) * 1000:7.0f} ms  counts for {len(n)} Lead Groups in one pass")
