"""Import from Close (close.com) with a Close API key: lead statuses, lead custom fields (added to Settings, with
their values filled in on leads brought over before), email and text templates (with
attachments), and lead Smart Views as Lead Groups. A Smart View that only picks one lead status becomes a
live Lead Group (a Status filter); any other becomes a fixed list of its leads. Leads in a Smart View that
aren't in CRM Ninja yet can be brought over at the same time.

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


def search_ids(key, saved_search_id, on_page=None):
    """IDs of the leads in a Smart View."""
    ids, cursor = [], None
    while True:
        body = {"query": {"type": "and", "queries": [{"type": "object_type", "object_type": "lead"},
                                                     {"type": "saved_search", "saved_search_id": saved_search_id}]},
                "_fields": {"lead": ["id"]}, "_limit": 200}
        if cursor:
            body["cursor"] = cursor
        j = _req(key, "POST", "/data/search/", body)
        ids += [x["id"] for x in j.get("data") or []]
        if on_page:
            on_page(len(ids))
        cursor = j.get("cursor")
        if not cursor or not j.get("data"):
            return ids


def check_key(key):
    me = _req(key, "GET", "/me/")
    org = (me.get("organizations") or [{}])[0]
    return {"name": " ".join(x for x in [me.get("first_name"), me.get("last_name")] if x), "org": org.get("name", "")}


# ---------- what a Smart View becomes ----------
def status_only(query, status_names):
    """The status name when a Smart View's query is just "lead status is X"; otherwise None."""
    found = []

    def walk(q):
        if not isinstance(q, dict):
            return False
        t = q.get("type")
        if t == "and":
            return all(walk(x) for x in q.get("queries") or [])
        if t == "object_type":
            return q.get("object_type") == "lead"
        if t == "field_condition":
            f = q.get("field") or {}
            c = q.get("condition") or {}
            if f.get("field_name") == "status_id" and c.get("type") == "reference" and len(c.get("object_ids") or []) == 1 \
                    and not q.get("negate"):
                found.append(c["object_ids"][0])
                return True
        return False
    if walk(query) and len(found) == 1 and found[0] in status_names:
        return status_names[found[0]]
    return None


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
        defs = close_fields(key) if ("fields" in parts or ("views" in parts and bring_leads)) else {}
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
            added_leads = updated_leads = 0
            refreshed = set()
            for i, v in enumerate(views):
                name = v.get("name") or "Smart View"
                progress(step=f"Smart View {i + 1} of {len(views)}: {name}")
                live = status_only(v.get("query"), status_names)
                flt = {"q": "", "status": "", "ids": "", "stage": "", "owner": "", "tag": "", "source": "", "contacted": "", "task": "", "vmin": "", "vmax": ""}
                note = ""
                if live:
                    flt["status"] = live
                    note = f"live: Status is {live}"
                else:
                    try:
                        cids = search_ids(key, v["id"], on_page=lambda n: progress(step=f"Smart View {i + 1} of {len(views)}: {name} ({n} leads)"))
                    except CloseError as e:
                        log(f"Skipped Smart View {name}: {e}")
                        continue
                    # new leads are added; leads imported before get any phones, emails or contacts they're missing
                    want = [c for c in cids if c not in by_close or c not in refreshed]
                    if want and bring_leads:
                        for j in range(0, len(want), 100):
                            chunk = want[j:j + 100]
                            progress(step=f"Smart View {i + 1} of {len(views)}: {name}, bringing leads {j + len(chunk)} of {len(want)}")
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
                                            updated_leads += 1
                                    continue
                                rid = uuid.uuid4().hex
                                Record.objects.create(collection="leads", rid=rid, data=lead_from_close(L, defs), created_by=user)
                                by_close[L["id"]] = rid
                                added_leads += 1
                    rids = [by_close[c] for c in cids if c in by_close]
                    flt["ids"] = ",".join(rids)
                    note = f"fixed list: {len(rids)} of {len(cids)} leads"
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
    out = []
    for v in get_all(key, "/saved_search/"):
        if (v.get("type") or "lead") != "lead":
            continue
        live = status_only(v.get("query"), statuses)
        out.append({"id": v["id"], "name": v.get("name") or "", "live": live or ""})
    return out
