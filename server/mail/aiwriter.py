"""AI email writer: turns a request (or an auto plan's topic) into an email built from template-builder blocks.

Text comes from the team's own AI key (OpenAI, Gemini, OpenRouter or Anthropic: WriterSettings). The AI is given the
brand voice, chosen instructions, content and images from the library, facts found on the web, and optionally a template
to follow. It answers with blocks (heading, text, button, image...) that the template builder can edit. Image blocks
are filled from the library first, then from a free photo search (Openverse, or Pexels / Unsplash with a key).

Auto plans (tick, run by the mail worker) write a draft on the next topic every N days and email the reviewers a link.
Approving it in the CRM sends it to the plan's Lead Group as a blast (see aiviews.approve)."""
import html as H
import ipaddress
import json
import logging
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, time, timedelta
from html.parser import HTMLParser

from django.utils import timezone

from . import render
from .models import TEXT_SERVICES, AIDraft, AutoPlan, LibraryItem, MailAccount, Message, Template, WriterSettings

log = logging.getLogger("mail")
UA = "CRMNinja-EmailWriter/1.0"
DEFAULT_MODELS = {"openai": "gpt-5-mini", "gemini": "gemini-2.5-flash", "openrouter": "openai/gpt-5-mini", "anthropic": "claude-opus-5-5"}
DEF_STYLE = {"bg": "#eef1f7", "card": "#ffffff", "width": 600, "font": "Arial, Helvetica, sans-serif", "color": "#1f2433",
             "link": "#3b4fd8", "pad": 28}
MERGE_OK = {"contact.first_name", "contact.last_name", "contact.name", "contact.email", "contact.title", "contact.phone",
            "lead.name", "lead.url", "user.name", "user.first_name", "user.email", "user.signature", "company.name",
            "company.address", "today"}
BLOCK_TYPES = ("heading", "text", "button", "image", "columns", "divider", "spacer", "sig")


class WriterError(Exception):
    """Something the person can fix or retry; the message is shown as is."""


# ---------- HTTP ----------
def _http(url, data=None, headers=None, timeout=50, method=None):
    body = json.dumps(data).encode() if data is not None else None
    h = {"User-Agent": UA, "Accept": "application/json", **({"Content-Type": "application/json"} if body else {}), **(headers or {})}
    req = urllib.request.Request(url, data=body, headers=h, method=method or ("POST" if body else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")[:600]
        try:
            j = json.loads(raw)
            msg = (j.get("error") or {}).get("message") if isinstance(j.get("error"), dict) else (j.get("error") or j.get("message") or j.get("detail"))
        except ValueError:
            msg = raw
        if e.code in (401, 403):
            raise WriterError(f"The service refused the key ({e.code}). Check it in AI writer > Settings.")
        if e.code == 429:
            raise WriterError("The service says too many requests or no credit left (429). Try again in a minute, or check your plan.")
        raise WriterError(f"The service answered {e.code}: {str(msg or raw)[:300]}")
    except (urllib.error.URLError, TimeoutError, socket.timeout) as e:
        raise WriterError(f"Couldn't reach the service: {getattr(e, 'reason', e)}")


def _json_from(text):
    """The AI's answer as JSON, tolerating a ```json fence or words around it."""
    text = (text or "").strip()
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m.group(0) if m else text)
    except (ValueError, AttributeError):
        raise WriterError("The AI's answer wasn't in the expected form. Try again.")


# ---------- text AI ----------
BLOCK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["t"], "properties": {
    "t": {"type": "string", "enum": list(BLOCK_TYPES)}, "text": {"type": "string"}, "html": {"type": "string"},
    "label": {"type": "string"}, "url": {"type": "string"}, "query": {"type": "string"}, "image_id": {"type": "string"},
    "alt": {"type": "string"}, "left": {"type": "string"}, "right": {"type": "string"}, "align": {"type": "string"}}}
OUT_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["subjects", "preheader", "blocks"], "properties": {
    "subjects": {"type": "array", "items": {"type": "string"}}, "preheader": {"type": "string"},
    "blocks": {"type": "array", "items": BLOCK_SCHEMA}}}


def ask_ai(ws, system, content, schema=None, image=None):
    """Send one request to the chosen text service and return its JSON answer.
    image: optional (mime type, base64 data) for the AI to look at along with the text."""
    svc = ws.text_service
    key = ws.get_key(svc)
    if not key and svc == "anthropic":
        from aicalls.models import AISettings
        key = AISettings.load().get_key("anthropic")  # the AI calling key, if the writer has none of its own
    if not key:
        raise WriterError(f"Add a {dict(TEXT_SERVICES).get(svc, svc)} key in AI writer > Settings first.")
    model = ws.text_model.strip() or DEFAULT_MODELS[svc]
    if svc in ("openai", "openrouter"):
        url = "https://api.openai.com/v1/chat/completions" if svc == "openai" else "https://openrouter.ai/api/v1/chat/completions"
        j = _http(url, {"model": model, "response_format": {"type": "json_object"},
                        "messages": [{"role": "system", "content": system}, {"role": "user", "content": content if not image else [
                            {"type": "text", "text": content}, {"type": "image_url", "image_url": {"url": f"data:{image[0]};base64,{image[1]}"}}]}]},
                  {"Authorization": f"Bearer {key}"})
        try:
            return _json_from(j["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError):
            raise WriterError("The AI sent back an empty answer. Try again.")
    if svc == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(model)}:generateContent"
        j = _http(url, {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": content}] + (
                            [{"inline_data": {"mime_type": image[0], "data": image[1]}}] if image else [])}],
                        "generationConfig": {"responseMimeType": "application/json"}}, {"x-goog-api-key": key})
        try:
            return _json_from("".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"]))
        except (KeyError, IndexError, TypeError):
            raise WriterError("The AI sent back an empty answer (it may have been blocked by the service's safety filter).")
    if svc == "anthropic":
        from . import aifollow
        try:
            if image:
                content = [{"type": "image", "source": {"type": "base64", "media_type": image[0], "data": image[1]}},
                           {"type": "text", "text": content}]
            return aifollow._claude(key, system, content, schema or OUT_SCHEMA)
        except RuntimeError as e:
            raise WriterError(str(e))
        except Exception as e:  # the SDK's own errors (bad key, no credit)
            raise WriterError(f"Anthropic: {str(e)[:300]}")
    raise WriterError("Pick a text AI service in AI writer > Settings.")


IMAGE_INFO_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["title", "text", "tags"], "properties": {
    "title": {"type": "string"}, "text": {"type": "string"}, "tags": {"type": "string"}}}
IMAGE_INFO_SYSTEM = """You file images in a small business's library of pictures for marketing emails. Look at the image and answer
in JSON with:
- title: a short name for it, 2 to 6 words, sentence case. Use brand or product names you can see.
- text: one sentence (under 150 characters) saying what it shows, written as alt text for an email. Include any headline you can read.
- tags: 3 to 6 lowercase tags, comma separated (e.g. "logo, brand, dark").
Describe only what is in the image. Don't guess at names of people."""
IMAGE_AI_MAX = 4 * 1024 * 1024  # bigger pictures are refused by some services


def describe_image(ws, path, mime, filename=""):
    """Ask the AI to look at an uploaded picture and suggest {title, text, tags}."""
    import base64
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) > IMAGE_AI_MAX:
        raise WriterError("This picture is too big for the AI to look at. Fill in the details yourself.")
    if mime == "image/gif" and ws.text_service == "gemini":
        raise WriterError("Gemini can't look at GIFs. Fill in the details yourself.")
    out = ask_ai(ws, IMAGE_INFO_SYSTEM, f"File name: {filename or 'unknown'}", schema=IMAGE_INFO_SCHEMA,
                 image=(mime, base64.b64encode(raw).decode()))
    tags = [t.strip().lower() for t in re.split(r"[,;]", str(out.get("tags") or "")) if t.strip()]
    return {"title": str(out.get("title") or "").strip()[:200], "text": str(out.get("text") or "").strip()[:1000],
            "tags": ", ".join(dict.fromkeys(tags))[:300]}


def test_key(ws, service):
    """Check a saved key with a tiny request. Returns an error message, or "" when it works."""
    key = ws.get_key(service)
    if not key:
        return "No key saved."
    try:
        if service == "openai":
            _http("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {key}"}, timeout=20)
        elif service == "openrouter":
            _http("https://openrouter.ai/api/v1/key", headers={"Authorization": f"Bearer {key}"}, timeout=20)
        elif service == "gemini":
            _http("https://generativelanguage.googleapis.com/v1beta/models", headers={"x-goog-api-key": key}, timeout=20)
        elif service == "anthropic":
            _http("https://api.anthropic.com/v1/models", headers={"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout=20)
        elif service in ("pexels", "unsplash"):
            if not search_images("office", ws, service=service, n=1):
                return "The key works but the search found nothing."
        elif service in ("tavily", "brave"):
            web_search("small business card processing", ws, service=service, n=1)
        else:
            return "Unknown service."
    except WriterError as e:
        return str(e)
    return ""


# ---------- web: images, search, pages ----------
def search_images(q, ws, service=None, n=12):
    """[{url, thumb, title, credit, source_url}] from the chosen free photo service."""
    svc = service or ws.image_service
    q = (q or "").strip()[:120]
    if not q or svc == "none":
        return []
    out = []
    if svc == "openverse":
        j = _http("https://api.openverse.org/v1/images/?" + urllib.parse.urlencode({"q": q, "page_size": n, "mature": "false"}), timeout=20)
        for r in j.get("results") or []:
            lic = (r.get("license") or "").upper()
            out.append({"url": r.get("url") or "", "thumb": r.get("thumbnail") or r.get("url") or "", "title": r.get("title") or q,
                        "credit": f"{r.get('creator') or 'Unknown'} · CC {lic} {r.get('license_version') or ''} · Openverse".strip(),
                        "source_url": r.get("foreign_landing_url") or ""})
    elif svc == "pexels":
        key = ws.get_key("pexels")
        if not key:
            raise WriterError("Add a Pexels key in AI writer > Settings, or switch photos to Openverse (free).")
        j = _http("https://api.pexels.com/v1/search?" + urllib.parse.urlencode({"query": q, "per_page": n}), headers={"Authorization": key}, timeout=20)
        for p in j.get("photos") or []:
            s = p.get("src") or {}
            out.append({"url": s.get("large") or s.get("original") or "", "thumb": s.get("medium") or s.get("small") or "",
                        "title": p.get("alt") or q, "credit": f"{p.get('photographer') or 'Pexels'} · Pexels", "source_url": p.get("url") or ""})
    elif svc == "unsplash":
        key = ws.get_key("unsplash")
        if not key:
            raise WriterError("Add an Unsplash key in AI writer > Settings, or switch photos to Openverse (free).")
        j = _http("https://api.unsplash.com/search/photos?" + urllib.parse.urlencode({"query": q, "per_page": n}),
                  headers={"Authorization": f"Client-ID {key}", "Accept-Version": "v1"}, timeout=20)
        for p in j.get("results") or []:
            u = p.get("urls") or {}
            out.append({"url": u.get("regular") or "", "thumb": u.get("small") or u.get("thumb") or "", "title": p.get("alt_description") or q,
                        "credit": f"{(p.get('user') or {}).get('name') or 'Unsplash'} · Unsplash", "source_url": (p.get("links") or {}).get("html") or ""})
    return [x for x in out if x["url"].startswith("https://")][:n]


def web_search(q, ws, service=None, n=5):
    """[{title, url, text}] from Tavily or Brave Search."""
    svc = service or ws.web_service
    q = (q or "").strip()[:300]
    if not q:
        return []
    if svc == "none":
        raise WriterError("Turn on web search in AI writer > Settings (Tavily or Brave Search), or paste page links instead.")
    key = ws.get_key(svc)
    if not key:
        raise WriterError(f"Add a {'Tavily' if svc == 'tavily' else 'Brave Search'} key in AI writer > Settings.")
    if svc == "tavily":
        j = _http("https://api.tavily.com/search", {"query": q, "max_results": n, "search_depth": "basic"},
                  {"Authorization": f"Bearer {key}"}, timeout=30)
        rs = [{"title": r.get("title") or "", "url": r.get("url") or "", "text": r.get("content") or ""} for r in j.get("results") or []]
    else:
        j = _http("https://api.search.brave.com/res/v1/web/search?" + urllib.parse.urlencode({"q": q, "count": n}),
                  headers={"X-Subscription-Token": key}, timeout=30)
        rs = [{"title": r.get("title") or "", "url": r.get("url") or "", "text": render.html_to_text(r.get("description") or "")}
              for r in (j.get("web") or {}).get("results") or []]
    return [dict(r, text=r["text"][:1500]) for r in rs if r["url"]][:n]


def _public_host(host):
    """True when every address the host resolves to is on the public internet (no localhost, LAN or cloud metadata)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            return False
    return bool(infos)


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _url_ok(newurl):
            raise WriterError("That page redirects somewhere that can't be read.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _url_ok(url):
    p = urllib.parse.urlparse(url or "")
    return p.scheme in ("http", "https") and bool(p.hostname) and _public_host(p.hostname)


def fetch_page(url, limit=6000):
    """{title, url, text} of a public web page, for facts. Refuses local and private addresses."""
    url = (url or "").strip()
    if not _url_ok(url):
        raise WriterError(f"Can't read {url[:80]}: use a public http(s) web address.")
    opener = urllib.request.build_opener(_SafeRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,text/plain"})
    try:
        with opener.open(req, timeout=15) as r:
            if not (r.headers.get_content_type() or "").startswith(("text/", "application/xhtml")):
                raise WriterError(f"{url[:80]} isn't a web page.")
            raw = r.read(1_000_000).decode(r.headers.get_content_charset() or "utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, socket.timeout, ValueError) as e:
        raise WriterError(f"Couldn't open {url[:80]}: {getattr(e, 'reason', e)}")
    m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
    raw = re.sub(r"<(script|style|nav|footer|header|noscript|svg)[^>]*>.*?</\1>", " ", raw, flags=re.I | re.S)
    text = re.sub(r"\s+", " ", render.html_to_text(raw)).strip()
    return {"title": H.unescape(m.group(1).strip())[:200] if m else url, "url": url, "text": text[:limit]}


def research(ws, query="", urls=None):
    """Sources for an email: pages the person linked, plus a web search when one is set up."""
    out, errors = [], []
    for u in (urls or [])[:5]:
        try:
            out.append(fetch_page(u))
        except WriterError as e:
            errors.append(str(e))
    if query and ws.web_service != "none":
        try:
            out += web_search(query, ws)
        except WriterError as e:
            errors.append(str(e))
    return out, errors


# ---------- cleaning what the AI wrote ----------
INLINE_TAGS = {"b", "strong", "i", "em", "u", "br", "a", "span"}
BLOCK_TAGS = INLINE_TAGS | {"p", "ul", "ol", "li"}


class _Clean(HTMLParser):
    def __init__(self, allowed):
        super().__init__(convert_charrefs=True)
        self.allowed, self.out, self.skip = allowed, [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "iframe", "object"):
            self.skip += 1
            return
        if tag not in self.allowed or self.skip:
            return
        if tag == "a":
            href = (dict(attrs).get("href") or "").strip()
            ok = href.startswith(("https://", "http://", "mailto:", "{{"))
            self.out.append(f'<a href="{H.escape(href)}">' if ok else "<a>")
        else:
            self.out.append(f"<{tag}>")

    def handle_startendtag(self, tag, attrs):
        if tag == "br" and not self.skip:
            self.out.append("<br>")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "iframe", "object"):
            self.skip = max(0, self.skip - 1)
            return
        if tag in self.allowed and tag != "br" and not self.skip:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(H.escape(data, quote=False))


def clean_html(s, inline=False):
    p = _Clean(INLINE_TAGS if inline else BLOCK_TAGS)
    p.feed(str(s or ""))
    p.close()
    return fix_merge("".join(p.out).strip())


def fix_merge(s):
    """Keep only merge fields the CRM can fill; an unknown one becomes its fallback text (or nothing)."""
    def rep(m):
        key, fb = m.group(1), (m.group(2) or "").strip()
        if key in MERGE_OK:
            return "{{" + key + (f"|{fb}" if fb else "") + "}}"
        return fb
    return render.MERGE.sub(rep, s or "")


def _url(u, fallback="https://"):
    u = str(u or "").strip()
    return u if u.startswith(("https://", "http://", "mailto:")) or u.startswith("{{") else fallback


# ---------- building the email ----------
def _bid():
    return uuid.uuid4().hex[:7]


def theme_style(bg_item):
    st = dict(DEF_STYLE)
    d = (bg_item.data if bg_item else None) or {}
    for k in ("bg", "card", "color", "link"):
        v = str(d.get(k) or "")
        if re.fullmatch(r"#[0-9a-fA-F]{3,8}", v):
            st[k] = v
    return st


def build_design(out, style, image_pool, ws, banner=None):
    """Turn the AI's blocks into the template builder's design: {style, blocks:[{id, t, d}]}.
    image_pool: library images the person picked, used first (by id when the AI names one)."""
    pool = list(image_pool)
    by_id = {str(i.id): i for i in pool}
    blocks, credits = [], []
    if banner:
        blocks.append({"id": _bid(), "t": "image", "d": {"src": banner, "alt": "", "url": "", "width": 100, "align": "center"}})
    for b in (out.get("blocks") or [])[:24]:
        if not isinstance(b, dict) or b.get("t") not in BLOCK_TYPES:
            continue
        t, al = b["t"], b.get("align") if b.get("align") in ("left", "center", "right") else "left"
        if t == "heading":
            d = {"text": clean_html(b.get("text") or b.get("html"), inline=True), "size": 28, "align": al, "color": ""}
        elif t == "text":
            d = {"html": clean_html(b.get("html") or b.get("text")), "size": 16, "align": al, "color": ""}
        elif t == "button":
            d = {"label": H.unescape(clean_html(b.get("label") or "Learn more", inline=True))[:60], "url": _url(b.get("url")),
                 "bg": style["link"], "fg": "#ffffff", "align": al, "radius": 8}
        elif t == "image":
            item = by_id.get(str(b.get("image_id") or "")) or None
            if item:
                pool.remove(item)
            elif pool:
                item = pool.pop(0)
            src, alt = (item_src(item), item.title) if item else ("", "")
            if item and item.credit:
                credits.append(item.credit)
            if not src and b.get("query"):
                try:
                    found = search_images(b["query"], ws, n=1)
                except WriterError:
                    found = []
                if found:
                    src, alt = found[0]["url"], found[0]["title"]
                    credits.append(found[0]["credit"])
            if not src:
                continue
            d = {"src": src, "alt": str(b.get("alt") or alt)[:200], "url": "", "width": 100, "align": "center"}
        elif t == "columns":
            d = {"left": clean_html(b.get("left")), "right": clean_html(b.get("right")), "size": 15}
        elif t == "divider":
            d = {"color": "#e3e5ee", "thick": 1}
        elif t == "spacer":
            d = {"h": 24}
        else:
            d = {}
        if t in ("heading", "text") and not (d.get("text") or d.get("html")):
            continue
        blocks.append({"id": _bid(), "t": t, "d": d})
    if not any(b["t"] == "sig" for b in blocks):
        blocks.append({"id": _bid(), "t": "sig", "d": {}})
    if credits:
        blocks.append({"id": _bid(), "t": "text", "d": {"html": "Photo: " + H.escape("; ".join(dict.fromkeys(credits))), "size": 11,
                                                         "align": "left", "color": "#8a8fa3"}})
    return {"style": style, "blocks": blocks}


def item_src(item):
    if not item:
        return ""
    if item.file:
        return f"{render.public_url()}/e/l/{item.token}"
    return item.url or ""


def _e(s):
    return H.escape(str(s or ""))


def block_html(b, st):
    """Same output as blockHTML() in email.js, so a draft looks the same before and after it's opened in the builder."""
    d, al, t = b.get("d") or {}, (b.get("d") or {}).get("align") or "left", b.get("t")
    font = st["font"]
    if t == "heading":
        return f'<h1 style="margin:0;font:700 {int(d.get("size") or 28)}px/1.2 {font};color:{d.get("color") or st["color"]};text-align:{al}">{d.get("text") or ""}</h1>'
    if t == "text":
        return f'<div style="font:{int(d.get("size") or 16)}px/1.6 {font};color:{d.get("color") or st["color"]};text-align:{al}">{d.get("html") or ""}</div>'
    if t == "button":
        return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%"><tr><td align="{al}"><a href="{_e(d.get("url"))}" '
                f'style="display:inline-block;background:{d.get("bg")};color:{d.get("fg")};font:700 16px/1 {font};text-decoration:none;padding:14px 26px;'
                f'border-radius:{int(d.get("radius") or 0)}px">{_e(d.get("label"))}</a></td></tr></table>')
    if t == "image":
        w = int(d.get("width") or 100)
        img = (f'<img src="{_e(d.get("src"))}" alt="{_e(d.get("alt"))}" width="{round((st["width"] - 2 * st["pad"]) * w / 100)}" '
               f'style="display:inline-block;max-width:100%;width:{w}%;height:auto;border:0">')
        return f'<div style="text-align:{al}">' + (f'<a href="{_e(d.get("url"))}">{img}</a>' if d.get("url") else img) + "</div>"
    if t == "columns":
        cell = f'font:{int(d.get("size") or 15)}px/1.6 {font};color:{st["color"]}'
        return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr><td valign="top" width="50%" '
                f'style="padding-right:10px;{cell}">{d.get("left") or ""}</td><td valign="top" width="50%" style="padding-left:10px;{cell}">'
                f'{d.get("right") or ""}</td></tr></table>')
    if t == "divider":
        return f'<div style="border-top:{int(d.get("thick") or 1)}px solid {d.get("color")};font-size:0;line-height:0">&nbsp;</div>'
    if t == "spacer":
        return f'<div style="height:{int(d.get("h") or 24)}px;font-size:0;line-height:0">&nbsp;</div>'
    if t == "sig":
        return f'<div style="font:15px/1.6 {font};color:{st["color"]}">{{{{user.signature}}}}</div>'
    return ""


def design_html(ds):
    """Same output as designHTML() in email.js."""
    st = {**DEF_STYLE, **(ds.get("style") or {})}
    rows = "".join(f'<div style="padding:{"0" if b.get("t") in ("spacer", "divider") else "8px"} 0">{block_html(b, st)}</div>' for b in ds.get("blocks") or [])
    return (f'<div style="margin:0;padding:24px 0;background:{st["bg"]}"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            f'style="background:{st["bg"]}"><tr><td align="center"><table role="presentation" width="{st["width"]}" cellpadding="0" cellspacing="0" border="0" '
            f'style="width:100%;max-width:{st["width"]}px;background:{st["card"]};border-radius:10px"><tr><td style="padding:{st["pad"]}px;font-family:{st["font"]};'
            f'color:{st["color"]}">' + rows + f'<!--crm-footer--></td></tr></table></td></tr></table></div><style>a{{color:{st["link"]}}}'
            f'@media(max-width:620px){{table[width="{st["width"]}"]{{width:100%!important}}}}</style>')


def with_preheader(html, pre):
    if not pre:
        return html
    return f'<div style="display:none;max-height:0;overflow:hidden;opacity:0">{_e(pre)}</div>' + html


# ---------- writing ----------
SYSTEM = """You write marketing emails for a small business's sales team. You get the brand voice, instructions, material from the
team's library, facts found on the web, and a request. Write one email that does what the request asks.

Rules:
- Use only facts given to you (request, library content, web sources, template). Never invent prices, statistics, dates,
  customer names, quotes or promises. If you don't have a number, write around it.
- Personalize with merge fields, written exactly like {{contact.first_name|there}} (the part after | is the fallback).
  Allowed fields: """ + ", ".join(sorted(MERGE_OK)) + """. Use no others.
- Short and skimmable: about 80-200 words, short paragraphs, one clear call to action.
- Text may use simple HTML: <br>, <b>, <i>, <a href="...">, <ul><li>. No other tags, no styles.
- Don't add an unsubscribe line or mailing address; they are added automatically. End with a {"t":"sig"} block.
- Never say the email was written by AI.

Answer with JSON only, in this shape:
{"subjects": ["3 different subject lines, under 60 characters"],
 "preheader": "one line shown after the subject in the inbox, under 90 characters",
 "blocks": [ blocks, in order ]}
Block types:
 {"t":"heading","text":"..."}            a headline
 {"t":"text","html":"..."}               a paragraph or list
 {"t":"button","label":"...","url":"https://..."}  call to action; use a link from the request or material, else "https://"
 {"t":"image","image_id":"12","alt":"..."}  a library image by its id, or
 {"t":"image","query":"3-6 words for a photo search","alt":"..."}  a stock photo (use at most 2 images)
 {"t":"columns","left":"...","right":"..."}  two short side-by-side points
 {"t":"divider"}  {"t":"spacer"}  {"t":"sig"}
Optional "align": "left" | "center" on heading, text, button."""


def _lib(ids, kinds, user):
    from django.db.models import Q
    ids = [int(x) for x in ids or [] if str(x).isdigit()]
    if not ids:
        return []
    qs = LibraryItem.objects.filter(pk__in=ids, kind__in=kinds)
    if user is not None:
        qs = qs.filter(Q(shared=True) | Q(owner=user))
    return list(qs.order_by("id"))


def compose(ws, *, prompt, topic="", instructions=(), content=(), images=(), template=None, sources=(), previous=None, feedback=""):
    """The request sent to the AI, as one text."""
    parts = []
    if ws.brand_voice.strip():
        parts.append(f"<brand_voice>\n{ws.brand_voice.strip()[:4000]}\n</brand_voice>")
    if ws.avoid.strip():
        parts.append(f"<never_use>\n{ws.avoid.strip()[:2000]}\n</never_use>")
    for i in instructions:
        parts.append(f"<instructions title=\"{_e(i.title)}\">\n{i.text[:6000]}\n</instructions>")
    for c in content:
        parts.append(f"<library_content title=\"{_e(c.title)}\">\n{c.text[:6000]}\n</library_content>")
    if images:
        parts.append("<library_images>\n" + "\n".join(f'id {i.id}: {i.title}{" - " + i.text[:200] if i.text else ""}{" (" + i.tags + ")" if i.tags else ""}'
                                                    for i in images) + "\n</library_images>")
    if template:
        parts.append(f"<follow_this_template subject=\"{_e(template.subject)}\">\nMatch its structure, length and tone:\n"
                     f"{render.html_to_text(template.html)[:5000]}\n</follow_this_template>")
    for s in list(sources)[:8]:
        if isinstance(s, dict) and (s.get("text") or "").strip():
            parts.append(f"<web_source title=\"{_e(s.get('title'))}\" url=\"{_e(s.get('url'))}\">\n{str(s['text'])[:3000]}\n</web_source>")
    if previous:
        parts.append(f"<previous_draft subject=\"{_e(previous.subject)}\">\n{render.html_to_text(previous.html)[:5000]}\n</previous_draft>")
    if feedback:
        parts.append(f"<change_request>\nRewrite the previous draft with these changes:\n{feedback[:3000]}\n</change_request>")
    req = (prompt or "").strip()
    if topic:
        req = f"Topic for this email: {topic}\n\n{req}"
    parts.append(f"<request>\n{req[:6000] or 'Write a short, friendly marketing email.'}\n</request>")
    return "\n\n".join(parts)


def generate(user, *, prompt="", topic="", instruction_ids=(), library_ids=(), background_id=None, template_id=None,
             sources=(), previous=None, feedback=""):
    """Write one email. Returns {subjects, subject, preheader, design, html, sources, options}. Raises WriterError."""
    ws = WriterSettings.load()
    lib = _lib(library_ids, ["image", "content"], user)
    images = [x for x in lib if x.kind == "image"]
    bg = (_lib([background_id], ["background"], user) or [None])[0] if background_id else None
    tpl = None
    if template_id:
        from django.db.models import Q
        qs = Template.objects.filter(pk=template_id)
        tpl = (qs.filter(Q(shared=True) | Q(owner=user)) if user is not None else qs).first()
    content = compose(ws, prompt=prompt, topic=topic, instructions=_lib(instruction_ids, ["instruction"], user),
                      content=[x for x in lib if x.kind == "content"], images=images, template=tpl, sources=sources,
                      previous=previous, feedback=feedback)
    out = ask_ai(ws, SYSTEM, content)
    banner = ((bg.data or {}).get("banner") or item_src(bg) or "") if bg else ""
    design = build_design(out, theme_style(bg), images, ws, banner=banner if str(banner).startswith("https://") else None)
    subjects = [fix_merge(H.unescape(clean_html(s, inline=True)))[:200] for s in (out.get("subjects") or []) if str(s).strip()][:5]
    if not subjects:
        subjects = [topic or "News from {{company.name}}"]
    pre = H.unescape(clean_html(out.get("preheader") or "", inline=True))[:200]
    return {"subjects": subjects, "subject": subjects[0], "preheader": pre, "design": design,
            "html": with_preheader(design_html(design), pre),
            "sources": [{"title": str(s.get("title") or "")[:200], "url": s.get("url") or ""} for s in sources if isinstance(s, dict)],
            "options": {"instruction_ids": list(instruction_ids or []), "library_ids": list(library_ids or []),
                        "background_id": background_id, "template_id": template_id}}


def save_draft(draft, result):
    for k in ("subjects", "subject", "preheader", "design", "html", "sources", "options"):
        setattr(draft, k, result[k])
    draft.error = ""
    draft.save()
    return draft


# ---------- reviews ----------
def review_url(draft):
    return f"{render.public_url()}/#email/ai/review/{draft.id}"


def sender_for(draft):
    """The mailbox the approval email goes out from: the plan's, else the owner's own, else a shared one."""
    if draft.account_id:
        return draft.account
    return (MailAccount.objects.filter(user=draft.owner).order_by("id").first() if draft.owner_id else None) or \
        MailAccount.objects.filter(shared=True).order_by("id").first()


def notify(draft):
    """Email the reviewers a preview and a link to approve it in the CRM. Returns how many were emailed."""
    from core.models import User
    ids = [int(x) for x in draft.reviewers or [] if str(x).isdigit()] or ([draft.owner_id] if draft.owner_id else [])
    emails = [e for e in User.objects.filter(pk__in=ids, is_active=True).values_list("email", flat=True) if e]
    acct = sender_for(draft)
    if not emails or not acct:
        return 0
    ctx = render.build_ctx(lead={"name": "Sample Company"}, contact={"name": "Alex Sample", "email": "alex@example.com"},
                           sender=draft.owner, account=acct)
    group = (draft.audience or {}).get("group_name") or "the Lead Group you pick"
    plan = f" from the plan <b>{_e(draft.plan.name)}</b>" if draft.plan_id else ""
    btn = (f'<a href="{review_url(draft)}" style="display:inline-block;background:#3b4fd8;color:#fff;font:700 16px/1 Arial,sans-serif;'
           f'text-decoration:none;padding:14px 26px;border-radius:8px">Review and approve</a>')
    intro = (f'<div style="font:15px/1.6 Arial,sans-serif;color:#1f2433;padding:16px 0">A new AI email draft{plan} is ready'
             f'{" on <b>" + _e(draft.topic) + "</b>" if draft.topic else ""}. Once approved it goes to <b>{_e(group)}</b>.'
             f'<br><br>{btn}<br><br><span style="color:#6a7090;font-size:13px">Preview below, filled in for a sample contact. '
             f'Nothing is sent until someone approves it in the CRM.</span></div><hr style="border:0;border-top:1px solid #dde0ea">')
    body = intro + render.merge(draft.html, ctx)
    Message.objects.create(account=acct, user=draft.owner, direction="out", folder="outbox", to=emails, subject=f"Approve? {draft.subject}"[:500],
                           html=body, text=render.html_to_text(body), snippet=render.snippet(render.html_to_text(intro)),
                           scheduled_at=timezone.now(), track=False)
    return len(emails)


# ---------- auto plans ----------
def topics_of(plan):
    return [t.strip() for t in (plan.topics or "").splitlines() if t.strip()]


def next_topic(plan):
    ts = topics_of(plan)
    return ts[plan.topic_index % len(ts)] if ts else ""


def first_run(plan, now=None):
    """The next time today or later at the plan's hour (local time)."""
    now = now or timezone.now()
    local = timezone.localtime(now)
    at = timezone.make_aware(datetime.combine(local.date(), time(min(23, plan.at_hour))))
    return at if at > now else at + timedelta(days=1)


def following_run(plan, after):
    local = timezone.localtime(after)
    d = local.date() + timedelta(days=max(1, min(365, plan.every_days)))
    return timezone.make_aware(datetime.combine(d, time(min(23, plan.at_hour))))


def run_plan(plan, now=None):
    """Write the plan's next email and send it for review. Returns the AIDraft (status proposed, or failed)."""
    now = now or timezone.now()
    topic = next_topic(plan)
    ws = WriterSettings.load()
    draft = AIDraft(plan=plan, owner=plan.owner, topic=topic[:300], prompt=plan.brief, reviewers=plan.reviewers,
                    audience=plan.audience, account=plan.account, status="proposed")
    try:
        sources = []
        if plan.use_web:
            sources, _errs = research(ws, query=" ".join(x for x in [topic, plan.brief[:120]] if x))
        result = generate(plan.owner, prompt=plan.brief, topic=topic, instruction_ids=plan.instruction_ids,
                          library_ids=plan.library_ids, background_id=plan.background_id, template_id=plan.template_id, sources=sources)
        save_draft(draft, result)
        notify(draft)
        plan.last_error = ""
    except WriterError as e:
        draft.status, draft.error = "failed", str(e)
        draft.save()
        plan.last_error = str(e)
    plan.topic_index += 1
    plan.last_run = now
    plan.save(update_fields=["topic_index", "last_run", "last_error"])
    return draft


def tick(limit=3):
    """Called by the mail worker: run plans whose time has come."""
    now = timezone.now()
    for plan in AutoPlan.objects.filter(status="active", next_run__lte=now).select_related("owner")[:limit]:
        # Claim it first by moving next_run on, so two workers never write the same email twice.
        nxt = following_run(plan, now)
        if not AutoPlan.objects.filter(pk=plan.pk, next_run=plan.next_run).update(next_run=nxt):
            continue
        plan.next_run = nxt
        try:
            run_plan(plan, now)
        except Exception:
            log.exception("AI writer plan %s failed", plan.pk)
