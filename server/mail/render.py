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


def add_signature(merged, raw, account, sig_html=None):
    """Add the signature: a saved one picked for this email (sig_html, merge fields already filled in), or else the
    signature of the address it sends from. Not added when the email already places one: {{user.signature}}, or a saved
    signature inserted while editing (data-crm-sig). Built templates mark where their content box ends: the signature
    goes inside it, above the footer."""
    sig = (sig_html if sig_html is not None else (account.signature if account else "") or "").strip()
    if not sig or "user.signature" in (raw or "") or "data-crm-sig" in (raw or ""):
        return merged
    block = f'<br><br><div data-sig>{sig}</div>'
    if "<!--crm-footer-->" in merged:
        return merged.replace("<!--crm-footer-->", block + "<!--crm-footer-->", 1)
    return merged + block


def with_footer(merged, token, raw, extra=None, own_address=False):
    """Put the bulk-email footer inside the email's content box when the template marks the spot."""
    f = footer(token, raw, extra, own_address)
    if "<!--crm-footer-->" in merged:
        return merged.replace("<!--crm-footer-->", f, 1)
    return merged + f


def uses_own_address(step, raw, extra):
    """True when an email step asked for its saved footer to stand in for the team company name and mailing address.
    Only counts when there is such a footer: one picked for the step, or one inserted into the email while editing."""
    return bool((step or {}).get("own_address")) and (bool(extra) or "data-crm-footer" in (raw or ""))


def footer(token, html, extra=None, own_address=False):
    """The bulk-email footer. extra: a saved footer picked for this email, in place of the team footer ("" = none).
    The top part is left out when the email already has a saved footer inserted while editing (data-crm-footer).
    The company name and mailing address from team settings are added unless own_address (the email's saved footer
    carries its own, for a DBA or another brand). The unsubscribe link is always added (CAN-SPAM and CASL)."""
    from .models import MailSettings
    ms = MailSettings.get()
    bits = []
    top = ms.footer_html if extra is None else extra
    if top and "data-crm-footer" not in (html or ""):
        bits.append(top)
    who = "" if own_address else ", ".join(x for x in [H.escape(ms.company), H.escape(ms.mailing_address).replace("\n", ", ")] if x)
    if who:
        bits.append(who)
    if "unsubscribe_url" not in (html or "") and token:
        bits.append(f'<a href="{unsubscribe_url(token)}" style="color:#7a7f99">Unsubscribe</a>')
    if not bits:
        return ""
    return ('<div style="margin-top:28px;padding-top:12px;border-top:1px solid #e3e5ee;font:12px/1.5 Arial,sans-serif;color:#7a7f99">'
            + "<br>".join(bits) + "</div>")


def snippets_for(step, ctx):
    """The saved signature and footer an email step picked, merge fields filled in.
    Returns (sig_html or None for the sender's own signature, footer_html: None = team footer, "" = no extra footer)."""
    from .models import Snippet
    step = step or {}
    sig = foot = None
    sid = step.get("sig_id")
    if sid not in (None, "", "none"):
        sn = Snippet.objects.filter(pk=_int(sid), kind="signature").first()
        if sn:
            sig = merge(sn.html, ctx)
    fid = step.get("footer_id")
    if fid == "none":
        foot = ""
    elif fid not in (None, ""):
        sn = Snippet.objects.filter(pk=_int(fid), kind="footer").first()
        if sn:
            foot = merge(sn.html, ctx)
    return sig, foot


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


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
