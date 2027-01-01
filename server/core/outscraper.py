"""Find new leads with Outscraper (outscraper.com) without paying twice for the same email.

1. Search: a Google Maps search (no email lookup yet, so only the cheap place scrape is paid for).
2. Review: every place's website is sorted before anything else costs money:
   - already a lead (same phone or Google place id as a lead in the CRM): skipped entirely
   - no website: nothing to look up (still imported, with its phone and address)
   - chain or shared site: a brand or platform domain (exxon.com, facebook.com…), or a domain that many places in
     this search share; looking it up returns the brand's head-office inbox, so it is not looked up
   - already in the CRM: a lead already has that website, or an email at that domain
   - new: one lookup per domain, however many places share it
3. Enrich: the new domains go to Outscraper's Leads & Contacts lookup (once each), after the person approves the
   count and estimated cost. Emails found are put on every place with that domain.
4. Import: the places become leads, with a Lead Group of all of them and one with one lead per email address
   (no email shared with another lead or with a lead already in the CRM), ready for a blast.

Runs in a background thread; the state is kept in Config(key="outscraperjob").data so the Admin screen can show it
and a restarted server can carry on (Outscraper keeps a finished request's results for a while)."""
import json
import re
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid

from django.db import close_old_connections
from django.utils import timezone

BASES = ["https://api.app.outscraper.com", "https://api.app.outscraper.cloud", "https://api.outscraper.net"]
TIMEOUT = 90
POLL = 10            # seconds between checks on a running Outscraper request
MAX_WAIT = 3 * 3600  # give up on a request after this long
BATCH = 250          # domains per Leads & Contacts request (Outscraper's limit per request)
SHARED_AT = 3        # a domain used by this many places in one search is treated as a chain or shared site
DEFAULT_RATE = 3.0   # estimated $ per 1,000 domains looked up (Outscraper's price varies with volume)
# Outscraper's published prices (outscraper.com/pricing, Jan 2027), the same for Google Maps places and for
# domains looked up: the first 500 each 30 days free, then $3 per 1,000 up to 100,000, then $1 per 1,000.
FREE_EACH = 500
TIERS = ((FREE_EACH, 0.0), (100_000, 3.0), (None, 1.0))
KEPT = 2 * 3600      # Outscraper keeps a finished request's results about this long
STALE = 180          # a job not heard from in this many seconds is no longer running (server restarted)

# Brands and platforms whose website is shared by many unrelated places. A lookup on these returns the brand's
# head-office or support inbox (or nothing useful), never the owner. Editable on the Admin screen.
DEFAULT_CHAINS = sorted({
    # fuel brands and convenience chains
    "exxon.com", "exxonmobil.com", "mobil.com", "exxonmobilsupport.com", "bp.com", "bpusa.com", "ampm.com", "shell.com",
    "shell.us", "chevron.com", "chevronwithtechron.com", "texaco.com", "sunoco.com", "sunocoinc.com", "7-eleven.com",
    "7-11.com", "speedway.com", "circlek.com", "wawa.com", "racetrac.com", "raceway.com", "marathonpetroleum.com",
    "marathonbrand.com", "arco.com", "valero.com", "citgo.com", "conoco.com", "phillips66.com", "phillips66gas.com",
    "76.com", "sinclairoil.com", "gulfoil.com", "murphyusa.com", "quiktrip.com", "sheetz.com", "caseys.com",
    "loves.com", "pilotflyingj.com", "pilotcompany.com", "ta-petro.com", "thorntons.com", "cumberlandfarms.com",
    "stewartsshops.com", "kwiktrip.com", "holidaystationstores.com", "maverik.com", "getgo.com", "getgocafe.com",
    "buc-ees.com", "costco.com", "samsclub.com", "walmart.com", "kroger.com", "publix.com", "safeway.com",
    "albertsons.com", "meijer.com", "hy-vee.com", "heb.com", "giantfood.com", "giantfoodstores.com", "stopandshop.com",
    "irving24.com", "irvingoil.com", "citgoquikfuel.com", "fastrac.com", "mapco.com", "rutters.com", "royalfarms.com",
    "sprintmart.com", "kumandgo.com", "parkersav.com", "gatepetro.com", "stripes.com", "allsups.com", "cefco.com",
    "flyingj.com", "terribles.com", "chevronextramile.com", "extramile.com", "gas-n-go.com", "zippyj.com",
    # platforms a Google listing often points at instead of the owner's own site
    "facebook.com", "m.facebook.com", "instagram.com", "yelp.com", "google.com", "goo.gl", "g.page", "business.site",
    "linktr.ee", "order.online", "doordash.com", "ubereats.com", "grubhub.com", "postmates.com", "instacart.com",
    "gopuff.com", "squareup.com", "square.site", "toasttab.com", "clover.com", "x.com", "twitter.com", "tiktok.com",
    "linkedin.com", "youtube.com", "nextdoor.com", "mapquest.com", "yellowpages.com", "gasbuddy.com", "waze.com",
    "apple.com", "bing.com", "foursquare.com", "tripadvisor.com", "bit.ly",
})
FREEMAIL = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "aol.com", "icloud.com", "live.com", "msn.com",
            "comcast.net", "att.net", "sbcglobal.net", "bellsouth.net", "verizon.net", "me.com", "mail.com", "ymail.com",
            "protonmail.com", "proton.me", "cox.net", "charter.net", "earthlink.net", "gmx.com"}
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
BAD_EMAIL = re.compile(r"\.(png|jpe?g|gif|webp|svg)$|^(example|test|email|your|name)@|@(example|domain|sentry)\.", re.I)


class OutscraperError(Exception):
    pass


# ---------- Outscraper API ----------
def _req(key, method, path, params=None, body=None):
    """One call to Outscraper. GET lists (query=a&query=b) go as repeated keys, as Outscraper's own SDK sends them."""
    qs = ("?" + urllib.parse.urlencode(params, doseq=True)) if params else ""
    data = json.dumps(body).encode() if body is not None else None
    last = None
    for base in BASES:
        for attempt in range(4):
            req = urllib.request.Request(base + path + qs, data=data, method=method)
            req.add_header("X-API-KEY", key)
            req.add_header("client", "CRM Ninja")
            if data is not None:
                req.add_header("Content-Type", "application/json")
            try:
                with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                    return json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                text = e.read().decode(errors="replace")[:300]
                if e.code in (401, 403):
                    raise OutscraperError("Outscraper didn't accept that API key.")
                if e.code == 402:
                    raise OutscraperError("Outscraper says the account needs credit or a payment method (402).")
                if e.code == 429 or e.code >= 500:
                    last = OutscraperError(f"Outscraper error {e.code}: {text}")
                    time.sleep(3 * (attempt + 1))
                    continue
                raise OutscraperError(f"Outscraper error {e.code}: {text}")
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last = OutscraperError(f"Couldn't reach Outscraper: {getattr(e, 'reason', e)}")
                break  # try the next address
    raise last or OutscraperError("Couldn't reach Outscraper.")


def check_key(key):
    """A free call that only works with a good key: the latest finished request."""
    _req(key, "GET", "/requests", {"type": "finished", "pageSize": 1})
    return {"ok": True}


def _flatten(data):
    """Outscraper returns one list per query (or a flat list): every item, in order."""
    out = []
    for x in data or []:
        if isinstance(x, list):
            out.extend(y for y in x if isinstance(y, dict))
        elif isinstance(x, dict):
            out.append(x)
    return out


def shape(data):
    """How many results came back per search, for the log: [n, n, …]."""
    if not isinstance(data, list):
        return f"not a list ({type(data).__name__})"
    return [len(x) if isinstance(x, list) else 1 for x in data]


def poll(key, rid, on_wait=None, info=None):
    """Wait for an async Outscraper request to finish (any status but Pending, as Outscraper's own SDK does); its
    results, flattened. info, if given, gets the final status and the shape of the data."""
    t0 = time.time()
    while True:
        j = _req(key, "GET", f"/requests/{urllib.parse.quote(str(rid))}")
        st = str(j.get("status") or "")
        if st.lower() not in ("pending", "running", "in progress", ""):
            if info is not None:
                info.update(status=st, shape=shape(j.get("data")))
            if st.lower() in ("failed", "error", "canceled", "cancelled"):
                raise OutscraperError(f"Outscraper request {rid} ended with status {st}.")
            return _flatten(j.get("data"))
        if time.time() - t0 > MAX_WAIT:
            raise OutscraperError(f"Outscraper request {rid} still isn't finished after {MAX_WAIT // 3600} hours.")
        if job().get("stop"):
            raise OutscraperError("Stopped. Outscraper may still finish the request on its side.")
        if on_wait:
            on_wait(int(time.time() - t0), st or "no status")
        time.sleep(POLL)


def submit_search(key, queries, limit):
    # the same body Outscraper's own Python SDK sends (google_maps_search), so no field falls back to a surprise default
    j = _req(key, "POST", "/google-maps-search", body={
        "query": queries, "language": "en", "region": None, "organizationsPerQueryLimit": int(limit), "skipPlaces": 0,
        "coordinates": "", "dropDuplicates": False, "async": True, "enrichment": "", "fields": "", "ui": False,
        "webhook": ""})
    if not j.get("id"):
        raise OutscraperError(f"Outscraper didn't start the search: {json.dumps(j)[:200]}")
    return j["id"]


def submit_contacts(key, domains):
    j = _req(key, "GET", "/leads-and-contacts", {"query": list(domains), "async": "True"})
    if not j.get("id"):
        raise OutscraperError(f"Outscraper didn't start the email lookup: {json.dumps(j)[:200]}")
    return j["id"]


# ---------- reading results ----------
def domain_of(url):
    """The host a website lives on, without www. (facebook.com/joes → facebook.com; joes.wixsite.com stays whole)."""
    s = str(url or "").strip().lower()
    if not s:
        return ""
    if "://" not in s:
        s = "http://" + s
    try:
        host = urllib.parse.urlsplit(s).hostname or ""
    except ValueError:
        return ""
    host = host.strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host if "." in host else ""


def is_chain(domain, chains):
    """A brand or platform domain, or a subdomain of one (shop.exxon.com)."""
    return any(domain == c or domain.endswith("." + c) for c in chains)


def digits(phone):
    d = re.sub(r"\D", "", str(phone or ""))
    return d[-10:] if len(d) >= 10 else ""


def site_of(p):
    """A place's own website. Outscraper has called it site, website and domain; a Google Maps link is not one."""
    for k in ("site", "website", "website_url", "domain"):
        v = p.get(k)
        if isinstance(v, str) and v.strip() and "google." not in v and "goo.gl" not in v:
            return v.strip()
    return ""


def slim_place(p):
    """The parts of a Google Maps place the CRM keeps."""
    state = p.get("us_state") or p.get("state") or ""
    return {"name": str(p.get("name") or "").strip(), "address": p.get("full_address") or p.get("address") or "",
            "street": p.get("street") or "", "city": p.get("city") or "", "state": state,
            "zip": str(p.get("postal_code") or ""), "phone": p.get("phone") or p.get("phone_number") or "", "site": site_of(p),
            "place_id": p.get("place_id") or p.get("google_id") or "", "category": p.get("category") or p.get("type") or "",
            "rating": p.get("rating"), "reviews": p.get("reviews"), "status": p.get("business_status") or "",
            "query": p.get("query") or ""}


def good_email(e):
    e = str(e or "").strip().strip(".").lower()
    return e if EMAIL_RE.match(e) and not BAD_EMAIL.search(e) else ""


def contacts_from(item):
    """Emails and named people in one Leads & Contacts result, whatever its exact shape: [{name, title, email}]
    with the general (unnamed) emails last. Looks through every value so a changed field name still works."""
    people, general, seen = [], [], set()

    def name_of(d):
        n = d.get("full_name") or d.get("name") or " ".join(x for x in [d.get("first_name"), d.get("last_name")] if x)
        return str(n or "").strip()

    def emails_in(v):
        if isinstance(v, str):
            return [v]
        if isinstance(v, dict):
            return [v.get("value") or v.get("email") or ""]
        if isinstance(v, list):
            return [e for x in v for e in emails_in(x)]
        return []

    def walk(d, depth=0):
        if depth > 5:
            return
        if isinstance(d, list):
            for x in d:
                walk(x, depth + 1)
            return
        if not isinstance(d, dict):
            return
        nm, title = name_of(d), str(d.get("title") or d.get("position") or d.get("job_title") or "").strip()
        own = []
        for k, v in d.items():
            if "email" in str(k).lower():
                own += [e for e in map(good_email, emails_in(v)) if e]
            elif isinstance(v, (dict, list)):
                walk(v, depth + 1)
        for e in own:
            if e in seen:
                continue
            seen.add(e)
            (people if nm and depth > 0 else general).append({"name": nm if depth > 0 else "", "title": title if depth > 0 else "", "email": e})

    walk(item)
    return people + general


def result_domain(item):
    for k in ("query", "domain", "website", "site"):
        d = domain_of(item.get(k))
        if d:
            return d
    return ""


# ---------- the CRM side ----------
def crm_index():
    """What the CRM already has: lead phones, Google place ids, website domains and email domains, and emails."""
    from .models import Record
    phones, places, domains, emails = set(), set(), set(), set()
    rows = Record.objects.filter(collection="leads").values_list("data__url", "data__placeId", "data__contacts")
    for url, pid, cons in rows.iterator(chunk_size=2000):
        d = domain_of(url)
        if d:
            domains.add(d)
        if pid:
            places.add(str(pid))
        for c in cons if isinstance(cons, list) else []:
            if not isinstance(c, dict):
                continue
            p = digits(c.get("phone"))
            if p:
                phones.add(p)
            for e in [c.get("email")] + list(c.get("otherEmails") or []):
                e = good_email(e)
                if e:
                    emails.add(e)
                    dom = e.split("@")[1]
                    if dom not in FREEMAIL:
                        domains.add(dom)
    return {"phones": phones, "places": places, "domains": domains, "emails": emails}


# ---------- job state ----------
def _row(key):
    from .models import Config
    row, _ = Config.objects.get_or_create(key=key, defaults={"data": {}})
    return row


def job():
    return dict(_row("outscraperjob").data or {})


def save_job(d):
    from .models import Config
    d = dict(d)
    d["updated"] = timezone.now().isoformat()
    Config.objects.update_or_create(key="outscraperjob", defaults={"data": d})
    return d


def update(**kw):
    d = job()
    d.update(kw)
    return save_job(d)


def log(msg):
    d = job()
    d["log"] = (d.get("log") or [])[-199:] + [f"{timezone.localtime():%b %d %H:%M} {msg}"]
    save_job(d)


def settings_data():
    d = dict(_row("outscraper").data or {})
    d.setdefault("chains", DEFAULT_CHAINS)
    d.setdefault("rate", DEFAULT_RATE)
    d.setdefault("shared_at", SHARED_AT)
    d.setdefault("history", [])
    return d


def save_settings(**kw):
    from .models import Config
    d = settings_data()
    d.update(kw)
    Config.objects.update_or_create(key="outscraper", defaults={"data": d})
    return d


# ---------- saved API key (encrypted, like the Close key and mailbox passwords) ----------
def saved_key():
    from mail.crypto import decrypt
    from .models import Config
    row = Config.objects.filter(key="outscraperkey").first()
    return decrypt((row.data or {}).get("enc", "")) if row else ""


def key_info():
    from .models import Config
    row = Config.objects.filter(key="outscraperkey").first()
    d = (row.data or {}) if row else {}
    if not d.get("enc") or not saved_key():
        return {"saved": False}
    return {"saved": True, "hint": d.get("hint", ""), "by": d.get("by", ""), "at": d.get("at", "")}


def save_key(key, user):
    from mail.crypto import encrypt
    from .models import Config
    Config.objects.update_or_create(key="outscraperkey", defaults={"data": {
        "enc": encrypt(key), "hint": key[-4:], "by": getattr(user, "display_name", "") or "", "at": timezone.now().isoformat()}})


def forget_key():
    from .models import Config
    return Config.objects.filter(key="outscraperkey").delete()[0] > 0


# ---------- review: sort the places before paying for emails ----------
def analyze(places, overrides=(), idx=None):
    """Sort places and domains (see the module notes). Returns (rows, summary): rows has one entry per place with
    its kind; summary counts them and lists the domains to look up and the shared ones."""
    cfg = settings_data()
    chains, shared_at = cfg["chains"], int(cfg.get("shared_at") or SHARED_AT)
    idx = idx or crm_index()
    overrides = set(overrides or [])
    use = {}
    for p in places:
        d = domain_of(p.get("site"))
        if d:
            use[d] = use.get(d, 0) + 1
    rows, look, shared = [], [], {}
    counts = {"dupe": 0, "closed": 0, "nosite": 0, "chain": 0, "crm": 0, "new": 0}
    seen_place = set()
    for p in places:
        d = domain_of(p.get("site"))
        ph, pid = digits(p.get("phone")), str(p.get("place_id") or "")
        if (pid and (pid in idx["places"] or pid in seen_place)) or (ph and ph in idx["phones"]):
            kind = "dupe"
        elif str(p.get("status") or "").upper() in ("CLOSED_PERMANENTLY",):
            kind = "closed"
        elif not d:
            kind = "nosite"
        elif (is_chain(d, chains) or use[d] >= shared_at) and d not in overrides:
            kind = "chain"
            shared[d] = use[d]
        elif d in idx["domains"]:
            kind = "crm"
        else:
            kind = "new"
            if d not in look:
                look.append(d)
        if d and d in overrides and (is_chain(d, chains) or use[d] >= shared_at):
            shared[d] = use[d]  # still listed (and ticked) so it can be unticked again
        if pid:
            seen_place.add(pid)
        if ph and kind != "dupe":
            idx["phones"].add(ph)  # the same station twice in one search (two listings) is a duplicate too
        counts[kind] += 1
        rows.append({"kind": kind, "domain": d})
    rate = float(cfg.get("rate") or DEFAULT_RATE)
    summary = {"places": len(places), **counts, "domains": len(look), "cost": round(len(look) * rate / 1000, 2),
               "rate": rate, "shared": sorted(({"domain": k, "places": v, "brand": is_chain(k, chains)} for k, v in shared.items()),
                                              key=lambda x: -x["places"])[:300],
               "overrides": sorted(overrides)}
    return rows, look, summary


# ---------- the background steps ----------
_lock = threading.Lock()
_running = {"on": False}


def busy():
    d = job()
    if d.get("state") not in ("searching", "enriching", "importing"):
        return False
    try:
        age = (timezone.now() - timezone.datetime.fromisoformat(d.get("updated"))).total_seconds()
    except Exception:
        return False
    return _running["on"] or age < STALE


def _thread(fn, *args):
    with _lock:
        if _running["on"]:
            raise OutscraperError("Outscraper is already working on a search.")
        _running["on"] = True

    def work():
        close_old_connections()
        try:
            fn(*args)
        except OutscraperError as e:
            update(state="error", error=str(e))
        except Exception as e:  # keep the screen honest about what happened
            traceback.print_exc()
            update(state="error", error=f"Something went wrong: {e}")
        finally:
            _running["on"] = False
            close_old_connections()
    threading.Thread(target=work, daemon=True).start()


def start_search(key, user, queries, limit, name):
    if busy():
        raise OutscraperError("Outscraper is already working on a search.")
    save_job({"state": "searching", "stop": False, "name": name, "queries": queries, "limit": limit, "by": user.display_name,
              "by_id": user.pk, "started": timezone.now().isoformat(), "log": [], "step": "Starting the search"})
    _thread(run_search, key)


def run_search(key):
    d = job()
    if not d.get("search_id"):
        rid = submit_search(key, d["queries"], d["limit"])
        update(search_id=rid)
        log(f"Search sent to Outscraper ({len(d['queries'])} searches, up to {d['limit']} places each).")
    rid = job()["search_id"]
    info = {}
    got = poll(key, rid, on_wait=lambda s, st: update(step=f"Outscraper is searching Google Maps ({s // 60} min so far, status: {st})"), info=info)
    places = [slim_place(p) for p in got if (p.get("name") or "").strip()]
    if got:
        # which fields Outscraper sends, so a renamed one shows up in the log instead of silently missing
        log("Fields on each place: " + ", ".join(sorted(k for k in got[0].keys()))[:900])
    log(f"Outscraper found {len(places)} places (request {rid}, status {info.get('status')}, results per search: {info.get('shape')}).")
    filled = backfill(places, d.get("name") or "")
    if filled:
        log(f"Saved the website on {filled} leads this search added before.")
    rows, look, summary = analyze(places)
    update(state="review", searched_at=timezone.now().isoformat(), step="Check the list and approve the email lookup", places=places, summary=summary)


def backfill(places, name):
    """Leads already added from these places (same Google place id, or same phone and name) that have no website
    saved get it now, and an empty Group field gets the search name. Returns how many leads changed."""
    from .models import Record
    by_pid, by_key = {}, {}
    for p in places:
        if not p.get("site"):
            continue
        if p.get("place_id"):
            by_pid[str(p["place_id"])] = p
        ph = digits(p.get("phone"))
        if ph:
            by_key[(ph, (p.get("name") or "").strip().lower())] = p
    if not by_pid and not by_key:
        return 0
    gkey = group_field() if name else ""
    n = 0
    for rec in Record.objects.filter(collection="leads", data__tags__contains=["Outscraper"]).iterator(chunk_size=500):
        d = dict(rec.data or {})
        if d.get("url"):
            continue
        p = by_pid.get(str(d.get("placeId") or ""))
        if not p:
            ph = next((digits(c.get("phone")) for c in d.get("contacts") or [] if isinstance(c, dict) and digits(c.get("phone"))), "")
            p = by_key.get((ph, (d.get("name") or "").strip().lower()))
        if not p:
            continue
        d["url"] = p["site"]
        if p.get("place_id") and not d.get("placeId"):
            d["placeId"] = p["place_id"]
        if gkey and name in (d.get("tags") or []):
            custom = dict(d.get("custom") or {})
            if not custom.get(gkey):
                custom[gkey] = name
                d["custom"] = custom
        d["updatedAt"] = int(time.time() * 1000)
        rec.data = d
        rec.save(update_fields=["data", "updated_at"])
        n += 1
    return n


# ---------- find emails for leads already in the CRM (a Lead Group) ----------
def lead_has_email(d):
    return any(isinstance(c, dict) and (good_email(c.get("email")) or any(good_email(e) for e in c.get("otherEmails") or []))
               for c in d.get("contacts") or [])


def analyze_group(recs, overrides=()):
    """Sort a Lead Group's leads like a search's places: already has an email, no website, chain or shared website,
    another lead already has an email at that website, or a new website to look up (once per domain)."""
    cfg = settings_data()
    chains, shared_at = cfg["chains"], int(cfg.get("shared_at") or SHARED_AT)
    overrides = set(overrides or [])
    have = {e.split("@")[1] for e in crm_index()["emails"] if e.split("@")[1] not in FREEMAIL}
    need = [(r.rid, dict(r.data or {})) for r in recs]
    use = {}
    for rid, d in need:
        dom = domain_of(d.get("url"))
        if dom and not lead_has_email(d):
            use[dom] = use.get(dom, 0) + 1
    rows, look, shared = [], [], {}
    counts = {"has": 0, "nosite": 0, "chain": 0, "crm": 0, "new": 0}
    for rid, d in need:
        dom = domain_of(d.get("url"))
        if lead_has_email(d):
            kind = "has"
        elif not dom:
            kind = "nosite"
        elif (is_chain(dom, chains) or use[dom] >= shared_at) and dom not in overrides:
            kind = "chain"
            shared[dom] = use[dom]
        elif dom in have:
            kind = "crm"
        else:
            kind = "new"
            if dom not in look:
                look.append(dom)
        if dom and dom in overrides and (is_chain(dom, chains) or use[dom] >= shared_at):
            shared[dom] = use[dom]
        counts[kind] += 1
        rows.append({"rid": rid, "kind": kind, "domain": dom})
    rate = float(cfg.get("rate") or DEFAULT_RATE)
    summary = {"leads": len(need), **counts, "domains": len(look), "cost": round(len(look) * rate / 1000, 2), "rate": rate,
               "shared": sorted(({"domain": k, "places": v, "brand": is_chain(k, chains)} for k, v in shared.items()),
                                key=lambda x: -x["places"])[:300], "overrides": sorted(overrides)}
    return rows, look, summary


def group_recs(d):
    from .models import Record
    rids = [r["rid"] for r in d.get("rows") or []]
    by = {r.rid: r for r in Record.objects.filter(collection="leads", rid__in=rids)}
    return [by[r] for r in rids if r in by]


def start_group(user, view_id):
    """Check a Lead Group: which of its leads are worth an email lookup."""
    from . import leadquery
    from .models import Record
    if busy():
        raise OutscraperError("Outscraper is already working on a search.")
    v = Record.objects.filter(collection="views", rid=str(view_id)).first()
    if not v:
        raise OutscraperError("That Lead Group wasn't found.")
    ids = leadquery.all_ids(leadquery.make_ctx(user), (v.data or {}).get("filter") or {})
    by = {r.rid: r for r in Record.objects.filter(collection="leads", rid__in=ids)}
    recs = [by[i] for i in ids if i in by]
    rows, look, summary = analyze_group(recs)
    name = (v.data or {}).get("name") or "Lead Group"
    save_job({"state": "review", "mode": "group", "view_id": str(view_id), "name": name, "by": user.display_name,
              "by_id": user.pk, "started": timezone.now().isoformat(), "rows": rows, "summary": summary,
              "log": [f"{timezone.localtime():%b %d %H:%M} Checked Lead Group {name}: {len(recs)} leads."],
              "step": "Check the list and approve the email lookup"})


def reanalyze(overrides=None):
    d = job()
    if d.get("state") != "review":
        raise OutscraperError("There is no search waiting for review.")
    ov = d.get("summary", {}).get("overrides", []) if overrides is None else overrides
    if d.get("mode") == "group":
        rows, look, summary = analyze_group(group_recs(d), ov)
        return update(summary=summary, rows=rows)
    rows, look, summary = analyze(d.get("places") or [], ov)
    return update(summary=summary)


def start_enrich(key, user, max_domains, with_no_email, into=""):
    d = job()
    if d.get("state") != "review":
        raise OutscraperError("There is no search waiting for review.")
    if d.get("mode") == "group":
        rows, look, summary = analyze_group(group_recs(d), d.get("summary", {}).get("overrides", []))
        update(rows=rows, summary=summary)
    else:
        rows, look, summary = analyze(d.get("places") or [], d.get("summary", {}).get("overrides", []))
    if not look and d.get("mode") == "group":
        raise OutscraperError("There are no websites to look up in this Lead Group.")
    if max_domains is not None:
        look = look[:max(0, int(max_domains))]
    update(state="enriching", stop=False, step="Looking up emails", lookup=look, batches=[], contacts={},
           with_no_email=bool(with_no_email), into=str(into or ""), approved_by=user.display_name, approved_cost=round(len(look) * summary["rate"] / 1000, 2))
    log(f"{user.display_name} approved looking up {len(look)} domains (about ${len(look) * summary['rate'] / 1000:.2f}).")
    _thread(run_enrich, key)


def run_enrich(key):
    d = job()
    look = d.get("lookup") or []
    batches = d.get("batches") or []
    # send every batch first (each is one async Outscraper request), then collect them
    for i in range(len(batches) * BATCH, len(look), BATCH):
        part = look[i:i + BATCH]
        rid = submit_contacts(key, part)
        batches.append({"id": rid, "n": len(part), "done": False})
        update(batches=batches, step=f"Sent {min(i + BATCH, len(look))} of {len(look)} domains for email lookup")
    contacts = d.get("contacts") or {}
    for n, b in enumerate(batches):
        if b.get("done"):
            continue
        got = poll(key, b["id"], on_wait=lambda s, st, n=n: update(step=f"Outscraper is finding emails (batch {n + 1} of {len(batches)}, {s // 60} min, status: {st})"))
        for item in got:
            dom = result_domain(item)
            if dom:
                cs = contacts_from(item)
                if cs or dom not in contacts:
                    contacts[dom] = cs
        b["done"] = True
        update(batches=batches, contacts=contacts)
    found = sum(1 for v in contacts.values() if v)
    log(f"Email lookup done: emails found for {found} of {len(look)} domains.")
    if job().get("mode") == "group":
        update(state="importing", step="Saving the emails on the leads")
        run_group_apply()
    else:
        update(state="importing", step="Adding the leads to the CRM")
        run_import()


def add_contacts(d, cons):
    """Put found emails on a lead: the first contact without an email gets the first one (named people become
    contacts of their own); emails the lead already has are skipped. True when something was added."""
    contacts = [dict(c) for c in d.get("contacts") or [] if isinstance(c, dict)]
    have = {good_email(e) for c in contacts for e in [c.get("email")] + list(c.get("otherEmails") or [])} - {""}
    new = [c for c in cons if c["email"] not in have]
    if not new:
        return False
    first = next((c for c in contacts if not good_email(c.get("email"))), None)
    if first is None:
        first = {"name": "", "title": "", "email": "", "phone": ""}
        contacts.insert(0, first)
    head, rest = new[0], new[1:]
    first["email"] = head["email"]
    if head.get("name") and not first.get("name"):
        first["name"], first["title"] = head["name"], head.get("title") or first.get("title") or ""
    general = [c["email"] for c in rest if not c.get("name")]
    if general:
        first["otherEmails"] = list(first.get("otherEmails") or []) + general
    contacts += [{"name": c["name"], "title": c.get("title") or "", "email": c["email"], "phone": ""} for c in rest if c.get("name")]
    d["contacts"] = contacts
    return True


def run_group_apply():
    from django.contrib.auth import get_user_model
    from .models import Record
    d = job()
    contacts = d.get("contacts") or {}
    user = get_user_model().objects.filter(pk=d.get("by_id")).first()
    used = set(crm_index()["emails"])
    want = {r["rid"]: r["domain"] for r in d.get("rows") or [] if r["kind"] == "new" and contacts.get(r["domain"])}
    changed, unique = [], []
    for rec in Record.objects.filter(collection="leads", rid__in=list(want)):
        data = dict(rec.data or {})
        cons = contacts[want[rec.rid]]
        first = cons[0]["email"]
        fresh = first not in used
        if add_contacts(data, cons):
            data["updatedAt"] = int(time.time() * 1000)
            rec.data = data
            rec.save(update_fields=["data", "updated_at"])
            changed.append(rec.rid)
            if fresh:
                used.add(first)
                unique.append(rec.rid)
    groups = []
    name = d.get("name") or "Lead Group"
    if unique:
        gid = uuid.uuid4().hex
        gname = f"{name} (emails found {timezone.localtime():%m-%d-%y})"
        Record.objects.create(collection="views", rid=gid, created_by=user, data={
            "name": gname, "visibility": "team", "filter": {"q": "", "ids": ",".join(unique), "mode": "and", "rules": []},
            "createdBy": str(d.get("by_id") or ""), "createdAt": int(time.time() * 1000), "order": 2000})
        groups.append({"id": gid, "name": gname, "n": len(unique)})
    result = {"updated": len(changed), "unique": len(unique), "groups": groups}
    log(f"Saved emails on {len(changed)} leads ({len(unique)} with an email no other lead has).")
    hist = settings_data()["history"]
    hist.insert(0, {"name": f"Emails for {name}", "kind": "group", "at": timezone.now().isoformat(), "by": d.get("by"),
                    "places": (d.get("summary") or {}).get("leads", 0), "domains": len(d.get("lookup") or []),
                    "cost": d.get("approved_cost", 0), "leads": len(changed), "unique": len(unique)})
    save_settings(history=hist[:100])
    update(state="done", step="Done", result=result, finished=timezone.now().isoformat())


def group_field():
    """The key of the lead's Group field (Settings › custom fields, named "Group"; close_group when it came from
    Close). Added to Settings if there isn't one, so the value shows on the lead."""
    from . import access
    row = access.settings_row()
    data = dict(row.data or {})
    fields = list(data.get("fields") or [])
    for f in fields:
        if isinstance(f, dict) and str(f.get("n") or "").strip().lower() == "group" and f.get("k"):
            return f["k"]
    fields.append({"k": "close_group", "n": "Group", "type": "text"})
    data["fields"] = fields
    row.data = data
    row.save()
    return "close_group"


def lead_from(p, cons, tags, user_id, group=None):
    now = int(time.time() * 1000)
    contacts = []
    if cons:
        first = cons[0]
        contacts.append({"name": first.get("name") or "", "title": first.get("title") or "", "email": first["email"],
                         "phone": p.get("phone") or "", **({"otherEmails": [c["email"] for c in cons[1:] if not c.get("name")]}
                                                           if any(not c.get("name") for c in cons[1:]) else {})})
        contacts += [{"name": c["name"], "title": c.get("title") or "", "email": c["email"], "phone": ""}
                     for c in cons[1:] if c.get("name")]
    else:
        contacts.append({"name": "", "title": "", "email": "", "phone": p.get("phone") or ""})
    return {"name": p.get("name") or "Untitled", "contacts": contacts, "stage": "new", "value": 0,
            "owner": str(user_id or ""), "source": "Outscraper: " + (p.get("query") or ""), "desc": "",
            "url": p.get("site") or "", "address": p.get("address") or "", "street": p.get("street") or "",
            "city": p.get("city") or "", "state": p.get("state") or "", "zip": p.get("zip") or "",
            "tags": [t for t in tags if t], "custom": dict([group]) if group else {}, "placeId": p.get("place_id") or "",
            "createdAt": now, "createdBy": str(user_id or ""), "updatedAt": now, "wonAt": 0, "lastContact": 0}


def run_import():
    from django.contrib.auth import get_user_model
    from . import fieldscan
    from .models import Record
    d = job()
    places = d.get("places") or []
    contacts = d.get("contacts") or {}
    idx = crm_index()
    rows, _, _ = analyze(places, d.get("summary", {}).get("overrides", []), idx={**idx, "phones": set(idx["phones"])})
    user = get_user_model().objects.filter(pk=d.get("by_id")).first()
    name = d.get("name") or "Outscraper search"
    tags = ["Outscraper", name]
    gkey = group_field()  # every lead's Group field is the search name
    made, unique, used = [], [], set(idx["emails"])
    batch = []
    for p, r in zip(places, rows):
        if r["kind"] in ("dupe", "closed"):
            continue
        cons = contacts.get(r["domain"]) or [] if r["kind"] == "new" else []
        if not cons and not d.get("with_no_email", True):
            continue
        rid = uuid.uuid4().hex
        data = lead_from(p, cons, tags + [p.get("category") or ""], d.get("by_id"), (gkey, name))
        batch.append(Record(collection="leads", rid=rid, data=data, owner=user, created_by=user))
        made.append(rid)
        first = cons[0]["email"] if cons else ""
        if first and first not in used:
            used.add(first)
            unique.append(rid)
        if len(batch) >= 500:
            Record.objects.bulk_create(batch)
            fieldscan.note([b.data for b in batch])
            batch = []
            update(step=f"Adding the leads to the CRM ({len(made)} so far)")
    if batch:
        Record.objects.bulk_create(batch)
        fieldscan.note([b.data for b in batch])
    added, n_unique = len(made), len(unique)
    groups = []
    stamp = timezone.localtime().strftime("%m-%d-%y")
    into = Record.objects.filter(collection="views", rid=d.get("into")).first() if d.get("into") else None
    if into and made:
        groups.append(add_to_group(into, made))
        base = (into.data or {}).get("name") or ""
        twin = Record.objects.filter(collection="views", data__name=f"{base} (unique emails)").first()
        if twin and unique:
            groups.append(add_to_group(twin, unique))
            unique = []
        made = []
    for gname, ids in ((f"{name} Outscraper {stamp}", made), (f"{name} Outscraper {stamp} (unique emails)", unique)):
        if not ids:
            continue
        gid = uuid.uuid4().hex
        Record.objects.create(collection="views", rid=gid, created_by=user, data={
            "name": gname, "visibility": "team", "filter": {"q": "", "ids": ",".join(ids), "mode": "and", "rules": []},
            "createdBy": str(d.get("by_id") or ""), "createdAt": int(time.time() * 1000), "order": 2000})
        groups.append({"id": gid, "name": gname, "n": len(ids)})
    s = d.get("summary") or {}
    result = {"leads": added, "unique": n_unique, "groups": groups,
              "with_email": sum(1 for p, r in zip(places, rows) if r["kind"] == "new" and contacts.get(r["domain"]))}
    log(f"Added {added} leads ({n_unique} with an email no other lead has). Lead Groups: "
        + ", ".join(g["name"] for g in groups) + ".")
    hist = settings_data()["history"]
    hist.insert(0, {"name": name, "at": timezone.now().isoformat(), "by": d.get("by"), "queries": d.get("queries"),
                    "places": s.get("places", len(places)), "domains": len(d.get("lookup") or []),
                    "cost": d.get("approved_cost", 0), **result})
    save_settings(history=hist[:100])
    update(state="done", step="Done", result=result, finished=timezone.now().isoformat())


def add_to_group(view, ids):
    """Add leads to a Lead Group that is a fixed list of leads; returns its entry for the result."""
    data = dict(view.data or {})
    f = dict(data.get("filter") or {})
    have = [x for x in str(f.get("ids") or "").split(",") if x]
    seen = set(have)
    have += [i for i in ids if i not in seen]
    f["ids"] = ",".join(have)
    data["filter"] = f
    view.data = data
    view.save()
    return {"id": view.rid, "name": data.get("name") or "", "n": len(have), "added": len(ids)}


def fixed_groups():
    """Lead Groups that are a fixed list of leads (so leads can be added to them), newest first."""
    from .models import Record
    out = []
    for v in Record.objects.filter(collection="views").order_by("-created_at"):
        f = (v.data or {}).get("filter") or {}
        if str(f.get("ids") or "").strip() and not f.get("rules") and not str(f.get("q") or "").strip():
            out.append({"id": v.rid, "name": (v.data or {}).get("name") or "", "n": len([x for x in f["ids"].split(",") if x])})
    return out[:300]


def tier_cost(used_before, n):
    """What n more units cost when used_before were already used this 30 days."""
    cost, lo = 0.0, 0
    for top, price in TIERS:
        hi = top if top is not None else float("inf")
        a, b = max(used_before, lo), min(used_before + n, hi)
        if b > a:
            cost += (b - a) * price / 1000
        lo = hi
    return cost


def costs():
    """Estimated Outscraper charges for the searches and lookups run from the CRM, using the published tiers and a
    30-day window. Outscraper's API doesn't report charges; its billing page has the exact figures (and counts work
    done outside the CRM too)."""
    hist = settings_data()["history"]
    now = timezone.now()
    rows, tot = [], {"places": 0, "domains": 0, "cost": 0.0}
    items = []
    for h in hist:
        try:
            at = timezone.datetime.fromisoformat(h.get("at"))
        except Exception:
            continue
        items.append((at, h))
    items.sort(key=lambda x: x[0])
    done = []
    for at, h in items:
        recent = [x for x in done if (at - x[0]).total_seconds() < 30 * 86400]
        pl = 0 if h.get("kind") == "group" else int(h.get("places") or 0)
        dm = int(h.get("domains") or 0)
        up, ud = sum(x[1] for x in recent), sum(x[2] for x in recent)
        sc, lc = tier_cost(up, pl), tier_cost(ud, dm)
        done.append((at, pl, dm))
        rows.append({"at": h.get("at"), "search_cost": round(sc, 2), "lookup_cost": round(lc, 2), "cost": round(sc + lc, 2)})
        if (now - at).total_seconds() < 30 * 86400:
            tot["places"] += pl
            tot["domains"] += dm
            tot["cost"] += sc + lc
    tot["cost"] = round(tot["cost"], 2)
    tot["free_places_left"] = max(0, FREE_EACH - tot["places"])
    tot["free_domains_left"] = max(0, FREE_EACH - tot["domains"])
    return {"by_at": {r["at"]: r for r in rows}, "last30": tot, "free_each": FREE_EACH}


def refetch(key):
    """Read a finished search's results from Outscraper again (they're kept for a while; nothing is paid again) and
    review them again."""
    d = job()
    if d.get("state") not in ("review", "error", "done") or not d.get("search_id") or d.get("mode") == "group":
        raise OutscraperError("There is no search to read again.")
    if busy():
        raise OutscraperError("Outscraper is already working on a search.")
    try:
        age = (timezone.now() - timezone.datetime.fromisoformat(d.get("searched_at") or d.get("started"))).total_seconds()
    except Exception:
        age = 0
    if age > KEPT:
        raise OutscraperError("Outscraper only keeps results for about 2 hours, and this search is older. Discard it and search again.")
    update(state="searching", step="Reading the search results from Outscraper again", error="", stop=False)
    _thread(run_search, key)


def stop():
    """Ask the running step to stop at its next check (within POLL seconds). A step that isn't running any more (the
    server restarted) is marked stopped right away."""
    d = job()
    if d.get("state") not in ("searching", "enriching", "importing"):
        raise OutscraperError("Nothing is running.")
    if d.get("state") == "importing":
        raise OutscraperError("It's adding the leads now; wait a moment for it to finish.")
    try:
        age = (timezone.now() - timezone.datetime.fromisoformat(d.get("updated"))).total_seconds()
    except Exception:
        age = STALE
    # A live step writes its progress every POLL seconds; one silent for longer died with a server restart.
    if _running["on"] or age < 3 * POLL:
        from .models import Config
        # the flag only: leave "updated" alone, so a step that dies meanwhile still shows as stopped soon
        Config.objects.filter(key="outscraperjob").update(data={**d, "stop": True, "step": "Stopping…"})
    else:
        update(state="error", error="Stopped.", stop=False)


def resume(key):
    """Carry on after a server restart: the Outscraper requests keep their results, so nothing is paid twice."""
    d = job()
    st = d.get("state")
    if busy():
        raise OutscraperError("Outscraper is already working on a search.")
    update(stop=False)
    if st == "searching":
        _thread(run_search, key)
    elif st == "enriching":
        _thread(run_enrich, key)
    elif st == "importing":
        _thread(run_group_apply if d.get("mode") == "group" else run_import)
    else:
        raise OutscraperError("Nothing to carry on with.")


def public_job():
    """The job for the Admin screen, without the full list of places."""
    d = job()
    d.pop("places", None)
    c = d.pop("contacts", None)
    if c is not None:
        d["found"] = sum(1 for v in c.values() if v)
    d.pop("lookup", None)
    d.pop("rows", None)
    d["running"] = busy()
    return d
