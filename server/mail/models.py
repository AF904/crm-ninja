"""Email: connected mailboxes, messages, templates, drip campaigns and blasts."""
import uuid

from django.conf import settings
from django.db import models

from .crypto import decrypt, encrypt

USER = settings.AUTH_USER_MODEL

# Ready-made server settings, so people only type their address and password.
PRESETS = {
    "gmail": {"label": "Google Workspace / Gmail", "smtp_host": "smtp.gmail.com", "smtp_port": 465, "smtp_security": "ssl",
              "imap_host": "imap.gmail.com", "imap_port": 993, "sent_folder": "[Gmail]/Sent Mail"},
    "microsoft": {"label": "Microsoft 365 / Outlook", "smtp_host": "smtp.office365.com", "smtp_port": 587, "smtp_security": "starttls",
                  "imap_host": "outlook.office365.com", "imap_port": 993, "sent_folder": "Sent Items"},
    "other": {"label": "Other (IMAP/SMTP)", "smtp_host": "", "smtp_port": 465, "smtp_security": "ssl",
              "imap_host": "", "imap_port": 993, "sent_folder": "Sent"},
    "mailgun": {"label": "Mailgun (sending only)"},
}


class MailAccount(models.Model):
    """A mailbox (IMAP/SMTP) or a Mailgun sending domain."""

    PROVIDERS = [(k, v["label"]) for k, v in PRESETS.items()]
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="mail_accounts")
    provider = models.CharField(max_length=12, choices=PROVIDERS, default="gmail")
    label = models.CharField(max_length=80, blank=True)
    email = models.EmailField()
    from_name = models.CharField(max_length=120, blank=True)
    reply_to = models.EmailField(blank=True)
    shared = models.BooleanField(default=False, help_text="Everyone can send from it (admins only).")
    # Shared mailboxes (marketing@, accounting@, service@): these people, and members of these teams, can read
    # its mail and send from it. Set by Owners and Admins.
    share_users = models.ManyToManyField(USER, blank=True, related_name="shared_mailboxes")
    share_teams = models.ManyToManyField("core.Team", blank=True, related_name="shared_mailboxes")
    # IMAP / SMTP
    username = models.CharField(max_length=200, blank=True)
    smtp_host = models.CharField(max_length=200, blank=True)
    smtp_port = models.PositiveIntegerField(default=465)
    smtp_security = models.CharField(max_length=10, default="ssl", choices=[("ssl", "SSL"), ("starttls", "STARTTLS"), ("none", "None")])
    imap_host = models.CharField(max_length=200, blank=True)
    imap_port = models.PositiveIntegerField(default=993)
    sent_folder = models.CharField(max_length=120, blank=True)
    sync_enabled = models.BooleanField(default=True)
    smtp_username = models.CharField(max_length=200, blank=True, help_text="Sending login, if different from the receiving login.")
    smtp_secret_enc = models.TextField(blank=True)
    tls_skip_verify = models.BooleanField(default=False, help_text="Accept a self-signed certificate on the mail server.")
    # Mailgun
    mailgun_domain = models.CharField(max_length=200, blank=True)
    mailgun_region = models.CharField(max_length=2, default="us", choices=[("us", "US"), ("eu", "EU")])
    secret_enc = models.TextField(blank=True, help_text="Password or API key, encrypted.")
    signature = models.TextField(blank=True)
    daily_limit = models.PositiveIntegerField(default=400)
    sync_state = models.JSONField(default=dict, blank=True)
    last_sync = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.label or self.email} ({self.get_provider_display()})"

    @property
    def secret(self):
        return decrypt(self.secret_enc)

    @secret.setter
    def secret(self, value):
        self.secret_enc = encrypt(value) if value else ""

    @property
    def smtp_secret(self):
        return decrypt(self.smtp_secret_enc) if self.smtp_secret_enc else self.secret

    @smtp_secret.setter
    def smtp_secret(self, value):
        self.smtp_secret_enc = encrypt(value) if value else ""

    @property
    def can_receive(self):
        return self.provider != "mailgun" and bool(self.imap_host)


class Template(models.Model):
    name = models.CharField(max_length=150)
    category = models.CharField(max_length=60, blank=True)
    subject = models.CharField(max_length=300, blank=True)
    html = models.TextField(blank=True)
    design = models.JSONField(default=dict, blank=True, help_text="Drag-and-drop blocks; empty when built in code.")
    shared = models.BooleanField(default=True)
    owner = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    files = models.JSONField(default=list, blank=True, help_text="Attachments sent with every email from this template: [{name,path,size,type}]")
    close_id = models.CharField(max_length=80, blank=True, db_index=True, help_text="Close template it was imported from")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class Snippet(models.Model):
    """A saved signature or footer people pick per email, so one template can go out for different users, DBAs or brands."""
    KINDS = [("signature", "Signature"), ("footer", "Footer")]
    kind = models.CharField(max_length=10, choices=KINDS, default="signature")
    name = models.CharField(max_length=150)
    html = models.TextField(blank=True)
    shared = models.BooleanField(default=True)
    owner = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.kind})"


class Campaign(models.Model):
    KINDS = [("blast", "Blast"), ("drip", "Drip campaign")]
    STATUSES = [("draft", "Draft"), ("scheduled", "Scheduled"), ("running", "Running"), ("paused", "Paused"), ("done", "Finished"), ("cancelled", "Cancelled"),
                ("ended", "Ended (stop date passed)")]
    MODES = [("schedule", "Schedule"), ("now", "Send once now")]
    name = models.CharField(max_length=150)
    kind = models.CharField(max_length=6, choices=KINDS, default="blast")
    status = models.CharField(max_length=10, choices=STATUSES, default="draft")
    owner = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    account = models.ForeignKey(MailAccount, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                help_text="Send from this account. Empty: from each lead owner's own mailbox.")
    steps = models.JSONField(default=list, help_text="[{wait_days, wait_hours, subject, html, template_id}]")
    audience = models.JSONField(default=dict, blank=True, help_text="{group, group_name, all_contacts}")
    start_at = models.DateTimeField(null=True, blank=True)
    stop_at = models.DateTimeField(null=True, blank=True, help_text="After this, nothing more is sent (schedule mode).")
    send_mode = models.CharField(max_length=8, choices=MODES, default="schedule",
                                 help_text="now: send to everyone right away, ignoring start, stop, days, hours and rate.")
    per_hour = models.PositiveIntegerField(default=100, help_text="Most emails sent per hour.")
    send_days = models.JSONField(default=list, blank=True, help_text="0=Mon..6=Sun; empty = any day")
    send_from_hour = models.PositiveSmallIntegerField(default=0)
    send_to_hour = models.PositiveSmallIntegerField(default=24)
    stop_on_reply = models.BooleanField(default=False)
    track_opens = models.BooleanField(default=True)
    track_clicks = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class Enrollment(models.Model):
    STATUSES = [("active", "Active"), ("done", "Finished"), ("replied", "Replied"), ("unsubscribed", "Unsubscribed"),
                ("bounced", "Bounced"), ("stopped", "Stopped"), ("skipped", "Skipped"), ("failed", "Failed")]
    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="enrollments")
    lead_id = models.CharField(max_length=80, db_index=True)
    email = models.EmailField()
    name = models.CharField(max_length=150, blank=True)
    contact = models.JSONField(default=dict, blank=True)
    step = models.PositiveIntegerField(default=0)
    next_at = models.DateTimeField(null=True, blank=True, db_index=True)
    status = models.CharField(max_length=12, choices=STATUSES, default="active")
    note = models.CharField(max_length=300, blank=True)
    source = models.CharField(max_length=150, blank=True, help_text="Lead Group this person was added from")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("campaign", "email")]


class Message(models.Model):
    FOLDERS = [("inbox", "Inbox"), ("sent", "Sent"), ("draft", "Drafts"), ("scheduled", "Scheduled"), ("outbox", "Outbox"),
               ("archive", "Archive"), ("trash", "Trash"), ("failed", "Failed"), ("review", "To review")]
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    account = models.ForeignKey(MailAccount, null=True, on_delete=models.SET_NULL, related_name="messages")
    user = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    lead_id = models.CharField(max_length=80, blank=True, db_index=True)
    campaign = models.ForeignKey(Campaign, null=True, blank=True, on_delete=models.SET_NULL, related_name="messages")
    enrollment = models.ForeignKey(Enrollment, null=True, blank=True, on_delete=models.SET_NULL, related_name="messages")
    direction = models.CharField(max_length=3, choices=[("in", "Received"), ("out", "Sent")], default="out")
    folder = models.CharField(max_length=10, choices=FOLDERS, default="draft", db_index=True)
    message_id = models.CharField(max_length=400, blank=True, db_index=True)
    in_reply_to = models.CharField(max_length=400, blank=True)
    references = models.TextField(blank=True)
    thread_key = models.CharField(max_length=400, blank=True, db_index=True)
    from_addr = models.CharField(max_length=300, blank=True)
    to = models.JSONField(default=list, blank=True)
    cc = models.JSONField(default=list, blank=True)
    bcc = models.JSONField(default=list, blank=True)
    subject = models.CharField(max_length=500, blank=True)
    html = models.TextField(blank=True)
    text = models.TextField(blank=True)
    snippet = models.CharField(max_length=300, blank=True)
    attachments = models.JSONField(default=list, blank=True, help_text="[{name,size,type}] (received only, names)")
    files = models.JSONField(default=list, blank=True, help_text="Attachments to send: [{name,path,size,type}]")
    date = models.DateTimeField(null=True, blank=True, db_index=True)
    scheduled_at = models.DateTimeField(null=True, blank=True, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    read = models.BooleanField(default=True)
    starred = models.BooleanField(default=False)
    snoozed_until = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True)
    tries = models.PositiveSmallIntegerField(default=0)
    track = models.BooleanField(default=True)
    opens = models.PositiveIntegerField(default=0)
    clicks = models.PositiveIntegerField(default=0)
    first_open_at = models.DateTimeField(null=True, blank=True)
    imap_folder = models.CharField(max_length=120, blank=True)
    imap_uid = models.CharField(max_length=40, blank=True)
    ai_call = models.PositiveIntegerField(null=True, blank=True, db_index=True, help_text="AI call this follow-up was written from")
    ai_state = models.CharField(max_length=8, blank=True, help_text="writing, ready or error (AI follow-ups)")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["account", "folder", "date"]), models.Index(fields=["account", "imap_folder", "imap_uid"])]

    def __str__(self):
        return self.subject or "(no subject)"


class Suppression(models.Model):
    """Addresses that must never get bulk email again (unsubscribed, bounced, complained)."""
    email = models.EmailField(unique=True)
    reason = models.CharField(max_length=20, default="unsubscribe")
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.email} ({self.reason})"


class MailSettings(models.Model):
    """Team-wide email settings (admins)."""
    key = models.CharField(max_length=10, unique=True, default="main")
    company = models.CharField(max_length=150, blank=True)
    mailing_address = models.TextField(blank=True, help_text="Required by CAN-SPAM and CASL on bulk email.")
    footer_html = models.TextField(blank=True)
    worker_seen = models.DateTimeField(null=True, blank=True, help_text="Last time the email worker checked in.")

    @classmethod
    def get(cls):
        return cls.objects.get_or_create(key="main")[0]
