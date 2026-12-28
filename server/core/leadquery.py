"""Filter, sort and page leads in Postgres, picking exactly the leads the page's own filters pick.

A filter is the page's Lead Group filter: {q, ids, mode: "and"|"or", rules: [rule or group]}, where a rule is
{f: field key, op, v, v2} and a group is {g: 1, mode, rules}. index.html (fdefs, normF, cRule, matches, sortVal) is
the reference: every field, operator and quirk here copies it, with the SQL helpers from migration 0008 reading
JSON the JavaScript way. Dates are worked out in the person's own time zone, as their browser does.

Filtering needs Postgres. compile_filter() returns a SQL condition on core_record (the lead rows).
"""
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone as dt_tz
from zoneinfo import ZoneInfo

from django.db import connection
from django.db.models.expressions import RawSQL
from django.utils import timezone

from . import access, fieldscan
from .models import User

DAY = 86400000
R = '"core_record"'
D = f"{R}.\"data\""
META = f"{R}.\"meta\""
DEF_STAGES = [{"k": "new", "n": "New", "t": "open"}, {"k": "contacted", "n": "Contacted", "t": "open"},
              {"k": "qualified", "n": "Qualified", "t": "open"}, {"k": "proposal", "n": "Proposal", "t": "open"},
              {"k": "won", "n": "Won", "t": "won"}, {"k": "lost", "n": "Lost", "t": "lost"}]
NEEDS = {"": 0, "everyone": 0, "manager": 2, "admin": 3}
FNEG = {"ncontains": "contains", "nbw": "bw", "nfw": "fw", "isnot": "is", "empty": "nempty", "never": "nempty",
        "ne": "eq", "none": "any", "notlast": "last", "nperiod": "period"}
WORD = re.compile(r"[^a-z0-9]+")


def words(s):
    return [w for w in WORD.split(str(s if s is not None else "").lower()) if w]


@dataclass
class Ctx:
    """Who is asking and when: the rules depend on their access, their time zone and the settings."""
    user: User
    tz: str = "UTC"
    now_ms: float = 0
    cfg: dict = field(default_factory=dict)
    rank: int = 3
    is_admin: bool = True
    hide_lead: list = field(default_factory=list)
    hide_con: list = field(default_factory=list)

    @property
    def zone(self):
        return ZoneInfo(self.tz)

    def today(self):
        return datetime.fromtimestamp(self.now_ms / 1000, self.zone).strftime("%Y-%m-%d")

    def stages(self):
        s = self.cfg.get("stages")
        return s if isinstance(s, list) and s else DEF_STAGES


def make_ctx(user, tz=None, now_ms=None):
    try:
        ZoneInfo(tz or "UTC")
        tz = tz or "UTC"
    except Exception:
        tz = "UTC"
    cfg = access.settings_row().data or {}
    rules = access.field_rules()
    r = access.rank(user)
    return Ctx(user=user, tz=tz, now_ms=now_ms if now_ms is not None else timezone.now().timestamp() * 1000,
               cfg=cfg, rank=r, is_admin=user.is_admin_role,
               hide_lead=sorted(k for k, (v, _) in rules["lead"].items() if r < v),
               hide_con=sorted(k for k, (v, _) in rules["contact"].items() if r < v))


# ---- the fields (index.html: fdefs) ----
# Each field reads one value (one: a SQL jsonb expression) or a list of values (many: a SQL query with one jsonb
# column x). t is text / num / date / choice / task; z: empty counts as 0; ph: phone digits; fb: falsy means "".

@dataclass
class Def:
    t: str
    one: str = None
    many: str = None
    z: bool = False
    ph: bool = False
    fb: bool = False


def _lit(s):
    """A key as a SQL string literal (keys come from settings or the data, never trusted)."""
    return "'" + str(s).replace("'", "''") + "'"


def _items_arr(v):
    """(x || []) as a list: the items of a list, a single value as itself, nothing for null (SQL for crm_items).
    Written out instead of calling the helper: Postgres can't inline helpers used as a row source, and a call per
    lead is slow."""
    return (f"(CASE WHEN jsonb_typeof({v}) = 'array' THEN {v} WHEN {v} IS NULL OR jsonb_typeof({v}) = 'null' "
            f"THEN '[]'::jsonb ELSE jsonb_build_array({v}) END)")


def _contacts_arr(d=D):
    """contactsOf(lead) (SQL for crm_contacts, written out for speed)."""
    return (f"(CASE WHEN jsonb_typeof({d} -> 'contacts') = 'array' THEN {d} -> 'contacts' "
            f"WHEN crm_truthy({d} -> 'contact') OR crm_truthy({d} -> 'phone') OR crm_truthy({d} -> 'email') "
            f"THEN jsonb_build_array(jsonb_strip_nulls(jsonb_build_object('name', {d} -> 'contact', 'phone', {d} -> 'phone', "
            f"'email', {d} -> 'email'))) ELSE '[]'::jsonb END)")


def _flat_src(v, col="x"):
    """[v].flat(2) as rows (SQL for crm_flat, written out for speed); null stays as one null, as undefined does."""
    arr = f"(CASE WHEN jsonb_typeof({v}) = 'array' THEN {v} ELSE '[]'::jsonb END)"
    return (f"SELECT coalesce({v}, 'null'::jsonb) AS {col} WHERE {v} IS NULL OR jsonb_typeof({v}) <> 'array' "
            f"UNION ALL SELECT e FROM jsonb_array_elements({arr}) e WHERE jsonb_typeof(e) <> 'array' "
            f"UNION ALL SELECT e2 FROM jsonb_array_elements({arr}) e, "
            f"jsonb_array_elements(CASE WHEN jsonb_typeof(e) = 'array' THEN e ELSE '[]'::jsonb END) e2")


CONTACTS = f"jsonb_array_elements({_contacts_arr()}) c"
TAGS = f"{D} -> 'tags'"
URLS = "c -> 'urls'"


def _con(expr):
    return f"SELECT {expr} AS x FROM {CONTACTS}"


def _con_items(*keys):
    parts = []
    for k in keys:
        if k in ("email", "phone", "title", "name"):
            parts.append(f"SELECT c -> '{k}' AS x FROM {CONTACTS}")
        else:
            parts.append(f"SELECT i AS x FROM {CONTACTS}, jsonb_array_elements({_items_arr(f'c -> {_lit(k)}')}) i")
    return " UNION ALL ".join(parts)


def _con_flat(path):
    return f"SELECT f.x FROM {CONTACTS}, LATERAL ({_flat_src(path)}) f"


def _list_of(expr):
    v = f"(CASE WHEN {expr} IS NULL OR {expr} = 'null'::jsonb THEN '[]'::jsonb ELSE {expr} END)"
    return f"SELECT f.x FROM ({_flat_src(v)}) f"


def _open_tasks(alias="t"):
    return (f"FROM core_record {alias} WHERE {alias}.collection = 'tasks' AND {alias}.lead_id = {R}.rid "
            f"AND {alias}.lead_id <> '' AND NOT crm_truthy({alias}.data -> 'done')")


STATUS = (f"(CASE WHEN {D} -> 'status' IS NOT NULL AND {D} -> 'status' <> 'null'::jsonb THEN {D} -> 'status' "
          f"WHEN {D} -> 'custom' -> 'close_status' IS NOT NULL AND {D} -> 'custom' -> 'close_status' <> 'null'::jsonb "
          f"THEN {D} -> 'custom' -> 'close_status' ELSE '\"\"'::jsonb END)")
NEXT_DUE = (f"(SELECT to_jsonb(min(t.data ->> 'due' COLLATE \"C\")) {_open_tasks()} "
            f"AND jsonb_typeof(t.data -> 'due') = 'string' AND t.data ->> 'due' <> '')")


def _cft(f):
    t = f.get("type")
    return "num" if t == "number" else "date" if t == "date" else "choice" if t == "select" else "text"


def _xt(t):
    return "num" if t == "num" else "date" if t == "date" else "text"


def catalog(ctx):
    """{field key: Def} this person may filter on, as the page lists them."""
    out = {
        "name": Def("text", one=f"{D} -> 'name'"),
        "status": Def("choice", one=STATUS),
        "stage": Def("choice", one=f"{D} -> 'stage'", fb=True),
        "owner": Def("choice", one=f"{D} -> 'owner'", fb=True),
        "tags": Def("choice", many=f"SELECT i AS x FROM jsonb_array_elements({_items_arr(TAGS)}) i"),
        "source": Def("choice", one=f"{D} -> 'source'", fb=True),
        "value": Def("num", one=f"{D} -> 'value'", z=True),
        "createdAt": Def("date", one=f"{D} -> 'createdAt'"),
        "updatedAt": Def("date", one=f"{D} -> 'updatedAt'"),
        "lastContact": Def("date", one=f"{D} -> 'lastContact'"),
        "lastCall": Def("date", one=f"coalesce({META} -> 'call', '0'::jsonb)"),
        "lastEmail": Def("date", one=f"coalesce({META} -> 'email', '0'::jsonb)"),
        "emailOpened": Def("date", one=f"coalesce({META} -> 'open', '0'::jsonb)"),
        "wonAt": Def("date", one=f"{D} -> 'wonAt'"),
        "task": Def("task"),
        "nextDue": Def("date", one=NEXT_DUE),
        "createdBy": Def("choice", one=f"{D} -> 'createdBy'", fb=True),
        "closeId": Def("text", one=f"{D} -> 'closeId'"),
        "ncontacts": Def("num", one=f"to_jsonb(jsonb_array_length({_contacts_arr()}))"),
    }
    for k in ("url", "desc", "address", "street", "city", "state", "zip"):
        out[k] = Def("text", one=f"{D} -> '{k}'")

    def see(f):
        return ctx.rank >= NEEDS.get(f.get("view") or "", 0) and (not f.get("hidden") or ctx.is_admin)

    cfg_fields = [f for f in (ctx.cfg.get("fields") or []) if isinstance(f, dict)]
    con_fields = [f for f in (ctx.cfg.get("contactFields") or []) if isinstance(f, dict)]
    for f in cfg_fields:
        if f.get("k") != "close_status" and see(f):
            out["c:" + str(f["k"])] = Def(_cft(f), one=f"{D} -> 'custom' -> {_lit(f['k'])}")
    reg_l = {str(f.get("k")) for f in cfg_fields}
    reg_c = {str(f.get("k")) for f in con_fields}
    X = fieldscan.kinds()
    for k, t in sorted((X.get("cust") or {}).items()):
        if k in reg_l or k == "close_status":
            continue
        p = f"{D} -> 'custom' -> {_lit(k)}"
        out["c:" + k] = Def(_xt(t), many=_list_of(p)) if t == "list" else Def(_xt(t), one=p)
    for k, t in sorted((X.get("lead") or {}).items()):
        p = f"{D} -> {_lit(k)}"
        out["x:" + k] = Def(_xt(t), many=_list_of(p)) if t == "list" else Def(_xt(t), one=p)
    out["cname"] = Def("text", many=_con("c -> 'name'"))
    out["ctitle"] = Def("text", many=_con("c -> 'title'"))
    out["cemail"] = Def("text", many=_con_items("email", "otherEmails"))
    out["cphone"] = Def("text", many=_con_items("phone", "otherPhones"), ph=True)
    out["cophone"] = Def("text", many=_con_items("otherPhones"), ph=True)
    out["coemail"] = Def("text", many=_con_items("otherEmails"))
    out["clinks"] = Def("text", many=f"SELECT i AS x FROM {CONTACTS}, jsonb_array_elements({_items_arr(URLS)}) i WHERE crm_truthy(i)")
    for f in con_fields:
        if see(f):
            out["cc:" + str(f["k"])] = Def(_cft(f), many=_con(f"c -> 'custom' -> {_lit(f['k'])}"))
    for k, t in sorted((X.get("ccust") or {}).items()):
        if k not in reg_c:
            out["cc:" + k] = Def(_xt(t), many=_con_flat(f"c -> 'custom' -> {_lit(k)}"))
    for k, t in sorted((X.get("con") or {}).items()):
        out["cx:" + k] = Def(_xt(t), many=_con_flat(f"c -> {_lit(k)}"))
    return out


# ---- old fixed filters -> rules (index.html: normF) ----

def norm_filter(f):
    f = f if isinstance(f, dict) else {}

    def has(k):
        return f.get(k) not in (None, "")

    R_ = []
    if has("status"):
        R_.append({"f": "status", "op": "empty"} if f["status"] == "_none" else {"f": "status", "op": "any", "v": [f["status"]]})
    if has("stage"):
        R_.append({"f": "stage", "op": "any", "v": [f["stage"]]})
    if has("owner"):
        R_.append({"f": "owner", "op": "empty"} if f["owner"] == "_none" else {"f": "owner", "op": "any", "v": [f["owner"]]})
    if has("tag"):
        R_.append({"f": "tags", "op": "any", "v": [f["tag"]]})
    if has("source"):
        R_.append({"f": "source", "op": "any", "v": [f["source"]]})
    if has("contacted"):
        R_.append({"f": "lastContact", "op": "never"} if f["contacted"] == "never"
                  else {"f": "lastContact", "op": "notlast", "v": _js_str(f["contacted"])})
    if has("task"):
        R_.append({"f": "task", "op": "open" if f["task"] == "any" else f["task"]})
    if has("vmin") and has("vmax"):
        R_.append({"f": "value", "op": "between", "v": _js_str(f["vmin"]), "v2": _js_str(f["vmax"])})
    elif has("vmin"):
        R_.append({"f": "value", "op": "gte", "v": _js_str(f["vmin"])})
    elif has("vmax"):
        R_.append({"f": "value", "op": "lte", "v": _js_str(f["vmax"])})
    mode = "or" if f.get("mode") == "or" else "and"
    rules = json.loads(json.dumps(f["rules"])) if isinstance(f.get("rules"), list) else []
    if R_:
        if not rules:
            rules, mode = R_, "and"
        elif mode == "or":
            rules, mode = [*R_, {"g": 1, "mode": "or", "rules": rules}], "and"
        else:
            rules = [*R_, *rules]
    return {"q": f.get("q") or "", "ids": f.get("ids") or "", "mode": mode, "rules": rules}


def _js_str(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _js_float(v):
    """parseFloat(x): the number at the start of the text, else None."""
    m = re.match(r"^\s*([+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?)", _js_str(v))
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


# ---- dates (index.html: periodRange, day) ----

def _local_ms(ctx, y, m, d):
    """Local midnight of y-m-d (day may run past the month end, as new Date(y, m, d) does)."""
    # months may be out of range too: carry into years
    y2, m2 = y + (m - 1) // 12, (m - 1) % 12 + 1
    base = datetime(y2, m2, 1) + timedelta(days=d - 1)
    return base.replace(tzinfo=ctx.zone).timestamp() * 1000


def period_range(ctx, p):
    now = datetime.fromtimestamp(ctx.now_ms / 1000, ctx.zone)
    y, m, d = now.year, now.month, now.day
    q = m - (m - 1) % 3
    wd = now.weekday()  # Monday = 0, as the page counts
    L = lambda Y, M, DD: _local_ms(ctx, Y, M, DD)  # noqa: E731
    today = L(y, m, d)
    if p == "today":
        return today, today + DAY
    if p == "yesterday":
        return today - DAY, today
    if p == "this-week":
        return L(y, m, d - wd), L(y, m, d - wd + 7)
    if p == "last-week":
        return L(y, m, d - wd - 7), L(y, m, d - wd)
    if p == "this-month":
        return L(y, m, 1), L(y, m + 1, 1)
    if p == "last-month":
        return L(y, m - 1, 1), L(y, m, 1)
    if p == "this-quarter":
        return L(y, q, 1), L(y, q + 3, 1)
    if p == "last-quarter":
        return L(y, q - 3, 1), L(y, q, 1)
    if p == "this-year":
        return L(y, 1, 1), L(y + 1, 1, 1)
    if p == "last-year":
        return L(y - 1, 1, 1), L(y, 1, 1)
    return None


def _day(ctx, s):
    """new Date(s + "T00:00").getTime(): local midnight, None when the browser can't read it."""
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)$", _js_str(s))
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return None
    return _local_ms(ctx, y, mo, d)


# ---- the compiler (index.html: cRule, cGroup, matches) ----

class Q:
    """Collects SQL parameters as the condition is built."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.params = []
        self.cat = None

    def p(self, v):
        self.params.append(v)
        return "%s"

    def defs(self):
        if self.cat is None:
            self.cat = catalog(self.ctx)
        return self.cat


def _not_blank(x):
    return f"({x} IS NOT NULL AND {x} <> 'null'::jsonb AND {x} <> '\"\"'::jsonb)"


def _test(q, d, op, r, x):
    """SQL for t(x) of cRule on one jsonb value x, or None when the rule is incomplete (ignored)."""
    ctx = q.ctx
    if op == "nempty":
        if d.t == "date":
            return f"(crm_ms({x}, {_lit(ctx.tz)}) > 0)"
        if d.z:
            return f"({_not_blank(x)} AND coalesce(crm_num({x}), 0) <> 0)"
        if d.fb:  # the page reads x || "": anything falsy is blank
            return f"crm_truthy({x})"
        return _not_blank(x)
    if d.t == "text":
        qs = _js_str(r.get("v")).strip().lower()
        if not qs:
            return None
        dq = re.sub(r"\D", "", qs)
        dig = d.ph and len(dq) >= 3
        Qv = dq if dig else qs
        norm = f"regexp_replace(crm_txt({x}), '\\D', '', 'g')" if dig else f"lower(crm_txt({x}))"
        if op in ("bw", "fw"):
            qw = words(qs)
            if not qw:
                return None
            tail = "([^a-z0-9]|$)" if op == "fw" else ""
            return "(" + " AND ".join(f"(lower(crm_txt({x})) ~ {q.p('(^|[^a-z0-9])' + w + tail)})" for w in qw) + ")"
        if op == "contains":
            return f"(strpos({norm}, {q.p(Qv)}) > 0)"
        if op == "is":
            return f"(regexp_replace({norm}, '^\\s+|\\s+$', '', 'g') = {q.p(Qv)})"
        return None
    if d.t == "num":
        a, b = _js_float(r.get("v")), _js_float(r.get("v2"))
        n = f"coalesce(crm_num({x}), 0)" if d.z else f"(CASE WHEN {_not_blank(x)} THEN crm_num({x}) END)"
        if op == "between":
            if a is None or b is None:
                return None
            return f"coalesce({n} BETWEEN {q.p(min(a, b))} AND {q.p(max(a, b))}, false)"
        if a is None:
            return None
        sym = {"eq": "=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}.get(op)
        return f"coalesce({n} {sym} {q.p(a)}, false)" if sym else None
    if d.t == "date":
        ms = f"crm_ms({x}, {_lit(ctx.tz)})"
        if op == "period":
            rg = period_range(ctx, r.get("v"))
            if not rg:
                return None
            return f"({ms} >= {q.p(rg[0])} AND {ms} < {q.p(rg[1])})"
        if op in ("last", "ago"):
            n = _js_float(r.get("v"))
            if n is None or not n >= 0:
                return None
            c = ctx.now_ms - n * DAY
            return f"({ms} > 0 AND {ms} >= {q.p(c)})" if op == "last" else f"({ms} > 0 AND {ms} < {q.p(c)})"
        a = _day(ctx, r.get("v"))
        b = _day(ctx, r.get("v2")) if op == "between" else a
        if a is None or b is None:
            return None
        if a > b:
            a, b = b, a
        if op == "before":
            return f"({ms} > 0 AND {ms} < {q.p(a)})"
        if op == "after":
            return f"({ms} >= {q.p(a + DAY)})"
        if op in ("on", "between"):
            return f"({ms} >= {q.p(a)} AND {ms} < {q.p(b + DAY)})"
        return None
    if d.t == "choice":
        V = r.get("v") if isinstance(r.get("v"), list) else []
        if not V:
            return None
        k = f"crm_key({x}, {'true' if d.fb else 'false'})"
        S = [v for v in V if isinstance(v, str)]
        sql = f"coalesce({k} = ANY({q.p(S)}::text[]), false)"
        if "_open" in S:
            st = ctx.stages()
            keys = [str(s.get("k")) for s in st if isinstance(s, dict)]
            opens = [str(s.get("k")) for s in st if isinstance(s, dict) and s.get("t") == "open"]
            first_open = bool(st) and isinstance(st[0], dict) and st[0].get("t") == "open"
            sql = (f"({sql} OR (CASE WHEN {k} IS NOT NULL AND {k} = ANY({q.p(keys)}::text[]) "
                   f"THEN {k} = ANY({q.p(opens)}::text[]) ELSE {'true' if first_open else 'false'} END))")
        return sql
    return None


def _rule(q, r):
    if not isinstance(r, dict) or not r.get("f"):
        return None
    d = q.defs().get(r["f"])
    if not d:
        return None
    op = r.get("op")
    if d.t == "task":
        if op == "overdue":
            return (f"EXISTS (SELECT 1 {_open_tasks()} AND jsonb_typeof(t.data -> 'due') = 'string' "
                    f"AND t.data ->> 'due' <> '' AND (t.data ->> 'due') COLLATE \"C\" < {q.p(q.ctx.today())})")
        if op == "none":
            return f"NOT EXISTS (SELECT 1 {_open_tasks()})"
        return f"EXISTS (SELECT 1 {_open_tasks()})"
    neg = False
    if op in FNEG:
        op, neg = FNEG[op], True
    if d.many:
        t = _test(q, d, op, r, "s.x")
        if t is None:
            return None
        p = f"EXISTS (SELECT 1 FROM ({d.many}) s WHERE {t})"
        if d.t == "choice":  # an empty list counts as one blank value
            blank = _test(q, d, op, r, "'\"\"'::jsonb")
            p = f"({p} OR (NOT EXISTS (SELECT 1 FROM ({d.many}) s0) AND {blank}))"
    else:
        p = _test(q, d, op, r, d.one)
        if p is None:
            return None
    return f"(NOT coalesce({p}, false))" if neg else f"coalesce({p}, false)"


def _group(q, rules, mode):
    parts = []
    for r in rules or []:
        s = _group(q, r.get("rules"), r.get("mode")) if isinstance(r, dict) and r.get("g") else _rule(q, r)
        if s:
            parts.append(s)
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0]
    return "(" + (" OR " if mode == "or" else " AND ").join(parts) + ")"


def _like(s):
    return "%" + s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def compile_filter(ctx, f, q=None):
    """(SQL condition on the lead rows, params) for a filter; ("TRUE", []) when it picks every lead."""
    q = q or Q(ctx)
    n = norm_filter(f)
    parts = []
    s = str(n["q"]).lower()
    if s:
        # the search text is kept on each lead (column hay, migration 0008); a person with custom fields they may not
        # see has those left out again on the leads that match (hay holds every field)
        hay = f"{R}.hay LIKE {q.p(_like(s))}"
        if ctx.hide_lead or ctx.hide_con:
            hay = (f"({hay} AND crm_hay({D}, {q.p(ctx.hide_lead)}::text[], {q.p(ctx.hide_con)}::text[]) "
                   f"LIKE {q.p(_like(s))})")
        parts.append(f"({hay} OR {R}.rid IN (SELECT a.lead_id FROM core_record a WHERE a.collection = 'activities' "
                     f"AND a.lead_id <> '' AND lower(a.data ->> 'text') LIKE {q.p(_like(s))}))")
    if n["ids"]:
        parts.append(f"{R}.rid = ANY({q.p(str(n['ids']).split(','))}::text[])")
    if isinstance(f, dict) and f.get("hid"):
        # a lead link (#lead-<id>) has odd characters in the id turned into "-" (index.html: hid)
        parts.append(f"regexp_replace({R}.rid, '[^A-Za-z0-9-]', '-', 'g') = {q.p(str(f['hid']))}")
    g = _group(q, n["rules"], n["mode"])
    if g:
        parts.append(g)
    return (" AND ".join(parts) if parts else "TRUE"), q.params


# ---- sorting (index.html: sortVal) ----

def _names_map():
    return {str(u.id): u.display_name for u in User.objects.all()}


def sort_expr(ctx, k, q):
    """A jsonb SQL value to sort by: numbers before text never mix within a column; blank ("" / null) goes last."""
    P = f"({_contacts_arr()} -> 0)"
    low = lambda x: f"to_jsonb(lower(crm_txt({x})))"  # noqa: E731
    orz = lambda x: f"(CASE WHEN crm_truthy({x}) THEN {x} ELSE '0'::jsonb END)"  # noqa: E731
    ors = lambda x: f"to_jsonb(CASE WHEN crm_truthy({x}) THEN crm_txt({x}) ELSE '' END)"  # noqa: E731
    numtxt = lambda x: f"(CASE WHEN jsonb_typeof({x}) = 'number' THEN {x} ELSE {low(x)} END)"  # noqa: E731
    joined = lambda sql, lower=True: f"to_jsonb({'lower' if lower else ''}(coalesce((SELECT string_agg(crm_txt(z.x), ',' ORDER BY z.o) FROM ({sql}) z), '')))"  # noqa: E731
    lowor = lambda x: f"to_jsonb(lower(CASE WHEN crm_truthy({x}) THEN crm_txt({x}) ELSE '' END))"  # noqa: E731
    CO = f"jsonb_array_elements({_contacts_arr()}) WITH ORDINALITY q(c, ci)"

    def con_ord(*keys):  # contacts' values in the page's order (contact by contact), with an order column o
        parts = []
        for j, key in enumerate(keys):
            if key in ("phone", "email", "name"):
                parts.append(f"SELECT c -> '{key}' AS v, {j}::bigint AS j, 0::bigint AS n")
            else:
                parts.append(f"SELECT i, {j}::bigint, n FROM jsonb_array_elements({_items_arr('c -> ' + _lit(key))}) WITH ORDINALITY w(i, n)")
        return f"SELECT z.v AS x, ARRAY[ci, z.j, z.n] AS o FROM {CO}, LATERAL ({' UNION ALL '.join(parts)}) z(v, j, n)"

    def nm(x):
        return (f"to_jsonb(lower(CASE WHEN crm_key({x}, true) = 'ai' THEN '🤖 AI agent' "
                f"WHEN crm_truthy({x}) THEN coalesce({q.p(json.dumps(_names_map()))}::jsonb ->> crm_txt({x}), 'Teammate') "
                f"ELSE 'Unassigned' END))")

    if k.startswith("x:"):
        return numtxt(f"{D} -> {_lit(k[2:])}")
    if k.startswith("cx:"):
        return low(f"{P} -> {_lit(k[3:])}")
    if k.startswith("c:"):
        return numtxt(f"{D} -> 'custom' -> {_lit(k[2:])}")
    if k.startswith("cc:"):
        return low(f"{P} -> 'custom' -> {_lit(k[3:])}")
    simple = {
        "ophones": lambda: joined(f"SELECT x, o FROM ({con_ord('phone', 'otherPhones')}) a WHERE crm_truthy(x) AND x IS DISTINCT FROM {P} -> 'phone'", False),
        "oemails": lambda: joined(f"SELECT x, o FROM ({con_ord('email', 'otherEmails')}) a WHERE crm_truthy(x) AND x IS DISTINCT FROM {P} -> 'email'"),
        "links": lambda: joined(f"SELECT x, o FROM ({con_ord('urls')}) a WHERE crm_truthy(x)"),
        "cnames": lambda: joined(con_ord("name")),
        "wonAt": lambda: orz(f"{D} -> 'wonAt'"),
        "closeId": lambda: ors(f"{D} -> 'closeId'"),
        "status": lambda: low(STATUS),
        "title": lambda: lowor(f"{P} -> 'title'"),
        "source": lambda: lowor(f"{D} -> 'source'"),
        "created": lambda: orz(f"{D} -> 'createdAt'"),
        "updated": lambda: orz(f"{D} -> 'updatedAt'"),
        "ncontacts": lambda: f"to_jsonb(jsonb_array_length({_contacts_arr()}))",
        "contact": lambda: lowor(f"{P} -> 'name'"),
        "phone": lambda: ors(f"{P} -> 'phone'"),
        "email": lambda: lowor(f"{P} -> 'email'"),
        "stage": lambda: f"coalesce({q.p(json.dumps({str(s.get('k')): i for i, s in enumerate(ctx.stages()) if isinstance(s, dict)}))}::jsonb -> crm_key({D} -> 'stage', false), '-1'::jsonb)",
        "value": lambda: f"to_jsonb(coalesce(crm_num({D} -> 'value'), 0))",
        "owner": lambda: nm(f"{D} -> 'owner'"),
        "tags": lambda: joined(f"SELECT i AS x, n AS o FROM jsonb_array_elements({_items_arr(TAGS)}) WITH ORDINALITY w(i, n)", False),
        "lastContact": lambda: orz(f"{D} -> 'lastContact'"),
        "lastCall": lambda: f"coalesce({META} -> 'call', '0'::jsonb)",
        "lastEmail": lambda: f"coalesce({META} -> 'email', '0'::jsonb)",
        "emailOpened": lambda: f"coalesce({META} -> 'open', '0'::jsonb)",
        "next": lambda: f"coalesce({NEXT_DUE}, '\"9999\"'::jsonb)",
        "name": lambda: lowor(f"{D} -> 'name'"),
    }
    for kk in ("url", "address", "desc"):
        simple[kk] = (lambda kk=kk: lowor(f"{D} -> '{kk}'"))
    for kk in ("street", "city", "state", "zip"):
        simple[kk] = (lambda kk=kk: f"to_jsonb(lower(CASE WHEN crm_truthy({D} -> '{kk}') THEN crm_txt({D} -> '{kk}') ELSE '' END))")
    if k == "createdBy":
        return f"(CASE WHEN crm_truthy({D} -> 'createdBy') THEN {nm(D + " -> 'createdBy'")} ELSE '\"\"'::jsonb END)"
    if simple.get(k):
        return simple[k]()
    return orz(f"{D} -> {_lit(k)}")


def order_by(direction):
    """ORDER BY for rows that carry their sort value as sv (see sort_expr)."""
    dr = "DESC" if direction < 0 else "ASC"
    return (f"(sv IS NULL OR sv = 'null'::jsonb OR sv = '\"\"'::jsonb) ASC, "
            f"(CASE WHEN jsonb_typeof(sv) = 'number' THEN (sv #>> '{{}}')::float8 END) {dr} NULLS LAST, "
            f"(CASE WHEN jsonb_typeof(sv) <> 'number' THEN crm_txt(sv) END) COLLATE \"C\" {dr} NULLS LAST, rid ASC")


def _sorted_rids(ctx, qs, sort, direction, limit=None, offset=0, with_total=False):
    """Matching rids in sort order (one page when limit is given). with_total: (total, rids), counted in the same
    pass over the leads."""
    oq = Q(ctx)
    e = sort_expr(ctx, sort, oq)
    inner, params = qs.annotate(sv=RawSQL(e, oq.params)).values_list("rid", "sv").query.sql_with_params()
    sql = f"SELECT z.rid{', count(*) OVER ()' if with_total else ''} FROM ({inner}) z(rid, sv) ORDER BY {order_by(direction)}"
    params = list(params)
    if limit is not None:
        sql += " LIMIT %s OFFSET %s"
        params += [int(limit), int(offset)]
    with connection.cursor() as c:
        c.execute(sql, params)
        rows = c.fetchall()
    rids = [r[0] for r in rows]
    if not with_total:
        return rids
    return (rows[0][1] if rows else (qs.count() if offset else 0)), rids


# ---- running queries ----

def visible_leads(user):
    return access.visible(user, "leads")


def matching(ctx, f, q=None):
    """The person's leads that match the filter, as a queryset."""
    q = q or Q(ctx)
    where, params = compile_filter(ctx, f, q)
    qs = visible_leads(ctx.user)
    if where != "TRUE":
        qs = qs.extra(where=[where], params=params)
    return qs


def page(ctx, f, sort="updatedAt", direction=-1, offset=0, limit=100):
    """(total, [rid, ...]) for one page of the sorted, filtered list."""
    return _sorted_rids(ctx, matching(ctx, f), sort or "updatedAt", direction, limit, offset, with_total=True)


def all_ids(ctx, f, sort=None, direction=-1):
    """Every matching rid (sorted when sort is given)."""
    qs = matching(ctx, f)
    if not sort:
        return list(qs.values_list("rid", flat=True))
    return _sorted_rids(ctx, qs, sort, direction)


def data_stamp():
    """Changes whenever leads, tasks or activity change (or are deleted): cached answers are kept only while it holds."""
    from django.db.models import Count, Max
    from .models import Gone, Record
    r = Record.objects.filter(collection__in=["leads", "tasks", "activities"]).aggregate(m=Max("updated_at"), n=Count("id"))
    g = Gone.objects.aggregate(m=Max("at"))["m"]
    return f"{r['m']}|{r['n']}|{g}"


def counts(ctx, filters, stamp=None):
    """{key: number of the person's leads matching filters[key]}. Counted in one pass over the leads; an answer is
    reused for a minute while nothing changes (the Lead Groups list asks again on every screen refresh)."""
    from django.core.cache import cache
    if not filters:
        return {}
    stamp = stamp or data_stamp()
    tag = f"{ctx.user.id}|{ctx.tz}|{int(ctx.now_ms // 60000)}|{stamp}|{json.dumps(ctx.cfg, sort_keys=True, default=str)[:2000]}"
    out, todo = {}, {}
    for key, f in filters.items():
        ck = "lq:" + hashlib.sha1((tag + json.dumps(f, sort_keys=True, default=str)).encode()).hexdigest()
        hit = cache.get(ck)
        if hit is None:
            todo[key] = (f, ck)
        else:
            out[key] = hit
    if todo:
        got = _count_now(ctx, {k: f for k, (f, _) in todo.items()})
        for k, (_, ck) in todo.items():
            out[k] = got[k]
            cache.set(ck, got[k], 60)
    return out


def _count_now(ctx, filters):
    q = Q(ctx)
    cols, keys = [], []
    for key, f in filters.items():
        where, _ = compile_filter(ctx, f, q)
        cols.append(f"count(*) FILTER (WHERE {where})")
        keys.append(key)
    base_sql, base_params = visible_leads(ctx.user).values("id").query.sql_with_params()
    sql = f"SELECT {', '.join(cols)} FROM core_record WHERE {R}.id IN ({base_sql})"
    with connection.cursor() as c:
        c.execute(sql, [*q.params, *base_params])
        row = c.fetchone()
    return dict(zip(keys, row))


# ---- whole-list numbers the page used to work out from every lead ----

def _stage_sql(ctx, q):
    """The stage a lead shows under (stg(l.stage).k): its own when it is one of the stages, else the first stage."""
    keys = [str(s.get("k")) for s in ctx.stages() if isinstance(s, dict)]
    k = f"crm_key({D} -> 'stage', false)"
    return f"(CASE WHEN {k} = ANY({q.p(keys)}::text[]) THEN {k} ELSE {q.p(keys[0] if keys else '')} END)"


def _type_keys(ctx, t):
    return [str(s.get("k")) for s in ctx.stages() if isinstance(s, dict) and s.get("t") == t]


VAL = f"coalesce(crm_num({D} -> 'value'), 0)"


def _run(sql, params):
    with connection.cursor() as c:
        c.execute(sql, params)
        return c.fetchall()


def summary(ctx, since=None, f=None):
    """Totals for the header, Reports and Settings, over the person's leads (those matching f when given). About 2-3 s
    at 100,000 leads, so an answer is reused for a minute while nothing changes."""
    from django.core.cache import cache
    tag = f"lqs:{ctx.user.id}|{ctx.tz}|{int(ctx.now_ms // 60000)}|{data_stamp()}|{since}|{json.dumps(f, sort_keys=True, default=str)}|{json.dumps(ctx.cfg, sort_keys=True, default=str)[:2000]}"
    ck = "lqs:" + hashlib.sha1(tag.encode()).hexdigest()
    hit = cache.get(ck)
    if hit is None:
        hit = _summary(ctx, since, f)
        cache.set(ck, hit, 60)
    return hit


def _summary(ctx, since=None, f=None):
    qs = matching(ctx, f) if f else visible_leads(ctx.user)
    id_sql, id_params = qs.values("id").query.sql_with_params()
    W = f"{R}.id IN ({id_sql})"
    now = datetime.fromtimestamp(ctx.now_ms / 1000, ctx.zone)
    m0 = _local_ms(ctx, now.year, now.month, 1)
    q = Q(ctx)
    st = _stage_sql(ctx, q)
    opens, wons = _type_keys(ctx, "open"), _type_keys(ctx, "won")
    since = float(since) if since is not None else 0.0
    owner = f"crm_key({D} -> 'owner', true)"
    sql = (f"SELECT {st} AS st, {owner} AS ow, count(*), sum({VAL}), "
           f"count(*) FILTER (WHERE coalesce(crm_num({D} -> 'createdAt'), 0) >= %s), "
           f"count(*) FILTER (WHERE coalesce(crm_num({D} -> 'wonAt'), 0) >= %s), "
           f"sum({VAL}) FILTER (WHERE coalesce(crm_num({D} -> 'wonAt'), 0) >= %s), "
           f"sum({VAL}) FILTER (WHERE coalesce(crm_num({D} -> 'wonAt'), 0) >= %s), "
           f"sum(coalesce(crm_num({META} -> 'n'), 0)) "
           f"FROM core_record WHERE {W} GROUP BY 1, 2")
    rows = _run(sql, [*q.params, since, since, since, m0, *id_params])
    out = {"total": 0, "stages": {}, "owners": {}, "open": {"n": 0, "value": 0}, "wonMonth": 0,
           "newLeads": 0, "won": {"n": 0, "value": 0}, "acts": 0}
    for stg, ow, n, val, new_n, won_n, won_v, won_m, acts in rows:
        val, won_v, won_m = float(val or 0), float(won_v or 0), float(won_m or 0)
        out["total"] += n
        out["acts"] += int(acts or 0)
        out["newLeads"] += new_n
        s = out["stages"].setdefault(stg, {"n": 0, "value": 0})
        s["n"] += n
        s["value"] += val
        o = out["owners"].setdefault(ow or "", {"open": 0, "val": 0, "won": 0, "wonN": 0, "n": 0})
        o["n"] += n
        if stg in opens:
            out["open"]["n"] += n
            out["open"]["value"] += val
            o["open"] += n
            o["val"] += val
        if stg in wons:
            out["wonMonth"] += won_m
            out["won"]["n"] += won_n
            out["won"]["value"] += won_v
            o["won"] += won_v
            o["wonN"] += won_n
    out["statuses"] = dict(_run(f"SELECT crm_txt({STATUS}), count(*) FROM core_record WHERE {W} AND crm_truthy({STATUS}) GROUP BY 1",
                                list(id_params)))
    out["tags"] = sorted({t for (t,) in _run(f"SELECT DISTINCT i #>> '{{}}' FROM core_record, jsonb_array_elements({_items_arr(TAGS)}) i "
                                              f"WHERE {W} AND jsonb_typeof(i) = 'string'", list(id_params))})
    out["sources"] = sorted({s for (s,) in _run(f"SELECT DISTINCT {D} ->> 'source' FROM core_record WHERE {W} "
                                                 f"AND jsonb_typeof({D} -> 'source') = 'string' AND {D} ->> 'source' <> ''", list(id_params))})
    out["people"] = sorted({p for (p,) in _run(f"SELECT DISTINCT crm_key({D} -> 'createdBy', true) FROM core_record WHERE {W}", list(id_params)) if p}
                           | {o for o in out["owners"] if o})
    used_l = _run(f"SELECT k, count(*) FROM core_record, jsonb_each(CASE WHEN jsonb_typeof({D} -> 'custom') = 'object' "
                  f"THEN {D} -> 'custom' ELSE '{{}}' END) e(k, v) WHERE {W} AND v <> '\"\"'::jsonb GROUP BY k", list(id_params))
    used_c = _run(f"SELECT k, count(DISTINCT {R}.id) FROM core_record, jsonb_array_elements({_contacts_arr()}) c, "
                  f"jsonb_each(CASE WHEN jsonb_typeof(c -> 'custom') = 'object' THEN c -> 'custom' ELSE '{{}}' END) e(k, v) "
                  f"WHERE {W} AND v <> '\"\"'::jsonb GROUP BY k", list(id_params))
    out["used"] = {"lead": dict(used_l), "contact": dict(used_c)}
    return out


def board(ctx, f, per=150):
    """The Pipeline board: for each stage the number of matching leads, their value, and the most recently updated
    `per` of them (newest first)."""
    qs = matching(ctx, f)
    q = Q(ctx)
    st = _stage_sql(ctx, q)
    inner, params = qs.annotate(st=RawSQL(st, q.params), upd=RawSQL(f"coalesce(crm_num({D} -> 'updatedAt'), 0)", []),
                                val=RawSQL(VAL, [])).values_list("rid", "st", "upd", "val").query.sql_with_params()
    sql = (f"SELECT rid, st, n, v FROM (SELECT rid, st, row_number() OVER (PARTITION BY st ORDER BY upd DESC, rid) AS rn, "
           f"count(*) OVER (PARTITION BY st) AS n, sum(val) OVER (PARTITION BY st) AS v FROM ({inner}) z(rid, st, upd, val)) y "
           f"WHERE rn <= %s ORDER BY st, rn")
    out = {}
    for rid, stg, n, v in _run(sql, [*params, int(per)]):
        s = out.setdefault(stg, {"n": n, "value": float(v or 0), "ids": []})
        s["ids"].append(rid)
    return out


def slim(ctx):
    """Every lead the person can see, cut down to what matching needs (import duplicates, Find duplicates, email
    address lookups): id, name, address parts and the contacts' names, emails and phones. JSON text made by Postgres."""
    qs = visible_leads(ctx.user)
    id_sql, id_params = qs.values("id").query.sql_with_params()
    con = ("jsonb_strip_nulls(jsonb_build_object('name', c -> 'name', 'email', c -> 'email', 'otherEmails', c -> 'otherEmails', "
           "'phone', c -> 'phone', 'otherPhones', c -> 'otherPhones'))")
    obj = (f"jsonb_strip_nulls(jsonb_build_object('id', {R}.rid, 'name', {D} -> 'name', 'street', {D} -> 'street', 'zip', {D} -> 'zip', "
           f"'address', {D} -> 'address', 'city', {D} -> 'city', 'stage', {D} -> 'stage', 'owner', {D} -> 'owner', "
           f"'updatedAt', {D} -> 'updatedAt', 'contacts', (SELECT coalesce(jsonb_agg({con}), '[]'::jsonb) "
           f"FROM jsonb_array_elements({_contacts_arr()}) c)))")
    rows = _run(f"SELECT coalesce(string_agg(({obj})::text, ','), '') FROM core_record WHERE {R}.id IN ({id_sql})", list(id_params))
    return "[" + (rows[0][0] or "") + "]"
