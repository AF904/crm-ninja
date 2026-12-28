"""Every field the leads carry, and the kind of value each holds.

Settings only lists some custom fields: the Close importer and spreadsheet imports can put other keys in lead.custom,
on the lead itself or on its contacts. The page offers those in its filter and column menus too (index.html:
scanFields). The server keeps the same list so it can filter on them without reading every lead each time:
it is worked out once from all leads, then each saved lead adds any new key or kind (a key never disappears until
the next full rebuild, which `rebuild()` or `manage.py rebuild_lead_summaries` does).

Stored in Config(key="fieldscan").data as {"lead": {key: [n, d, t, a]}, "cust": .., "con": .., "ccust": ..}:
n = seen a number, d = seen yyyy-mm-dd text, t = seen other text (or a yes/no or object), a = seen a list.
"""
import re

from django.db import connection

from .models import Config, Record

LEAD_KEYS = set("id _t name contacts stage value owner source desc url address street city state zip tags custom status "
                "createdAt createdBy updatedAt wonAt lastContact closeId showAllFields contact phone email title".split())
CON_KEYS = set("name title phone email otherPhones otherEmails urls phoneTypes custom".split())
GROUPS = ("lead", "cust", "con", "ccust")
DATE_RE = re.compile(r"^\d{4}-\d\d-\d\d$")
KEY = "fieldscan"


def _flags(v):
    if v is None or v == "" or (isinstance(v, list) and not v):
        return None
    if isinstance(v, list):
        return (0, 0, 0, 1)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return (1, 0, 0, 0)
    if isinstance(v, str) and DATE_RE.match(v):
        return (0, 1, 0, 0)
    return (0, 0, 1, 0)


def scan_lead(data):
    """{group: {key: [n, d, t, a]}} for one lead, the way the page scans it."""
    out = {g: {} for g in GROUPS}
    if not isinstance(data, dict):
        return out

    def add(group, k, v):
        f = _flags(v)
        if f is None:
            return
        cur = out[group].get(k) or [0, 0, 0, 0]
        out[group][k] = [max(a, b) for a, b in zip(cur, f)]

    for k, v in data.items():
        if k not in LEAD_KEYS:
            add("lead", k, v)
    if isinstance(data.get("custom"), dict):
        for k, v in data["custom"].items():
            add("cust", k, v)
    if isinstance(data.get("contacts"), list):
        for c in data["contacts"]:
            if not isinstance(c, dict):
                continue
            for k, v in c.items():
                if k not in CON_KEYS:
                    add("con", k, v)
            if isinstance(c.get("custom"), dict):
                for k, v in c["custom"].items():
                    add("ccust", k, v)
    return out


def _merge(into, more):
    changed = False
    for g in GROUPS:
        dst = into.setdefault(g, {})
        for k, f in (more.get(g) or {}).items():
            cur = dst.get(k)
            new = [max(a, b) for a, b in zip(cur or [0, 0, 0, 0], f)]
            if new != cur:
                dst[k] = new
                changed = True
    return changed


SCAN_SQL = r"""
WITH L AS (SELECT data FROM core_record WHERE collection = 'leads' AND jsonb_typeof(data) = 'object'),
C AS (SELECT c FROM L, jsonb_array_elements(CASE WHEN jsonb_typeof(L.data -> 'contacts') = 'array' THEN L.data -> 'contacts' ELSE '[]' END) c
      WHERE jsonb_typeof(c) = 'object'),
V AS (
  SELECT 'lead' g, k, v FROM L, jsonb_each(L.data) e(k, v) WHERE NOT (k = ANY(%(lk)s))
  UNION ALL SELECT 'cust', k, v FROM L, jsonb_each(CASE WHEN jsonb_typeof(L.data -> 'custom') = 'object' THEN L.data -> 'custom' ELSE '{}' END) e(k, v)
  UNION ALL SELECT 'con', k, v FROM C, jsonb_each(C.c) e(k, v) WHERE NOT (k = ANY(%(ck)s))
  UNION ALL SELECT 'ccust', k, v FROM C, jsonb_each(CASE WHEN jsonb_typeof(C.c -> 'custom') = 'object' THEN C.c -> 'custom' ELSE '{}' END) e(k, v)
)
SELECT g, k,
  bool_or(jsonb_typeof(v) = 'number'),
  bool_or(jsonb_typeof(v) = 'string' AND (v #>> '{}') ~ '^\d{4}-\d\d-\d\d$'),
  bool_or(jsonb_typeof(v) NOT IN ('number', 'array') AND NOT (jsonb_typeof(v) = 'string' AND (v #>> '{}') ~ '^\d{4}-\d\d-\d\d$')),
  bool_or(jsonb_typeof(v) = 'array')
FROM V WHERE NOT (v = 'null'::jsonb OR v = '""'::jsonb OR v = '[]'::jsonb)
GROUP BY g, k
"""


def rebuild():
    """Work the list out again from every lead."""
    out = {g: {} for g in GROUPS}
    if connection.vendor == "postgresql":
        with connection.cursor() as c:
            c.execute(SCAN_SQL, {"lk": sorted(LEAD_KEYS), "ck": sorted(CON_KEYS)})
            for g, k, n, d, t, a in c.fetchall():
                out[g][k] = [int(n), int(d), int(t), int(a)]
    else:
        for data in Record.objects.filter(collection="leads").values_list("data", flat=True).iterator(chunk_size=2000):
            _merge(out, scan_lead(data))
    Config.objects.update_or_create(key=KEY, defaults={"data": out})
    return out


def get():
    row = Config.objects.filter(key=KEY).first()
    return row.data if row and row.data else rebuild()


def note(datas):
    """Add the keys of these saved leads (a list of lead data dicts)."""
    row = Config.objects.filter(key=KEY).first()
    if not row:
        return  # built from every lead the first time it is needed
    cur = row.data or {}
    changed = False
    for d in datas:
        changed = _merge(cur, scan_lead(d)) or changed
    if changed:
        row.data = cur
        row.save(update_fields=["data", "updated_at"])


def kind(k, f):
    """The kind the page gives a key (index.html: scanFields): list, num, date or text."""
    n, d, t, a = f
    if a and not n and not d and not t:
        return "list"
    if t or a:
        return "text"
    if n and not d:
        return "date" if re.search(r"(At|Date|_at|_date)$", k) else "num"
    if d and not n:
        return "date"
    return "text"


def kinds():
    """{group: {key: kind}}"""
    return {g: {k: kind(k, f) for k, f in (grp or {}).items()} for g, grp in get().items() if g in GROUPS}
