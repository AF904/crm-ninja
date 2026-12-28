"""Import from Close (close.com) with a Close API key: lead statuses, lead custom fields (added to Settings, with
their values filled in on leads brought over before), email and text templates (with
attachments), and lead Smart Views as Lead Groups. A Smart View that only picks one lead status becomes a
live Lead Group (a Status filter); any other becomes a fixed list of its leads. Leads in a Smart View that
aren't in CRM Ninja yet can be brought over at the same time, for live groups as well as fixed lists.

Runs in a background thread; progress is kept in Config(key="closeimport").data so the Admin screen can show it."""
import base64
import json
import os
import re
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid

from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

API = "https://api.close.com/api/v1"
TIMEOUT = 60


class CloseError(Exception):
    pass


# ---------- Close API ----------
def _req(key, method, path, body=None, raw=False):
    url = path if path.startswith("http") else API + path
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(5):
        req = urllib.request.Request(url, data=data, method=method)
        # Unredirected: file downloads redirect to Close's storage, which refuses a request that still carries our key.
        req.add_unredirected_header("Authorization", "Basic " + base64.b64encode(f"{key}:".encode()).decode())
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                b = r.read()
                return b if raw else json.loads(b or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 429:  # rate limited: wait as Close asks
                try:
                    wait = float(json.loads(e.read() or b"{}").get("error", {}).get("rate_reset", 2))
                except Exception:
                    wait = 2
                time.sleep(min(max(wait, 1), 30))
                continue
            if e.code == 401:
                raise CloseError("Close didn't accept that API key.")
            raise CloseError(f"Close error {e.code}: {e.read().decode(errors='replace')[:200]}")
        except urllib.error.URLError as e:
            if attempt < 4:
                time.sleep(2)
                continue
            raise CloseError(f"Couldn't reach Close: {e.reason}")
    raise CloseError("Close kept asking us to slow down. Try again in a few minutes.")


def get_all(key, path, limit=100):
    out, skip = [], 0
    sep = "&" if "?" in path else "?"
    while True:
        j = _req(key, "GET", f"{path}{sep}_limit={limit}&_skip={skip}")
        data = j.get("data") or []
        out += data
        if not j.get("has_more") or not data:
            return out
        skip += len(data)


SEARCH_WINDOW = 9000  # Close stops paging one search after about 10,000 results


def search_ids(key, saved_search_id, on_page=None):
    """IDs of the leads in a Smart View. Close stops paging a search after about 10,000 results, so a bigger
    Smart View is read oldest first in windows: each window starts again from the creation date of the last
    lead seen, and leads seen twice at the edges are dropped."""
    created = {"type": "regular_field", "object_type": "lead", "field_name": "date_created"}
    ids, seen = [], set()
    windowed, since = False, None
    while True:
        cursor, got, last, new = None, 0, None, 0
        while True:
            queries = [{"type": "object_type", "object_type": "lead"},
                       {"type": "saved_search", "saved_search_id": saved_search_id}]
            if since:
                queries.append({"type": "field_condition", "field": created,
                                "condition": {"type": "moment_range", "on_or_after": {"type": "fixed_utc", "value": since}}})
            body = {"query": {"type": "and", "queries": queries}, "_fields": {"lead": ["id", "date_created"]}, "_limit": 200}
            if windowed:
                body["sort"] = [{"direction": "asc", "field": created}]
            if cursor:
                body["cursor"] = cursor
            j = _req(key, "POST", "/data/search/", body)
            data = j.get("data") or []
            for x in data:
                last = x.get("date_created") or last
                if x["id"] not in seen:
                    seen.add(x["id"])
                    ids.append(x["id"])
                    new += 1
            got += len(data)
            if on_page:
                on_page(len(ids))
            cursor = j.get("cursor")
            if not cursor or not data:
                return ids
            if got >= SEARCH_WINDOW:
                break
        if not windowed:
            windowed = True  # too big for one search: start over, oldest first, in windows
            continue
        if not new or not last or last == since:
            log(f"Smart View {saved_search_id}: stopped at {len(ids)} leads (more than {SEARCH_WINDOW} leads made at the same moment).")
            return ids
        since = last


def check_key(key):
    me = _req(key, "GET", "/me/")
    org = (me.get("organizations") or [{}])[0]
    return {"name": " ".join(x for x in [me.get("first_name"), me.get("last_name")] if x), "org": org.get("name", "")}


# ---------- what a Smart View becomes ----------
class Unsupported(Exception):
    """A part of a Close Smart View search that CRM Ninja filters can't do yet."""


# Close lead fields -> CRM Ninja filter fields (and their filter type)
REGULAR_FIELDS = {
    "display_name": ("name", "text"), "name": ("name", "text"), "description": ("desc", "text"), "url": ("url", "text"),
    "date_created": ("createdAt", "date"), "date_updated": ("updatedAt", "date"),
    "last_outgoing_email_date": ("lastEmail", "date"), "last_call_created": ("lastCall", "date"),
    "last_communication_date": ("lastContact", "date"), "email_last_opened": ("emailOpened", "date"),
}
TEXT_MODES = {"beginning_of_words": ("bw", "nbw"), "full_words": ("fw", "nfw"), "phrase": ("contains", "ncontains"),
              "exact_value": ("is", "isnot")}
PERIODS = {"today", "yesterday", "this-week", "last-week", "this-month", "last-month", "this-quarter", "last-quarter",
           "this-year", "last-year"}


def _period(name):
    p = str(name or "").replace("_", "-")
    if p not in PERIODS:
        raise Unsupported(f"date period {name}")
    return p


def _day(m, end=False):
    """A fixed moment as YYYY-MM-DD, or None when it isn't a fixed date."""
    t = (m or {}).get("type")
    if t in ("fixed_local_date", "fixed_utc", "fixed_local"):
        v = str(m.get("value") or "")[:10]
        if re.match(r"^\d{4}-\d\d-\d\d$", v):
            return v
    return None


def _shift(day, n):
    import datetime as dt
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


def _offset_days(m):
    """Days back for an "N days/weeks/months/years ago" moment, or None."""
    if (m or {}).get("type") != "offset" or m.get("direction", "past") != "past":
        return None
    o = m.get("offset") or {}
    if any(o.get(k) for k in ("hours", "minutes", "seconds")):
        return None
    return (o.get("days") or 0) + 7 * (o.get("weeks") or 0) + 30 * (o.get("months") or 0) + 365 * (o.get("years") or 0)


def _date_rule(key, c, neg):
    t = c.get("type")
    if t == "predefined_relative_date_range":
        return {"f": key, "op": "nperiod" if neg else "period", "v": _period(c.get("value"))}
    if t == "fixed_date_range":
        a, b = c.get("gte"), c.get("lt")
        if a and b:
            r = {"f": key, "op": "between", "v": a[:10], "v2": _shift(b[:10], -1)}
        elif a:
            r = {"f": key, "op": "after", "v": _shift(a[:10], -1)}
        elif b:
            r = {"f": key, "op": "before", "v": b[:10]}
        else:
            raise Unsupported("empty date range")
        return _neg(r) if neg else r
    if t != "moment_range":
        raise Unsupported(f"date condition {t}")
    a, b = c.get("on_or_after"), c.get("before")
    # "this year", "last month"...: start and end of the same period
    pa = (a or {}).get("type") == "start_end_of_predefined_relative_period"
    pb = (b or {}).get("type") == "start_end_of_predefined_relative_period"
    if pa or pb:
        ra, rb = (a or {}).get("range"), (b or {}).get("range")
        if pa and pb and ra == rb and a.get("which", "start") == "start" and b.get("which", "end") == "end":
            return {"f": key, "op": "nperiod" if neg else "period", "v": _period(ra)}
        raise Unsupported("date range across periods")
    da, db = _offset_days(a) if a else None, _offset_days(b) if b else None
    if a and not b and da is not None:
        return {"f": key, "op": "notlast" if neg else "last", "v": str(da)}
    if b and not a and db is not None and not neg:
        return {"f": key, "op": "ago", "v": str(db)}
    fa, fb = _day(a) if a else None, _day(b) if b else None
    if (a and not fa) or (b and not fb) or not (fa or fb):
        raise Unsupported("date range")
    if fa and fb:
        r = {"f": key, "op": "between", "v": fa, "v2": _shift(fb, -1)}
    elif fa:
        r = {"f": key, "op": "after", "v": _shift(fa, -1)}
    else:
        r = {"f": key, "op": "before", "v": fb}
    return _neg(r) if neg else r


def _neg(r):
    """The opposite of a date or number rule that has no "not" operator of its own."""
    return {"g": 1, "mode": "or", "rules": [{"f": r["f"], "op": "empty"}, *_flip(r)]}


def _flip(r):
    f, op, v, v2 = r["f"], r["op"], r.get("v"), r.get("v2")
    if op == "between":
        if v and len(v) == 10:  # dates
            return [{"f": f, "op": "before", "v": v}, {"f": f, "op": "after", "v": v2}]
        return [{"f": f, "op": "lt", "v": v}, {"f": f, "op": "gt", "v": v2}]
    if op == "after":
        return [{"f": f, "op": "before", "v": _shift(v, 1)}]
    if op == "before":
        return [{"f": f, "op": "after", "v": _shift(v, -1)}]
    inv = {"gt": "lte", "gte": "lt", "lt": "gte", "lte": "gt", "eq": "ne"}
    if op in inv:
        return [{"f": f, "op": inv[op], "v": v}]
    raise Unsupported(f"not {op}")


def _num_rule(key, c, neg):
    if c.get("type") == "number":
        r = {"f": key, "op": "ne" if neg else "eq", "v": str(c.get("value"))}
        return r
    if c.get("type") != "number_range":
        raise Unsupported(f"number condition {c.get('type')}")
    lo = [(k, c[k]) for k in ("gt", "gte") if c.get(k) is not None]
    hi = [(k, c[k]) for k in ("lt", "lte") if c.get(k) is not None]
    parts = [{"f": key, "op": k, "v": str(v)} for k, v in lo + hi]
    if not parts:
        raise Unsupported("empty number range")
    if neg:
        flipped = [x for p in parts for x in _flip(p)]
        return {"g": 1, "mode": "or", "rules": [{"f": key, "op": "empty"}, *flipped]}
    return parts[0] if len(parts) == 1 else {"g": 1, "mode": "and", "rules": parts}


def _field(fd, defs):
    t = fd.get("type")
    if t == "custom_field":
        f = (defs or {}).get(fd.get("custom_field_id"))
        if not f:
            raise Unsupported("a custom field that isn't in Close anymore")
        typ = {"number": "num", "date": "date", "select": "choice"}.get(_ftype(f), "text")
        return "c:" + field_key(f.get("name")), typ
    if t == "regular_field":
        name = fd.get("field_name")
        if name == "status_id":
            return "status", "status"
        if name == "num_email_opens":
            return "emailOpened", "opens"
        if name in REGULAR_FIELDS:
            return REGULAR_FIELDS[name]
        raise Unsupported(f"lead field {name}")
    raise Unsupported(f"field type {t}")


def _cond(q, neg, status_names, defs):
    key, typ = _field(q.get("field") or {}, defs)
    c = q.get("condition") or {}
    ct = c.get("type")
    if ct == "exists":
        return {"f": key, "op": "empty" if neg else "nempty"}
    if typ == "status":
        if ct != "reference" or not c.get("object_ids"):
            raise Unsupported(f"status condition {ct}")
        names = []
        for i in c["object_ids"]:
            if i not in status_names:
                raise Unsupported("a lead status that isn't in Close anymore")
            if status_names[i] not in names:
                names.append(status_names[i])
        return {"f": "status", "op": "none" if neg else "any", "v": names}
    if typ == "opens":
        # CRM Ninja knows when an email was opened, not how many times: "more than 0 opens" = opened
        if ct == "number_range":
            if (c.get("gt") == 0 or c.get("gte") == 1) and not any(c.get(k) is not None for k in ("lt", "lte")):
                return {"f": key, "op": "empty" if neg else "nempty"}
            if (c.get("lt") == 1 or c.get("lte") == 0) and not any(c.get(k) is not None for k in ("gt", "gte")):
                return {"f": key, "op": "nempty" if neg else "empty"}
        raise Unsupported("a number of email opens other than \"opened\" / \"never opened\"")
    if typ == "text":
        if ct == "text":
            ops = TEXT_MODES.get(c.get("mode"))
            if not ops or not str(c.get("value") or "").strip():
                raise Unsupported(f"text match {c.get('mode')}")
            return {"f": key, "op": ops[1] if neg else ops[0], "v": str(c["value"])}
        if ct in ("term", "multiple_text"):
            vals = [str(v) for v in c.get("values") or [] if str(v).strip()]
            if not vals:
                raise Unsupported("empty value list")
            op = TEXT_MODES.get(c.get("mode"), ("is", "isnot"))[1 if neg else 0]
            rs = [{"f": key, "op": op, "v": v} for v in vals]
            return rs[0] if len(rs) == 1 else {"g": 1, "mode": "and" if neg else "or", "rules": rs}
        raise Unsupported(f"text condition {ct}")
    if typ == "choice":
        if ct in ("term", "text"):
            vals = c.get("values") if ct == "term" else [c.get("value")]
            vals = [str(v) for v in vals or [] if v not in (None, "")]
            if vals:
                return {"f": key, "op": "none" if neg else "any", "v": vals}
        raise Unsupported(f"choice condition {ct}")
    if typ == "num":
        return _num_rule(key, c, neg)
    if typ == "date":
        return _date_rule(key, c, neg)
    raise Unsupported(f"condition {ct}")


def _conv(q, neg, status_names, defs):
    """One Close query node -> a CRM Ninja rule or group, or None when it adds nothing (the "leads" part)."""
    if not isinstance(q, dict):
        raise Unsupported("an empty search")
    if q.get("negate"):
        neg = not neg
    t = q.get("type")
    if t == "negate":
        return _conv(q.get("query"), not neg, status_names, defs)
    if t == "object_type":
        if q.get("object_type") != "lead" or neg:
            raise Unsupported(f"object type {q.get('object_type')}")
        return None
    if t == "match_all" and not neg:
        return None
    if t in ("and", "or"):
        mode = t if not neg else ("or" if t == "and" else "and")  # NOT (A and B) = NOT A or NOT B
        rs = [r for r in (_conv(x, neg, status_names, defs) for x in q.get("queries") or []) if r is not None]
        if not rs:
            return None
        if len(rs) == 1:
            return rs[0]
        return {"g": 1, "mode": mode, "rules": rs}
    if t == "field_condition":
        return _cond(q, neg, status_names, defs)
    raise Unsupported({"has_related": "a condition on related records (contacts, activities, opportunities, imports)",
                       "text": "a full-text search", "saved_search": "another Smart View",
                       "any_of_saved_search": "other Smart Views", "id": "a list of picked leads",
                       "in_status": "time spent in a status"}.get(t, f"search part {t}"))


def view_query(v):
    """A Close Smart View's structured search. Close's API keeps it in "s_query" ({"query": ..., "sort": ...,
    "results_limit": ...}); "query" there is only the plain-text form of the same search."""
    sq = v.get("s_query")
    if isinstance(sq, dict):
        return sq.get("query") if isinstance(sq.get("query"), dict) and "type" not in sq else sq
    q = v.get("query")
    return q if isinstance(q, dict) else None


def close_filter(query, status_names, defs):
    """A Close Smart View search as a live CRM Ninja Lead Group filter: {"q", "ids", "mode", "rules"}.
    Raises Unsupported(reason) when a part of it can't be matched, so the caller can keep a fixed list instead."""
    r = _conv(query, False, status_names, defs)
    if r is None:
        rules, mode = [], "and"
    elif r.get("g"):
        rules, mode = r["rules"], r["mode"]
    else:
        rules, mode = [r], "and"
    if not rules:
        raise Unsupported("a search with no conditions")
    return {"q": "", "ids": "", "mode": mode, "rules": rules}


# ---------- Close lead -> CRM Ninja lead ----------
def field_key(name):
    s = (name or "").lower().replace("#", "num")
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return "close_" + (s or "field")


def contact_from_close(c):
    """Every phone and email on a Close contact. phoneTypes keeps Close's label (office, mobile, home, fax...) per number."""
    phones = [p.get("phone") for p in c.get("phones") or [] if p.get("phone")]
    emails = [e.get("email") for e in c.get("emails") or [] if e.get("email")]
    types = {p["phone"]: p.get("type") for p in c.get("phones") or [] if p.get("phone") and p.get("type") and p.get("type") != "other"}
    out = {"name": c.get("name") or "", "title": c.get("title") or "", "phone": phones[0] if phones else "",
           "email": emails[0] if emails else "", "otherPhones": phones[1:], "otherEmails": emails[1:],
           "urls": [u.get("url") for u in c.get("urls") or [] if u.get("url")]}
    if types:
        out["phoneTypes"] = types
    return out


def _digits(p):
    d = re.sub(r"\D", "", p or "")
    return d[-10:] if len(d) >= 10 else d


def merge_contacts(data, L):
    """Bring a lead that was imported before up to date with Close's contacts: add numbers, emails, labels and
    contacts it doesn't have yet. Never removes or overwrites anything typed in the CRM. Returns True if it changed."""
    have = [c for c in (data.get("contacts") or []) if isinstance(c, dict)]
    changed = False
    for cc in L.get("contacts") or []:
        new = contact_from_close(cc)
        n_ph = [p for p in [new["phone"]] + new["otherPhones"] if p]
        n_em = [e.lower() for e in [new["email"]] + new["otherEmails"] if e]

        def same(c):
            ph = {_digits(p) for p in [c.get("phone")] + list(c.get("otherPhones") or []) if p}
            em = {e.lower() for e in [c.get("email")] + list(c.get("otherEmails") or []) if e}
            return (new["name"] and (c.get("name") or "").strip().lower() == new["name"].strip().lower()) or \
                (ph & {_digits(p) for p in n_ph}) or (em & set(n_em))
        cur = next((c for c in have if same(c)), None)
        if cur is None:
            have.append(new)
            changed = True
            continue
        ph_have = {_digits(p) for p in [cur.get("phone")] + list(cur.get("otherPhones") or []) if p}
        for p in n_ph:
            if _digits(p) not in ph_have:
                if not cur.get("phone"):
                    cur["phone"] = p
                else:
                    cur["otherPhones"] = list(cur.get("otherPhones") or []) + [p]
                ph_have.add(_digits(p))
                changed = True
        em_have = {e.lower() for e in [cur.get("email")] + list(cur.get("otherEmails") or []) if e}
        for e in [new["email"]] + new["otherEmails"]:
            if e and e.lower() not in em_have:
                if not cur.get("email"):
                    cur["email"] = e
                else:
                    cur["otherEmails"] = list(cur.get("otherEmails") or []) + [e]
                em_have.add(e.lower())
                changed = True
        types = dict(cur.get("phoneTypes") or {})
        for p, t in (new.get("phoneTypes") or {}).items():
            if not any(_digits(k) == _digits(p) for k in types):
                types[p] = t
                changed = True
        if types:
            cur["phoneTypes"] = types
    if changed:
        data["contacts"] = have
    return changed


def close_fields(key):
    """Close's lead custom fields: {cf_id: definition}."""
    return {f["id"]: f for f in get_all(key, "/custom_field/lead/")}


def _ftype(f):
    t = f.get("type")
    if t == "number":
        return "number"
    if t in ("date", "datetime"):
        return "date"
    if t == "choices" and not f.get("accepts_multiple_values"):
        return "select"
    return "text"


def _cval(v, f=None):
    if isinstance(v, list):
        v = ", ".join(map(str, v))
    if f and f.get("type") in ("date", "datetime") and isinstance(v, str):
        v = v[:10]  # the date box takes YYYY-MM-DD
    return v


def custom_values(L, defs=None):
    """A Close lead's custom field values, keyed the way CRM Ninja stores them (close_<name>). Reads both the
    "custom.cf_..." keys and the older "custom" dict keyed by field name."""
    defs = defs or {}
    out = {}
    for k, v in (L.get("custom") or {}).items():
        if v not in (None, "", []):
            out[field_key(k)] = _cval(v)
    for k, v in L.items():
        if k.startswith("custom.cf_") and v not in (None, "", []):
            f = defs.get(k[len("custom."):])
            if f:
                out[field_key(f.get("name"))] = _cval(v, f)
    return out


def fill_custom(data, L, defs=None):
    """Fill in custom values the lead doesn't have yet. Never overwrites what's there. Returns True if it changed."""
    cur = dict(data.get("custom") or {})
    changed = False
    for k, v in custom_values(L, defs).items():
        if cur.get(k) in (None, "", []):
            cur[k] = v
            changed = True
    if changed:
        data["custom"] = cur
    return changed


def sync_field_defs(defs):
    """Add Close's lead custom fields to Settings > Custom fields. Fields already there keep their name, type,
    visibility and options (new dropdown choices are added). Returns (added, total)."""
    from .models import Config
    cfg, _ = Config.objects.get_or_create(key="main", defaults={"data": {}})
    d = dict(cfg.data or {})
    have = [dict(f) for f in d.get("fields") or [] if isinstance(f, dict)]
    by_k = {f.get("k"): f for f in have}
    added = 0
    for f in defs.values():
        k = field_key(f.get("name"))
        typ = _ftype(f)
        cur = by_k.get(k)
        if cur is None:
            nf = {"k": k, "n": f.get("name") or k, "type": typ}
            if typ == "select":
                nf["options"] = list(f.get("choices") or [])
            have.append(nf)
            by_k[k] = nf
            added += 1
        elif cur.get("type") == "select" and typ == "select":
            opts = list(cur.get("options") or [])
            opts += [c for c in f.get("choices") or [] if c not in opts]
            cur["options"] = opts
    d["fields"] = have
    cfg.data = d
    cfg.save(update_fields=["data"])
    return added, len(defs)


def backfill_custom(key, defs, by_close):
    """Fill in Close custom field values on every lead brought over from Close before. Returns leads changed."""
    from .models import Record
    ids = list(by_close)
    flds = ",".join(["id", "custom"] + ["custom." + i for i in defs])
    changed = 0
    for j in range(0, len(ids), 100):
        chunk = ids[j:j + 100]
        progress(step=f"Custom field values: leads {j + len(chunk)} of {len(ids)} ({changed} filled in)")
        try:
            got = _req(key, "GET", "/lead/?" + urllib.parse.urlencode({"id__in": ",".join(chunk), "_limit": 100, "_fields": flds}))
        except CloseError as e:
            log(f"Custom field values: skipped {len(chunk)} leads ({e}).")
            continue
        close_by_id = {L["id"]: L for L in got.get("data") or []}
        recs = list(Record.objects.filter(collection="leads", rid__in=[by_close[c] for c in chunk]))
        now_ms = int(time.time() * 1000)
        upd = []
        for rec in recs:
            L = close_by_id.get((rec.data or {}).get("closeId"))
            if not L:
                continue
            d = dict(rec.data or {})
            if fill_custom(d, L, defs):
                d["updatedAt"] = now_ms
                rec.data = d
                rec.updated_at = timezone.now()
                upd.append(rec)
        if upd:
            Record.objects.bulk_update(upd, ["data", "updated_at"])
            from . import fieldscan
            fieldscan.note([r.data for r in upd])
            changed += len(upd)
    return changed


def lead_from_close(L, defs=None):
    contacts = [contact_from_close(c) for c in L.get("contacts") or []]
    addr = (L.get("addresses") or [{}])[0] if L.get("addresses") else {}
    address = ", ".join(x for x in [addr.get("address_1"), addr.get("address_2"), addr.get("city"),
                                    " ".join(y for y in [addr.get("state"), addr.get("zipcode")] if y)] if x)
    custom = custom_values(L, defs)
    now = int(time.time() * 1000)
    created = L.get("date_created")
    try:
        created_ms = int(timezone.datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp() * 1000) if created else now
    except Exception:
        created_ms = now
    return {"name": L.get("display_name") or L.get("name") or "Untitled", "contacts": contacts, "stage": "new", "value": 0,
            "owner": "", "source": "", "desc": L.get("description") or "", "url": L.get("url") or "", "address": address,
            "street": ", ".join(x for x in [addr.get("address_1"), addr.get("address_2")] if x), "city": addr.get("city") or "",
            "state": addr.get("state") or "", "zip": addr.get("zipcode") or "",
            "tags": ["Close import"], "custom": custom, "status": L.get("status_label") or "", "createdAt": created_ms,
            "createdBy": "", "updatedAt": now, "wonAt": 0, "lastContact": 0, "closeId": L["id"]}


# ---------- job ----------
_lock = threading.Lock()
_running = {"on": False}


# ---------- saved Close API key (encrypted, like mailbox passwords) ----------
def _key_row():
    from .models import Config
    return Config.objects.filter(key="closekey").first()


def saved_key():
    """The saved Close API key, or "" when there is none (or it can't be read after a secret key change)."""
    from mail.crypto import decrypt
    row = _key_row()
    return decrypt((row.data or {}).get("enc", "")) if row else ""


def key_info():
    """What the Admin screen may show about the saved key: never the key itself."""
    row = _key_row()
    d = (row.data or {}) if row else {}
    if not d.get("enc") or not saved_key():
        return {"saved": False}
    return {"saved": True, "hint": d.get("hint", ""), "by": d.get("by", ""), "at": d.get("at", "")}


def save_key(key, user):
    from mail.crypto import encrypt
    from .models import Config
    Config.objects.update_or_create(key="closekey", defaults={"data": {
        "enc": encrypt(key), "hint": key[-4:], "by": getattr(user, "display_name", "") or "", "at": timezone.now().isoformat()}})


def forget_key():
    from .models import Config
    return Config.objects.filter(key="closekey").delete()[0] > 0


def job_row():
    from .models import Config
    row, _ = Config.objects.get_or_create(key="closeimport", defaults={"data": {}})
    return row


def progress(**kw):
    row = job_row()
    d = dict(row.data or {})
    d.update(kw)
    d["updated"] = timezone.now().isoformat()
    row.data = d
    row.save(update_fields=["data", "updated_at"])


def log(msg):
    row = job_row()
    d = dict(row.data or {})
    d["log"] = (d.get("log") or [])[-200:] + [msg]
    row.data = d
    row.save(update_fields=["data", "updated_at"])


def file_url(url):
    """Close lists files on app.close.com, which refuses API keys; the same path on api.close.com accepts them."""
    if not url:
        return url
    u = urllib.parse.urlsplit(url)
    if u.netloc.lower() == "app.close.com":
        u = u._replace(netloc="api.close.com")
    return urllib.parse.urlunsplit(u)


def save_attachment(key, a):
    """Download one template attachment from Close into the email attachments folder."""
    url = file_url(a.get("url"))
    if not url:
        return None
    body = _req(key, "GET", url, raw=True)
    name = os.path.basename(a.get("filename") or "file")[:150] or "file"
    sub = uuid.uuid4().hex
    folder = os.path.join(settings.MAIL_FILES_DIR, sub)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "wb") as f:
        f.write(body)
    return {"name": name, "path": f"{sub}/{name}", "size": len(body), "type": a.get("content_type") or "application/octet-stream"}


def run(key, user_id, parts, view_ids, bring_leads):
    from mail.models import Template
    from phone.models import SmsTemplate
    from .models import Config, Record, User
    user = User.objects.filter(pk=user_id).first()
    summary = {}
    try:
        statuses = get_all(key, "/status/lead/")
        status_names = {s["id"]: s["label"] for s in statuses}
        defs = close_fields(key) if ("fields" in parts or "views" in parts) else {}
        if defs:
            progress(step="Custom fields")
            added, total = sync_field_defs(defs)
            summary["custom_fields"] = total
            log(f"Custom fields: {total} in Close, {added} added to Settings.")
        if "statuses" in parts:
            progress(step="Lead statuses")
            cfg, _ = Config.objects.get_or_create(key="main", defaults={"data": {}})
            d = dict(cfg.data or {})
            have = list(d.get("statuses") or [])
            for s in statuses:
                if s["label"] not in have:
                    have.append(s["label"])
            d["statuses"] = have
            cfg.data = d
            cfg.save(update_fields=["data"])
            summary["statuses"] = len(statuses)
            log(f"Lead statuses: {len(statuses)} from Close ({len(have)} in CRM Ninja now).")

        if "templates" in parts:
            progress(step="Email templates")
            tpls = get_all(key, "/email_template/?is_archived=false")
            n_new = n_upd = n_files = 0
            missing = []
            for i, t in enumerate(tpls):
                progress(step=f"Email templates {i + 1} of {len(tpls)}")
                obj = Template.objects.filter(close_id=t["id"]).first()
                if obj:
                    n_upd += 1
                else:
                    obj = Template(close_id=t["id"], owner=user)
                    n_new += 1
                obj.name = (t.get("name") or "Untitled")[:150]
                obj.subject = (t.get("subject") or "")[:300]
                obj.html = t.get("body") or ""
                obj.category = obj.category or "From Close"
                obj.shared = bool(t.get("is_shared", True))
                if not obj.files:
                    files = []
                    for a in t.get("attachments") or []:
                        try:
                            f = save_attachment(key, a)
                            if f:
                                files.append(f)
                                n_files += 1
                        except CloseError as e:
                            missing.append(f"{obj.name}: {a.get('filename')} ({e})")
                    obj.files = files
                if "cid:" in obj.html:
                    missing.append(f"{obj.name}: has a pasted-in picture (usually the signature logo) that Close keeps to itself; add it again in the template")
                obj.save()
            summary["email_templates"] = len(tpls)
            log(f"Email templates: {n_new} added, {n_upd} updated, {n_files} attachments.")
            for m in missing:
                log("Check: " + m)
            progress(step="Text templates")
            st = get_all(key, "/sms_template/?is_archived=false")
            for t in st:
                obj = SmsTemplate.objects.filter(close_id=t["id"]).first() or SmsTemplate(close_id=t["id"], owner=user)
                obj.name, obj.body, obj.shared = (t.get("name") or "Untitled")[:150], t.get("text") or "", bool(t.get("is_shared", True))
                obj.save()
            summary["sms_templates"] = len(st)
            log(f"Text templates: {len(st)}.")

        by_close = {}
        if "fields" in parts or "views" in parts:
            for r in Record.objects.filter(collection="leads").only("rid", "data"):
                cid = (r.data or {}).get("closeId")
                if cid:
                    by_close[cid] = r.rid

        if "fields" in parts and defs:
            n = backfill_custom(key, defs, by_close)
            summary["custom_filled"] = n
            log(f"Custom field values: filled in on {n} of {len(by_close)} leads brought over from Close before.")

        if "views" in parts:
            views = [v for v in get_all(key, "/saved_search/") if (v.get("type") or "lead") == "lead"]
            if view_ids:
                views = [v for v in views if v["id"] in view_ids]
            existing_views = {}
            for r in Record.objects.filter(collection="views"):
                cid = (r.data or {}).get("closeId")
                if cid:
                    existing_views[cid] = r
            counts = {"added": 0, "updated": 0}
            refreshed = set()

            def bring(want, label):
                """Bring the Close leads in `want` over: new ones are added; ones imported before get any
                phones, emails, contacts or custom values they're missing."""
                for j in range(0, len(want), 100):
                    chunk = want[j:j + 100]
                    progress(step=f"{label}, bringing leads {j + len(chunk)} of {len(want)}")
                    j2 = _req(key, "GET", "/lead/?" + urllib.parse.urlencode({"id__in": ",".join(chunk), "_limit": 100}))
                    for L in j2.get("data") or []:
                        refreshed.add(L["id"])
                        if L["id"] in by_close:
                            rec = Record.objects.filter(collection="leads", rid=by_close[L["id"]]).first()
                            if rec:
                                d = dict(rec.data or {})
                                if merge_contacts(d, L) | fill_custom(d, L, defs):
                                    d["updatedAt"] = int(time.time() * 1000)
                                    rec.data = d
                                    rec.save(update_fields=["data", "updated_at"])
                                    counts["updated"] += 1
                            continue
                        rid = uuid.uuid4().hex
                        Record.objects.create(collection="leads", rid=rid, data=lead_from_close(L, defs), created_by=user)
                        by_close[L["id"]] = rid
                        counts["added"] += 1

            for i, v in enumerate(views):
                name = v.get("name") or "Smart View"
                label = f"Smart View {i + 1} of {len(views)}: {name}"
                progress(step=label)
                flt, note = None, ""
                try:
                    flt = close_filter(view_query(v), status_names, defs)
                    note = "live filter, same search as in Close"
                except Unsupported as e:
                    why = str(e)
                if flt is not None and bring_leads:
                    # A live filter only searches leads already in CRM Ninja: bring over the view's leads that aren't.
                    try:
                        cids = search_ids(key, v["id"], on_page=lambda n: progress(step=f"{label} ({n} leads)"))
                    except CloseError as e:
                        log(f"Smart View {name}: couldn't list its leads in Close to bring missing ones ({e}).")
                        cids = []
                    missing = [c for c in cids if c not in by_close]
                    if missing:
                        before = counts["added"]
                        bring(missing, label)
                        note += f"; brought over {counts['added'] - before} of its {len(cids)} leads that weren't in CRM Ninja yet"
                if flt is None:
                    flt = {"q": "", "ids": "", "mode": "and", "rules": []}
                    try:
                        cids = search_ids(key, v["id"], on_page=lambda n: progress(step=f"{label} ({n} leads)"))
                    except CloseError as e:
                        log(f"Skipped Smart View {name}: {e}")
                        continue
                    want = [c for c in cids if c not in by_close or c not in refreshed]
                    if want and bring_leads:
                        bring(want, label)
                    rids = [by_close[c] for c in cids if c in by_close]
                    flt["ids"] = ",".join(rids)
                    note = f"fixed list of {len(rids)} leads, because the Close search uses {why}"
                rec = existing_views.get(v["id"])
                data = {"name": name, "visibility": "team", "filter": flt, "createdBy": user.pk if user else "",
                        "createdAt": int(time.time() * 1000), "closeId": v["id"], "order": 1000 + i}
                if rec:
                    data["order"] = (rec.data or {}).get("order", data["order"])
                    rec.data = data
                    rec.save(update_fields=["data", "updated_at"])
                else:
                    Record.objects.create(collection="views", rid=uuid.uuid4().hex, data=data, created_by=user)
                log(f"Lead Group {name}: {note}.")
            summary["views"] = len(views)
            added_leads, updated_leads = counts["added"], counts["updated"]
            summary["leads_added"] = added_leads
            if added_leads:
                log(f"Brought over {added_leads} leads from Close.")
            summary["leads_updated"] = updated_leads
            if updated_leads:
                log(f"Added missing phones, emails or contacts to {updated_leads} leads imported before.")
        progress(step="Done", done=True, ok=True, summary=summary, finished=timezone.now().isoformat())
    except CloseError as e:
        progress(step="Stopped", done=True, ok=False, error=str(e))
    except Exception as e:  # keep the screen honest about what happened
        traceback.print_exc()
        progress(step="Stopped", done=True, ok=False, error=f"Something went wrong: {e}")
    finally:
        _running["on"] = False


def start(key, user, parts, view_ids, bring_leads):
    with _lock:
        if _running["on"]:
            raise CloseError("An import is already running.")
        _running["on"] = True
    row = job_row()
    row.data = {"step": "Starting", "done": False, "log": [], "started": timezone.now().isoformat(), "by": user.display_name,
                "parts": parts}
    row.save()
    def work():
        close_old_connections()
        try:
            run(key, user.pk, parts, view_ids, bring_leads)
        finally:
            close_old_connections()
    th = threading.Thread(target=work, daemon=True)
    th.start()


def list_views(key):
    statuses = {s["id"]: s["label"] for s in get_all(key, "/status/lead/")}
    defs = close_fields(key)
    out = []
    for v in get_all(key, "/saved_search/"):
        if (v.get("type") or "lead") != "lead":
            continue
        try:
            close_filter(view_query(v), statuses, defs)
            how = "live filter"
        except Unsupported as e:
            how = f"fixed list (uses {e})"
        out.append({"id": v["id"], "name": v.get("name") or "", "how": how})
    return out
