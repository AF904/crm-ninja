"""Merge fields, tracking links, compliance footer and plain-text versions of emails."""
import hashlib
import hmac
import html as H
import re
from html.parser import HTMLParser
from urllib.parse import quote

from django.conf import settings
from django.utils import timezone

MERGE = re.compile(r"\{\{\s*([a-zA-Z_]+(?:\.[A-Za-z0-9_]+)?)\s*(?:\|\s*([^}]*?))?\s*\}\}")


def public_url():
    return getattr(settings, "PUBLIC_URL", "http://localhost:8090").rstrip("/")


def sign(*parts):
    return hmac.new(settings.SECRET_KEY.encode(), "|".join(parts).encode(), hashlib.sha256).hexdigest()[:20]


def unsubscribe_url(token):
    return f"{public_url()}/e/u/{token}"


def contact_ctx(c):
    c = c or {}
    name = (c.get("name") or "").strip()
    parts = name.split()
    d = {"name": name, "first_name": parts[0] if parts else "", "last_name": " ".join(parts[1:]) if len(parts) > 1 else "",
         "email": c.get("email") or "", "phone": c.get("phone") or "", "title": c.get("title") or ""}
    for k, v in (c.get("custom") or {}).items():
        d.setdefault(k, v)
    return d


def lead_ctx(lead):
    lead = lead or {}
    d = {k: lead.get(k, "") for k in ("name", "url", "address", "source", "stage", "desc")}
    d["value"] = lead.get("value") or ""
    for k, v in (lead.get("custom") or {}).items():
        d.setdefault(k, v)
    return d


def build_ctx(lead=None, contact=None, sender=None, account=None, token=None):
    from .models import MailSettings
    ms = MailSettings.get()
    uname = account.from_name if account and account.from_name else (sender.display_name if sender else "")
    company = {"name": ms.company, "address": ms.mailing_address}
    return {
        "lead": lead_ctx(lead), "contact": contact_ctx(contact),
        "user": {"name": uname, "first_name": (uname.split() or [""])[0], "last_name": " ".join(uname.split()[1:]),
                 "email": account.email if account else (sender.email if sender else ""),
                 "signature": account.signature if account else ""},
        "company": company, "organization": company,  # organization.*: Close's name for it, in imported templates
        "unsubscribe_url": unsubscribe_url(token) if token else "#",
        "today": timezone.localdate().strftime("%B %-d, %Y"),
    }


def merge(text, ctx, html=True):
    def rep(m):
        key, fallback = m.group(1), (m.group(2) or "")
        if "." in key:
            a, b = key.split(".", 1)
            v = (ctx.get(a) or {}).get(b, "") if isinstance(ctx.get(a), dict) else ""
        else:
            v = ctx.get(key, "")
        v = "" if v is None else str(v)
        if not v.strip():
            v = fallback
        if key == "user.signature" or key == "unsubscribe_url" or not html:
            return v
        return H.escape(v)
    return MERGE.sub(rep, text or "")


def add_signature(merged, raw, account):
    """Add the signature of the address the email sends from, unless the email already places one with
    {{user.signature}}. Built templates mark where their content box ends: the signature goes inside it, above the footer."""
    sig = (account.signature or "").strip() if account else ""
    if not sig or "user.signature" in (raw or ""):
        return merged
    block = f'<br><br><div data-sig>{account.signature}</div>'
    if "<!--crm-footer-->" in merged:
        return merged.replace("<!--crm-footer-->", block + "<!--crm-footer-->", 1)
    return merged + block


def with_footer(merged, token, raw):
    """Put the bulk-email footer inside the email's content box when the template marks the spot."""
    f = footer(token, raw)
    if "<!--crm-footer-->" in merged:
        return merged.replace("<!--crm-footer-->", f, 1)
    return merged + f


def footer(token, html):
    from .models import MailSettings
    ms = MailSettings.get()
    bits = []
    if ms.footer_html:
        bits.append(ms.footer_html)
    who = ", ".join(x for x in [H.escape(ms.company), H.escape(ms.mailing_address).replace("\n", ", ")] if x)
    if who:
        bits.append(who)
    if "unsubscribe_url" not in (html or "") and token:
        bits.append(f'<a href="{unsubscribe_url(token)}" style="color:#7a7f99">Unsubscribe</a>')
    if not bits:
        return ""
    return ('<div style="margin-top:28px;padding-top:12px;border-top:1px solid #e3e5ee;font:12px/1.5 Arial,sans-serif;color:#7a7f99">'
            + "<br>".join(bits) + "</div>")


HREF = re.compile(r'(<a\b[^>]*?\bhref\s*=\s*)(["\'])(https?://[^"\']+)\2', re.I)


def add_tracking(html, token, opens=True, clicks=True):
    t = str(token)
    if clicks:
        def rep(m):
            url = H.unescape(m.group(3))
            if "/e/u/" in url:
                return m.group(0)
            return f'{m.group(1)}{m.group(2)}{public_url()}/e/c/{t}?u={quote(url, safe="")}&s={sign(t, url)}{m.group(2)}'
        html = HREF.sub(rep, html)
    if opens:
        html += f'<img src="{public_url()}/e/o/{t}.gif" width="1" height="1" alt="" style="display:block;border:0;width:1px;height:1px">'
    return html


def wrap(html):
    """Make a full HTML document so every mail app shows it the same way."""
    if re.search(r"<html[\s>]", html or "", re.I):
        return html
    return ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>'
            f'<body style="margin:0;padding:0">{html}</body></html>')


class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "h1", "h2", "h3", "h4", "li", "table", "blockquote"}

    def __init__(self):
        super().__init__()
        self.out, self.href, self.skip = [], None, 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "head", "title"):
            self.skip += 1
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag == "li":
            self.out.append("• ")
        if tag == "a":
            self.href = dict(attrs).get("href")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head", "title"):
            self.skip = max(0, self.skip - 1)
        if tag == "a" and self.href and self.href.startswith("http"):
            self.out.append(f" ({self.href})")
            self.href = None
        if tag in ("p", "h1", "h2", "h3", "table"):
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(html):
    p = _Text()
    try:
        p.feed(html or "")
    except Exception:
        return re.sub(r"<[^>]+>", " ", html or "")
    t = re.sub(r"[ \t\xa0]+", " ", "".join(p.out))
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", t).strip()


def snippet(text):
    return re.sub(r"\s+", " ", text or "").strip()[:200]
