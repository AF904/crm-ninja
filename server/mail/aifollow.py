"""Follow-up emails written by AI after an AI phone call.

After a call, queue() puts a placeholder in the "To review" folder. The mail worker calls process(), which asks
Claude to fill the campaign's email template with what was said on the call. With review on (the default) the email
waits until someone approves it; with review off it goes straight to the outbox."""
import datetime
import json
import logging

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

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["subject", "html"],
          "properties": {"subject": {"type": "string"}, "html": {"type": "string"}}}


def wants_email(c, outcome):
    """Should this campaign send a follow-up for a call that ended with this disposition key?"""
    if not c or not c.ai_email_tpl:
        return False
    from phone import dialer as D
    d = next((x for x in D.dispositions(c) if x.get("k") == outcome), {})
    if d.get("dnc") or outcome in ("dnc", "do_not_call"):
        return False
    return not c.ai_email_outcomes or outcome in c.ai_email_outcomes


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


def queue(a):
    """Called when an AI call ends. Returns the placeholder Message, or None when no email goes out."""
    c = a.campaign
    if not a.lead_id or not wants_email(c, a.outcome):
        return None
    if Message.objects.filter(ai_call=a.pk).exists():
        return None
    lead = engine.lead_data(a.lead_id)
    contact = pick_contact(lead, a.phone)
    if not contact:
        return None
    if engine.is_dnc(lead):
        return None
    acct = pick_account(c, lead)
    m = Message(direction="out", folder="review", ai_call=a.pk, ai_state="writing", lead_id=a.lead_id, account=acct,
                user=acct.user if acct else c.owner, to=[contact["email"]], subject="Writing the follow-up…", date=timezone.now(),
                read=False)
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


def ask_claude(key, subject, html, a):
    import anthropic
    client = anthropic.Anthropic(api_key=key, max_retries=2, timeout=120)
    call = (f"Call summary: {a.summary or '(none)'}\nOutcome: {a.outcome_name or a.outcome or '(none)'}\n"
            f"Contact: {a.contact_name or '(unknown)'}\n\nTranscript:\n{transcript_text(a)[-30000:]}")
    msg = client.beta.messages.create(
        model=MODEL, max_tokens=16000, system=SYSTEM,
        messages=[{"role": "user", "content": f"<template_subject>{subject}</template_subject>\n<template_body>{html}</template_body>\n\n<call>{call}</call>"}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=[FALLBACK_BETA], fallbacks="default",
    )
    if msg.stop_reason == "refusal":
        raise RuntimeError("The AI declined to write this email.")
    if msg.stop_reason == "max_tokens":
        raise RuntimeError("The email came out too long.")
    text = next((b.text for b in msg.content if b.type == "text"), "")
    out = json.loads(text)
    return (out.get("subject") or subject).strip(), out.get("html") or html


def write(m):
    """Fill one placeholder. Falls back to the plain template (merge fields only) if the AI isn't available."""
    from aicalls.models import AICall, AISettings
    a = AICall.objects.select_related("campaign").filter(pk=m.ai_call).first()
    c = a.campaign if a else None
    t = Template.objects.filter(pk=c.ai_email_tpl).first() if c else None
    if not a or not t:
        m.ai_state, m.error, m.subject = "error", "The call or its email template is gone.", m.subject if m.subject != "Writing the follow-up…" else "(no template)"
        m.save(update_fields=["ai_state", "error", "subject"])
        return
    lead = engine.lead_data(m.lead_id)
    want = set(providers.bare(m.to))
    contact = next((x for x in (lead or {}).get("contacts") or [] if (x.get("email") or "").lower() in want), None)
    ctx = render.build_ctx(lead=lead, contact=contact or {"email": (m.to or [""])[0]}, sender=m.user, account=m.account, token=m.token)
    subject, html = render.merge(t.subject, ctx, html=False), render.merge(t.html, ctx)
    err = ""
    key = AISettings.load().get_key("anthropic")
    if key:
        try:
            subject, html = ask_claude(key, subject, html, a)
        except Exception as e:  # keep the plain template so a person can still finish and send it
            log.warning("AI follow-up for call %s failed: %s", a.pk, e)
            err = f"The AI couldn't write this one ({str(e)[:200]}). This is the plain template."
    else:
        err = "No Anthropic key in AI settings, so this is the plain template."
    m.subject, m.html = subject[:500], html
    m.text = render.html_to_text(html)
    m.snippet = render.snippet(m.text)
    m.files = list(t.files or [])
    m.ai_state, m.error, m.date = ("error" if err else "ready"), err, timezone.now()
    if not err and not c.ai_email_review and m.account_id:
        m.folder, m.scheduled_at = "outbox", timezone.now()
    m.save()


def process(limit=10):
    n = 0
    for m in Message.objects.filter(folder="review", ai_state="writing").select_related("account", "user").order_by("id")[:limit]:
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
    return qs.filter(folder="review").exclude(ai_state__in=["writing", "busy"]).exclude(account__isnull=True) \
        .update(folder="outbox", scheduled_at=now, tries=0, error="")


def review_q(u):
    from .views import sendable_accounts
    if u.is_admin_role or u.is_superuser:
        return Q(folder="review")
    return Q(folder="review") & (Q(user=u) | Q(account__in=sendable_accounts(u)))
