"""Calendar: appointments, connected Google / Microsoft 365 calendars, Calendly, reminders."""
from django.conf import settings
from django.db import models

from mail.crypto import decrypt, encrypt

USER = settings.AUTH_USER_MODEL


def _secret(name):
    """A property that stores the value encrypted in <name>_enc."""
    def get(self):
        return decrypt(getattr(self, f"{name}_enc"))

    def set_(self, v):
        setattr(self, f"{name}_enc", encrypt(v) if v else "")
    return property(get, set_)


class CalSettings(models.Model):
    """Company-wide calendar settings (one row). The OAuth apps belong to the company's Google / Microsoft admin."""
    key = models.CharField(max_length=10, unique=True, default="main")
    google_client_id = models.CharField(max_length=200, blank=True)
    google_client_secret_enc = models.TextField(blank=True)
    ms_client_id = models.CharField(max_length=200, blank=True)
    ms_client_secret_enc = models.TextField(blank=True)
    ms_tenant = models.CharField(max_length=80, blank=True, default="common", help_text="common, organizations, or your tenant id")
    calendly_token_enc = models.TextField(blank=True, help_text="Calendly personal access token")
    calendly_signing_key_enc = models.TextField(blank=True)
    calendly_webhook = models.CharField(max_length=300, blank=True, help_text="Our webhook subscription at Calendly")
    calendly_new_leads = models.BooleanField(default=True, help_text="Bookings from people who aren't leads yet create a lead.")
    calendly_error = models.TextField(blank=True)
    email_reminders = models.JSONField(default=list, blank=True, help_text="Minutes before, e.g. [1440, 60]")
    sms_reminders = models.JSONField(default=list, blank=True, help_text="Minutes before, e.g. [60]")
    reminder_subject = models.CharField(max_length=300, blank=True, default="Reminder: {{title}} {{when}}")
    reminder_email = models.TextField(blank=True, default="<p>Hi {{first_name}},</p><p>Just a reminder of {{title}} {{when}}.{{where}}</p><p>Talk soon,<br>{{owner}}</p>")
    reminder_sms = models.TextField(blank=True, default="Hi {{first_name}}, a reminder of {{title}} {{when}}. Reply STOP to opt out.")
    worker_seen = models.DateTimeField(null=True, blank=True)

    google_client_secret = _secret("google_client_secret")
    ms_client_secret = _secret("ms_client_secret")
    calendly_token = _secret("calendly_token")
    calendly_signing_key = _secret("calendly_signing_key")

    @classmethod
    def get(cls):
        return cls.objects.get_or_create(key="main", defaults={"email_reminders": [1440, 60], "sms_reminders": [60]})[0]


class CalendarAccount(models.Model):
    PROVIDERS = [("google", "Google Calendar"), ("microsoft", "Microsoft 365 / Outlook")]
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="calendar_accounts")
    provider = models.CharField(max_length=10, choices=PROVIDERS)
    email = models.CharField(max_length=200)
    calendar_id = models.CharField(max_length=300, default="primary", help_text="Google calendar id; Microsoft: empty = the main calendar")
    access_token_enc = models.TextField(blank=True)
    refresh_token_enc = models.TextField(blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    sync_token = models.TextField(blank=True, help_text="Google syncToken / Microsoft deltaLink")
    push = models.BooleanField(default=True, help_text="Appointments made in the CRM are added to this calendar.")
    pull = models.BooleanField(default=True, help_text="Events from this calendar show in the CRM.")
    enabled = models.BooleanField(default=True)
    last_sync = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    access_token = _secret("access_token")
    refresh_token = _secret("refresh_token")

    class Meta:
        unique_together = [("user", "provider", "email")]

    def __str__(self):
        return f"{self.get_provider_display()} {self.email}"


class Appointment(models.Model):
    STATUSES = [("scheduled", "Scheduled"), ("done", "Done"), ("cancelled", "Cancelled"), ("no_show", "No-show")]
    SOURCES = [("crm", "CRM"), ("google", "Google"), ("microsoft", "Microsoft"), ("calendly", "Calendly"), ("ai", "AI agent")]
    owner = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="appointments")
    title = models.CharField(max_length=300)
    start = models.DateTimeField(db_index=True)
    end = models.DateTimeField()
    all_day = models.BooleanField(default=False)
    location = models.CharField(max_length=500, blank=True)
    description = models.TextField(blank=True)
    meet_url = models.URLField(max_length=500, blank=True)
    video = models.BooleanField(default=False, help_text="Ask the owner's calendar for a Google Meet / Teams link.")
    invite = models.BooleanField(default=False, help_text="The owner's calendar emails the contact an invitation.")
    lead_id = models.CharField(max_length=80, blank=True, db_index=True)
    contact_name = models.CharField(max_length=200, blank=True)
    contact_email = models.CharField(max_length=200, blank=True)
    contact_phone = models.CharField(max_length=30, blank=True)
    attendees = models.JSONField(default=list, blank=True, help_text="Other people's emails")
    status = models.CharField(max_length=10, choices=STATUSES, default="scheduled", db_index=True)
    source = models.CharField(max_length=10, choices=SOURCES, default="crm")
    remind = models.BooleanField(default=True, help_text="Send the contact email/text reminders")
    reminders_sent = models.JSONField(default=list, blank=True, help_text="['email:60', 'sms:60'] already sent")
    ext = models.JSONField(default=dict, blank=True, help_text='{"a<calendar account id>": {id, etag}}')
    needs_push = models.BooleanField(default=False, db_index=True, help_text="Changed in the CRM: write it to the owner's calendars")
    calendly_uri = models.CharField(max_length=300, blank=True, db_index=True)
    task_rid = models.CharField(max_length=80, blank=True)
    created_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start"]
        indexes = [models.Index(fields=["owner", "start"])]

    def __str__(self):
        return f"{self.title} {self.start:%Y-%m-%d %H:%M}"
