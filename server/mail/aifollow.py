"""What happens after an AI phone call: collect what was learned, then write the follow-up email.

1. Collect: finish() marks the call collect_state="pending". The mail worker (process) asks Claude to pull the campaign's
   "things to find out" out of the transcript (an email address, best time to call back...) and saves them to the lead:
   an email goes on the contact, everything else on the lead's timeline and custom fields (ai_<key>).
2. Email: queue() puts a placeholder in Email > To review. Once collecting is done, process() has Claude write the email
   in the campaign's style (fill the template / adapt it / write freely). Mode "review" waits for approval; "auto" sends.
   Test calls always wait for review."""
import datetime
import json
import logging
import re
import time

from django.db.models import Q
from django.utils import timezone

from . import engine, providers, render
from .models import MailAccount, Message, Template

log = logging.getLogger("mail")
MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM = """You write the follow-up email a sales rep sends right after a phone call.
You get an email template (already filled in with the lead's details) and what was said on the call.
Keep the template's purpose, structure, tone, links and sign-off. Fill in anything that refers to the call with what
was actually said, and drop sentences that don't fit what happened. Never promise anything that wasn't said on the call,
never invent prices, dates or facts, and don't mention that the call was made by an AI or that this email was written by one.
Write the body as simple HTML (p, br, a, ul, li, strong). Keep any {{...}} merge tags you can't fill exactly as they are."""

STYLE = {
    "fill": "Use the template exactly as written. Only fill in blanks and merge tags with facts from the call; don't reword anything else.",
    "adapt": "Follow the template closely, but adjust a sentence or two so it fits what was said on the call.",
    "free": "Write the email freely in your own words, using the template (if any) and the notes as a guide to purpose, tone, links and sign-off. Keep it short and personal.",
}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.I)

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["subject", "html"],
          "properties": {"subject": {"type": "string"}, "html": {"type": "string"}}}


def key_of(name):
    return (re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_") or "item")[:40]


def collect_items(c):
    out, seen = [], set()
    for x in (c.ai_collect if c else None) or []:
        n = str((x or {}).get("n") or "").strip()[:80]
        k = key_of(n)
        if n and k not in seen:
            seen.add(k)
            out.append({"k": k, "n": n, "ask": bool(x.get("ask"))})
    return out[:15]


def is_email_item(k):
    return "email" in k or k in ("e_mail", "mail")


def email_mode(c):
    return (getattr(c, "ai_email_mode", "") or ("review" if c.ai_email_review else "auto")) if c else "off"


def wants_email(c, outcome):
    """Should this campaign send a follow-up for a call that ended with this disposition key?"""
    if not c or email_mode(c) == "off":
        return False
    if not c.ai_email_tpl and c.ai_email_style != "free":
        return False
    from phone import dialer as D
    d = next((x for x in D.dispositions(c) if x.get("k") == outcome), {})
    if d.get("dnc") or outcome in ("dnc", "do_not_call"):
        return False
    return not c.ai_email_outcomes or not outcome or outcome in c.ai_email_outcomes


def pick_contact(lead, phone):
    """The contact we spoke to (matched by phone), else the first one with an email."""
    from phone.services import norm
    cs = [c for c in (lead or {}).get("contacts") or [] if isinstance(c, dict)]
    if phone:
        for c in cs:
            nums = [norm(x) for x in [c.get("phone")] + list(c.get("otherPhones") or []) if x]
            if phone in nums and c.get("email"):
                return c
    return next((c for c in cs if c.get("email")), None)


def pick_account(c, lead):
    if c.ai_email_from:
        a = MailAccount.objects.filter(pk=c.ai_email_from).first()
        if a:
            return a
    for uid in [str((lead or {}).get("owner") or ""), str(c.owner_id or "")]:
        if uid.isdigit():
            a = MailAccount.objects.filter(user_id=int(uid)).order_by("id").first()
            if a:
                return a
    return MailAccount.objects.filter(shared=True).order_by("id").first()


def collects_email(c):
    return any(is_email_item(x["k"]) for x in collect_items(c))


def queue(a):
    """Called when an AI call ends. Returns the placeholder Message, or None when no email goes out.
    Dialer calls need a lead; test calls (the campaign tried on your own phone) always get a draft to review."""
    c = a.campaign
    test = a.kind == "test"
    if not wants_email(c, a.outcome) or (not a.lead_id and not test):
        return None
    if Message.objects.filter(ai_call=a.pk).exists():
        return None
    lead = engine.lead_data(a.lead_id) if a.lead_id else None
    if engine.is_dnc(lead):
        return None
    contact = pick_contact(lead, a.phone)
    to = [contact["email"]] if contact else []
    if not to and not test and not collects_email(c):
        return None  # nowhere to send it, and the AI isn't asking for an address
    acct = pick_account(c, lead)
    if test and a.user_id:
        acct = MailAccount.objects.filter(user_id=a.user_id).order_by("id").first() or acct
    m = Message(direction="out", folder="review", ai_call=a.pk, ai_state="writing", lead_id=a.lead_id or "", account=acct,
                user=a.user if test and a.user_id else (acct.user if acct else c.owner), to=to,
                subject="Writing the follow-up…", date=timezone.now(), read=False)
    if acct:
        m.from_addr = f"{acct.from_name} <{acct.email}>" if acct.from_name else acct.email
    m.save()
    return m


def transcript_text(a):
    lines = []
    for x in a.transcript or []:
        who = "Rep" if x.get("who") in ("ai", "agent", "assistant") else "Them"
        lines.append(f"{who}: {x.get('text', '')}")
    return "\n".join(lines)


def _claude(key, system, content, schema):
    import anthropic
    client = anthropic.Anthropic(api_key=key, max_retries=2, timeout=120)
    msg = client.beta.messages.create(
        model=MODEL, max_tokens=16000, system=system, messages=[{"role": "user", "content": content}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
        betas=[FALLBACK_BETA], fallbacks="default",
    )
    if msg.stop_reason == "refusal":
        raise RuntimeError("The AI declined.")
    if msg.stop_reason == "max_tokens":
        raise RuntimeError("The answer came out too long.")
    return json.loads(next((b.text for b in msg.content if b.type == "text"), "") or "{}")


COLLECT_SYSTEM = """You read the transcript of a sales phone call and pull out specific facts the person on the call gave.
Only use what the person (\"Them\") actually said or confirmed. If a fact wasn't given, return an empty string for it.
The transcript comes from speech recognition: write email addresses in normal form (\"jo at acme dot com\" -> jo@acme.com),
phone numbers as digits, and keep other answers short (a few words)."""


def ask_collect(key, items, a):
    schema = {"type": "object", "additionalProperties": False, "required": [x["k"] for x in items],
              "properties": {x["k"]: {"type": "string", "description": x["n"]} for x in items}}
    want = "\n".join(f"- {x['k']}: {x['n']}" for x in items)
    out = _claude(key, COLLECT_SYSTEM, f"<facts_to_find>\n{want}\n</facts_to_find>\n\n<transcript>\n{transcript_text(a)[-30000:]}\n</transcript>", schema)
    return {x["k"]: str(out.get(x["k"]) or "").strip()[:300] for x in items}


def put_email(cs, email, phone="", name=""):
    """Add an email to the contact with this phone number (or the first contact). Returns the contact list."""
    from phone import services as S
    email = email.lower()
    nums = lambda c: [S.norm(p) for p in [c.get("phone")] + list(c.get("otherPhones") or []) if p]
    have = {e.lower() for c in cs for e in [c.get("email")] + list(c.get("otherEmails") or []) if e}
    if email in have:
        return cs
    c = next((c for c in cs if phone and phone in nums(c)), None) or (cs[0] if cs else None)
    if c is None:
        cs.append({"name": name or "", "phone": phone or "", "email": email})
    elif not c.get("email"):
        c["email"] = email
    else:
        c["otherEmails"] = list(c.get("otherEmails") or []) + [email]
    return cs


def save_collected(a, values, items):
    """Keep what was found on the call, and put it on the lead: an email on the contact, the rest on the timeline."""
    found = {x["k"]: {"n": x["n"], "v": values.get(x["k"], "")} for x in items if values.get(x["k"])}
    for k, x in list(found.items()):
        if is_email_item(k):
            v = x["v"].replace(" ", "").strip(".").lower()
            if EMAIL_RE.match(v):
                x["v"] = v
            else:
                found.pop(k)
    a.collected = found
    if not found or not a.lead_id:
        return
    from core.models import Record
    from phone import services as S
    rec = Record.objects.filter(collection="leads", rid=a.lead_id).first()
    if rec:
        d = dict(rec.data or {})
        cs = [dict(x) for x in d.get("contacts") or [] if isinstance(x, dict)]
        email = next((x["v"] for k, x in found.items() if is_email_item(k)), "")
        if email:
            d["contacts"] = put_email(cs, email, a.phone, a.contact_name)
        custom = dict(d.get("custom") or {})
        for k, x in found.items():
            if not is_email_item(k):
                custom[f"ai_{k}"] = x["v"]
        d["custom"] = custom
        d["updatedAt"] = int(time.time() * 1000)
        rec.data = d
        rec.save(update_fields=["data", "updated_at"])
    S.log_activity(a.lead_id, "note", "Found out on the AI call:\n" + "\n".join(f"- {x['n']}: {x['v']}" for x in found.values()),
                   "AI call notes", extra={"aiCallId": a.pk})


def collect(a):
    """Step 1 after a call. Always ends in done or error so the email step can go on."""
    from aicalls.models import AISettings
    items = collect_items(a.campaign)
    key = AISettings.load().get_key("anthropic")
    try:
        if items and key and (a.transcript or []):
            save_collected(a, ask_collect(key, items, a), items)
        a.collect_state = "done"
    except Exception as e:
        log.warning("Collecting from AI call %s failed: %s", a.pk, e)
        a.collect_state = "error"
    a.save(update_fields=["collected", "collect_state"])


def meetings_text(a):
    """Meetings the AI booked on this call, for the follow-up email."""
    if not a.lead_id:
        return ""
    from cal.booking import spoken
    from cal.models import Appointment
    out = ""
    for ap in Appointment.objects.filter(lead_id=a.lead_id, source="ai", invite=True, created_at__gte=a.started_at).exclude(status="cancelled"):
        out += (f"Meeting booked on the call: {spoken(ap.start, a.phone)} (their time), {int((ap.end - ap.start).total_seconds() // 60)} minutes. "
                + (f"Video link: {ap.meet_url}" if ap.meet_url else "The calendar invitation they'll get has the video link.") + "\n")
    return out


def ask_claude(key, subject, html, a, style="adapt", brief="", collected=None):
    call = (f"Call summary: {a.summary or '(none)'}\nOutcome: {a.outcome_name or a.outcome or '(none)'}\n"
            f"Contact: {a.contact_name or '(unknown)'}\n"
            + "".join(f"{x['n']}: {x['v']}\n" for x in (collected or {}).values())
            + meetings_text(a)
            + f"\nTranscript:\n{transcript_text(a)[-30000:]}")
    system = SYSTEM + "\n\nHow closely to follow the template: " + STYLE.get(style, STYLE["adapt"])
    if not html.strip():
        system += "\nThere is no template: write the whole email (subject and body) from the notes and the call."
    notes = f"<notes_from_the_team>{brief.strip()}</notes_from_the_team>\n" if brief.strip() else ""
    out = _claude(key, system, f"{notes}<template_subject>{subject}</template_subject>\n<template_body>{html}</template_body>\n\n<call>{call}</call>", SCHEMA)
    return (out.get("subject") or subject).strip(), out.get("html") or html


def write(m):
    """Step 2: fill one placeholder. Falls back to the plain template (merge fields only) if the AI isn't available."""
    from aicalls.models import AICall, AISettings
    a = AICall.objects.select_related("campaign", "user").filter(pk=m.ai_call).first()
    c = a.campaign if a else None
    t = Template.objects.filter(pk=c.ai_email_tpl).first() if c and c.ai_email_tpl else None
    style = (c.ai_email_style if c else "") or "adapt"
    if not a or (not t and style != "free"):
        m.ai_state, m.error, m.subject = "error", "The call or its email template is gone.", m.subject if m.subject != "Writing the follow-up…" else "(no template)"
        m.save(update_fields=["ai_state", "error", "subject"])
        return
    test = a.kind == "test"
    collected = a.collected or {}
    if not m.to:  # nobody's address was on the lead: use the one given on the call, or (test calls) the tester's own
        got = next((x["v"] for k, x in collected.items() if is_email_item(k)), "")
        if not got and test:
            got = (m.account.email if m.account_id else "") or (a.user.email if a.user_id else "")
        m.to = [got] if got else []
    lead = engine.lead_data(m.lead_id) if m.lead_id else None
    want = set(providers.bare(m.to))
    contact = next((x for x in (lead or {}).get("contacts") or [] if (x.get("email") or "").lower() in want), None)
    ctx = render.build_ctx(lead=lead or {"name": a.lead_name or ""}, contact=contact or {"name": a.contact_name or "", "email": (m.to or [""])[0]},
                           sender=m.user, account=m.account, token=m.token)
    subject = render.merge(t.subject, ctx, html=False) if t else ""
    html = render.merge(t.html, ctx) if t else ""
    err = ""
    key = AISettings.load().get_key("anthropic")
    if key:
        try:
            subject, html = ask_claude(key, subject, html, a, style=style, brief=c.ai_email_brief or "", collected=collected)
        except Exception as e:  # keep the plain template so a person can still finish and send it
            log.warning("AI follow-up for call %s failed: %s", a.pk, e)
            err = f"The AI couldn't write this one ({str(e)[:200]})." + (" This is the plain template." if t else "")
    else:
        err = "No Anthropic key in Admin > AI calling, so " + ("this is the plain template." if t else "nothing could be written.")
    if not m.to and not err:
        err = "No email address: none on the lead and none given on the call. Add one, then send."
    m.subject, m.html = (subject or "Following up on our call")[:500], html
    if test:
        m.subject = ("[Test] " + m.subject)[:500]
    m.text = render.html_to_text(html)
    m.snippet = render.snippet(m.text)
    m.files = list(t.files or []) if t else []
    m.ai_state, m.error, m.date = ("error" if err else "ready"), err, timezone.now()
    if not err and not test and email_mode(c) == "auto" and m.account_id and m.to:
        m.folder, m.scheduled_at = "outbox", timezone.now()
    m.save()


def process(limit=10):
    from aicalls.models import AICall
    n = 0
    for a in AICall.objects.filter(collect_state="pending").select_related("campaign").order_by("id")[:limit]:
        if AICall.objects.filter(pk=a.pk, collect_state="pending").update(collect_state="busy"):
            collect(a)
            n += 1
    AICall.objects.filter(collect_state="busy", ended_at__lt=timezone.now() - datetime.timedelta(minutes=10)).update(collect_state="pending")
    waiting = set(AICall.objects.filter(collect_state__in=["pending", "busy"]).values_list("pk", flat=True))
    for m in Message.objects.filter(folder="review", ai_state="writing").select_related("account", "user").order_by("id")[:limit]:
        if m.ai_call in waiting:
            continue  # still finding out what was said (an email address, say)
        if not Message.objects.filter(pk=m.pk, ai_state="writing").update(ai_state="busy"):
            continue
        try:
            write(m)
        except Exception as e:
            log.exception("AI follow-up %s failed", m.pk)
            Message.objects.filter(pk=m.pk).update(ai_state="error", error=str(e)[:500])
        n += 1
    # a worker that died mid-write: try again
    Message.objects.filter(folder="review", ai_state="busy", date__lt=timezone.now() - datetime.timedelta(minutes=10)).update(ai_state="writing")
    return n


def approve(qs):
    """Send the given review messages. Returns how many were queued."""
    now = timezone.now()
    return qs.filter(folder="review").exclude(ai_state__in=["writing", "busy"]).exclude(account__isnull=True).exclude(to=[]) \
        .update(folder="outbox", scheduled_at=now, tries=0, error="")


def review_q(u):
    from .views import sendable_accounts
    if u.is_admin_role or u.is_superuser:
        return Q(folder="review")
    return Q(folder="review") & (Q(user=u) | Q(account__in=sendable_accounts(u)))
