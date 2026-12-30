"""Inline (CID) images: pictures carried inside the email itself, so mail apps that block outside pictures still show them.

An image is embedded when its tag has data-embed (the builder's "Embed in the email" box, or typed in HTML code):
    <img data-embed src="https://example.com/logo.png" alt="Biller Bolt">
When the email is sent, the picture is downloaded, attached as an inline part and the tag points at it (src="cid:…").
Only PNG, JPEG and GIF up to MAX_BYTES are embedded, since every copy of the email carries them. Anything else, or a
picture that can't be fetched, stays a normal linked image, so sending never fails because of it."""
import html as H
import ipaddress
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from email.utils import make_msgid

MAX_BYTES = 300 * 1024
TIMEOUT = 10
KINDS = [(b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpeg"), (b"GIF87a", "gif"), (b"GIF89a", "gif")]

IMG = re.compile(r"<img\b[^>]*>", re.I)
EMBED = re.compile(r"\sdata-embed(?=[\s=/>])", re.I)
SRC = re.compile(r"""(\ssrc\s*=\s*)(["'])(.*?)\2""", re.I | re.S)

_cache = {}  # url -> (fetched at, bytes, subtype), so a blast downloads its logo once, not once per recipient
CACHE_SECONDS = 600


def kind_of(data):
    for magic, sub in KINDS:
        if data.startswith(magic):
            return sub
    return None


def _public_host(host):
    """True when every address the name points to is on the public internet (not this server or the office network)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    return bool(infos) and all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)


class _CheckRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urllib.parse.urlsplit(newurl)
        if u.scheme not in ("http", "https") or not _public_host(u.hostname or ""):
            raise urllib.error.URLError("redirected somewhere private")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(url):
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or not _public_host(u.hostname):
        return None
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (CRM Ninja image embed)", "Accept": "image/*"})
    with urllib.request.build_opener(_CheckRedirect).open(req, timeout=TIMEOUT) as r:
        return r.read(MAX_BYTES + 1)


def _library_file(url):
    """Pictures uploaded to the AI writer library live on this server: read them from disk."""
    from django.conf import settings
    from .models import LibraryItem
    from .render import public_url
    m = re.match(re.escape(public_url()) + r"/e/l/([0-9a-fA-F-]{36})$", url)
    if not m:
        return None
    i = LibraryItem.objects.filter(token=m.group(1)).exclude(file="").first()
    if not i:
        return b""
    base = os.path.normpath(settings.MAIL_FILES_DIR)
    p = os.path.normpath(os.path.join(base, i.file))
    if not p.startswith(base) or not os.path.isfile(p):
        return b""
    with open(p, "rb") as fh:
        return fh.read(MAX_BYTES + 1)


def fetch(url):
    """(bytes, subtype) for an embeddable picture, or None."""
    hit = _cache.get(url)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1:] if hit[1] else None
    try:
        data = _library_file(url)
        if data is None:
            data = _download(url)
    except Exception:
        data = None
    sub = kind_of(data or b"")
    ok = bool(data) and len(data) <= MAX_BYTES and sub
    if len(_cache) > 200:
        _cache.clear()
    _cache[url] = (time.time(), data if ok else None, sub)
    return (data, sub) if ok else None


def _name(url, sub, n):
    base = os.path.basename(urllib.parse.urlsplit(url).path)
    base = re.sub(r"[^A-Za-z0-9._-]", "", base)[:60]
    ext = "jpg" if sub == "jpeg" else sub
    if not base or "." not in base:
        base = f"image{n}.{ext}"
    return base


def embed(html):
    """Returns (html with embedded pictures pointing at cid:…, [{cid, data, subtype, name}]). Unchanged when none."""
    if not html or "data-embed" not in html.lower():
        return html, []
    parts, by_url = [], {}

    def rep(m):
        tag = m.group(0)
        if not EMBED.search(tag):
            return tag
        s = SRC.search(tag)
        if not s:
            return tag
        url = H.unescape(s.group(3).strip())
        if url not in by_url:
            got = fetch(url)
            if not got:
                by_url[url] = None
            else:
                cid = make_msgid(idstring=f"img{len(parts) + 1}", domain="crmninja")
                parts.append({"cid": cid, "data": got[0], "subtype": got[1], "name": _name(url, got[1], len(parts) + 1)})
                by_url[url] = cid
        cid = by_url[url]
        if not cid:
            return tag
        return tag[:s.start()] + f'{s.group(1)}{s.group(2)}cid:{cid[1:-1]}{s.group(2)}' + tag[s.end():]

    return IMG.sub(rep, html), parts
