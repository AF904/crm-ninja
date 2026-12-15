"""Phone: providers (Twilio, voip.ms, practice), numbers, calls, texts, Do Not Call,
and the predictive dialer (campaigns, lead queue, agent sessions)."""
from django.conf import settings
from django.db import models

from mail.crypto import decrypt, encrypt

USER = settings.AUTH_USER_MODEL


class PhoneProvider(models.Model):
    KINDS = [("twilio", "Twilio"), ("voipms", "voip.ms"), ("practice", "Practice mode (no real calls)")]
    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=10, choices=KINDS)
    enabled = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False, help_text="Used for calls and texts when a number doesn't say otherwise.")
    account = models.CharField(max_length=120, blank=True, help_text="Twilio Account SID, or voip.ms API username (your login email).")
    secret_enc = models.TextField(blank=True, help_text="Twilio Auth Token or voip.ms API password, encrypted.")
    api_key_sid = models.CharField(max_length=64, blank=True)
    api_secret_enc = models.TextField(blank=True)
    app_sid = models.CharField(max_length=64, blank=True, help_text="Twilio TwiML App used by browser calling.")
    cps = models.FloatField(default=1.0, help_text="Most new calls started per second (Twilio's default is 1).")
    config = models.JSONField(default=dict, blank=True)
    last_error = models.TextField(blank=True)
    last_check = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.get_kind_display()})"

    @property
    def secret(self):
        return decrypt(self.secret_enc)

    @secret.setter
    def secret(self, v):
        self.secret_enc = encrypt(v) if v else ""

    @property
    def api_secret(self):
        return decrypt(self.api_secret_enc)

    @api_secret.setter
    def api_secret(self, v):
        self.api_secret_enc = encrypt(v) if v else ""

    @property
    def can_browser_call(self):
        return self.kind == "practice" or (self.kind == "twilio" and bool(self.api_key_sid and self.app_sid))

    @property
    def can_dial(self):
        return self.kind in ("twilio", "practice")


class PhoneNumber(models.Model):
    provider = models.ForeignKey(PhoneProvider, on_delete=models.CASCADE, related_name="numbers")
    number = models.CharField(max_length=20, unique=True, help_text="+15551234567")
    label = models.CharField(max_length=80, blank=True)
    sid = models.CharField(max_length=64, blank=True)
    region = models.CharField(max_length=80, blank=True, help_text="State or province, for local presence.")
    voice = models.BooleanField(default=True)
    sms = models.BooleanField(default=True)
    dialer = models.BooleanField(default=True, help_text="May be used as caller ID by the dialer.")
    routed = models.BooleanField(default=False, help_text="Incoming calls and texts come to CRM Ninja.")
    ring_users = models.ManyToManyField(USER, blank=True, related_name="ring_numbers",
                                        help_text="Who rings for incoming calls. Empty: everyone who is signed in to the phone.")
    owner = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="own_numbers",
                              help_text="Default caller ID for this person.")
    voicemail = models.BooleanField(default=True)
    forward_to = models.CharField(max_length=20, blank=True, help_text="If nobody answers, forward here instead of voicemail.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["number"]

    def __str__(self):
        return f"{self.label} {self.number}".strip()


class PhoneSettings(models.Model):
    key = models.CharField(max_length=10, unique=True, default="main")
    record_calls = models.BooleanField(default=False)
    recording_notice = models.CharField(max_length=300, blank=True, default="This call may be recorded for quality.")
    voicemail_greeting = models.TextField(blank=True, default="Sorry we missed your call. Please leave a message after the tone.")
    ring_secs = models.PositiveSmallIntegerField(default=25)
    default_country = models.CharField(max_length=2, default="US")
    calling_hours = models.BooleanField(default=True, help_text="Suggested: only dial between the hours below in the lead's own time zone.")
    hours_start = models.CharField(max_length=5, default="08:00")
    hours_end = models.CharField(max_length=5, default="21:00")
    dnc_check = models.BooleanField(default=True, help_text="Never dial or text numbers on the Do Not Call list.")
    sms_opt_out_text = models.CharField(max_length=120, blank=True, default="Reply STOP to opt out.")
    sms_per_minute = models.PositiveIntegerField(default=30, help_text="Bulk texts sent per minute.")
    worker_seen = models.DateTimeField(null=True, blank=True)
    line_lookup = models.BooleanField(default=True, help_text="Look up whether numbers are landlines or cell phones (Twilio Lookup, about $0.008 a number, saved). Used by AI and broadcast campaigns.")

    @classmethod
    def load(cls):
        return cls.objects.get_or_create(key="main")[0]

    def __str__(self):
        return "Phone settings"


class LineType(models.Model):
    """What kind of line a number is (Twilio Lookup line type intelligence), saved so each number is looked up once."""
    number = models.CharField(max_length=20, unique=True)
    type = models.CharField(max_length=20, blank=True, help_text="landline, mobile, fixedVoip, nonFixedVoip, tollFree, unknown...")
    carrier = models.CharField(max_length=150, blank=True)
    checked_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.number} {self.type}"


class DncEntry(models.Model):
    number = models.CharField(max_length=20, unique=True)
    reason = models.CharField(max_length=120, blank=True)
    source = models.CharField(max_length=20, default="manual", choices=[("manual", "Added by hand"), ("import", "Imported"),
                                                                        ("sms_stop", "Texted STOP"), ("disposition", "Dialer disposition"),
                                                                        ("broadcast", "Pressed 9 on a voice broadcast")])
    added_by = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at"]
        verbose_name = "Do Not Call entry"

    def __str__(self):
        return self.number


def default_book_days():
    return [0, 1, 2, 3, 4]


def default_collect():
    return [{"n": "Email address", "ask": True}, {"n": "Best time to call back", "ask": False}, {"n": "Decision maker", "ask": False}]


class DialerCampaign(models.Model):
    MODES = [("predictive", "Predictive (several lines per agent)"), ("power", "Power (one line per ready agent)"),
             ("preview", "Preview (agent sees the lead, then dials)"), ("ai", "AI agent (the AI talks to people who answer)"),
             ("broadcast", "Voice broadcast (a recorded message; press 1 for an agent)")]
    STATUSES = [("draft", "Draft"), ("running", "Running"), ("paused", "Paused"), ("done", "Finished")]
    AMD = [("connect", "Connect to an agent anyway"), ("hangup", "Hang up"), ("voicemail", "Leave a voicemail message")]
    name = models.CharField(max_length=150)
    status = models.CharField(max_length=8, choices=STATUSES, default="draft")
    mode = models.CharField(max_length=10, choices=MODES, default="predictive")
    owner = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    provider = models.ForeignKey(PhoneProvider, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    caller_ids = models.JSONField(default=list, blank=True, help_text="Number ids to call from. Empty: every number marked for the dialer.")
    local_presence = models.BooleanField(default=True, help_text="Call from the number closest to the lead (same area code, then same state).")
    auto_ratio = models.BooleanField(default=True, help_text="Adjust lines per agent automatically from the answer rate.")
    dial_ratio = models.FloatField(default=2.0, help_text="Lines per ready agent (or the starting value when automatic).")
    max_ratio = models.FloatField(default=4.0)
    max_abandon_pct = models.FloatField(null=True, blank=True, default=3.0,
                                        help_text="Suggested 3% (the US FCC limit). Empty = no limit.")
    abandon_wait_secs = models.PositiveSmallIntegerField(default=2, help_text="Seconds an answered call waits for a free agent.")
    abandon_message = models.CharField(max_length=300, blank=True,
                                       default="Sorry, we were calling to follow up with you. We'll call back soon. To be removed from our list, call us back and ask.")
    amd = models.BooleanField(default=True, help_text="Answering machine detection.")
    amd_action = models.CharField(max_length=10, choices=AMD, default="hangup")
    vm_drop_text = models.TextField(blank=True)
    vm_drop_url = models.URLField(blank=True, help_text="Recorded message to play instead of the text.")
    ring_timeout = models.PositiveSmallIntegerField(default=22)
    wrap_secs = models.PositiveSmallIntegerField(default=0, help_text="Seconds after a call before the agent is made ready again. 0 = wait for a disposition.")
    max_attempts = models.PositiveSmallIntegerField(default=3)
    retry_minutes = models.PositiveIntegerField(default=120)
    retry_on = models.JSONField(default=list, blank=True, help_text="Results to call again: no-answer, busy, machine, failed, abandoned.")
    all_numbers = models.BooleanField(default=True, help_text="Try every contact's number on the lead, not only the first.")
    calling_hours = models.BooleanField(default=True)
    hours_start = models.CharField(max_length=5, default="08:00")
    hours_end = models.CharField(max_length=5, default="21:00")
    days = models.JSONField(default=list, blank=True, help_text="0=Mon..6=Sun. Empty: every day.")
    record = models.BooleanField(default=False)
    script = models.TextField(blank=True)
    dispositions = models.JSONField(default=list, blank=True)
    agents = models.ManyToManyField(USER, blank=True, related_name="dialer_campaigns", help_text="Empty: anyone with dialer access.")
    lead_group = models.CharField(max_length=80, blank=True)
    lead_group_name = models.CharField(max_length=150, blank=True)
    lead_groups = models.JSONField(default=list, blank=True, help_text="Lead Groups loaded into the queue: [{id, name, added, at}] in the order they were added.")
    # AI agent (Admin > AI calling has the keys and the voice library). Used when mode is "ai".
    AI_TRANSFER = [("agents", "The next free agent on this campaign"), ("number", "A phone number"), ("none", "Don't transfer")]
    ai_enabled = models.BooleanField(default=False, help_text="An AI agent talks to people who answer.")
    ai_voice_id = models.CharField(max_length=120, blank=True, help_text="Mistral voice. Empty: the default voice.")
    ai_voice_name = models.CharField(max_length=120, blank=True)
    ai_opening_line = models.TextField(blank=True, help_text="Said after the AI disclosure line.")
    ai_script = models.TextField(blank=True, help_text="Instructions for the AI: who it is, what to say, what not to say.")
    ai_goal = models.CharField(max_length=300, blank=True, help_text="What a good call ends with, e.g. book a callback.")
    ai_transfer_to = models.CharField(max_length=8, choices=AI_TRANSFER, default="agents")
    ai_transfer_number = models.CharField(max_length=20, blank=True)
    ai_max_minutes = models.PositiveSmallIntegerField(default=5, help_text="The AI wraps up and hangs up after this long.")
    ai_consent_only = models.BooleanField(default=True, help_text="AI and broadcast calls: only call contacts who agreed (suggested; US law needs consent for AI and recorded calls to cell phones).")
    consent_landlines = models.BooleanField(default=True, help_text="With consent required: landlines can be called without it (business landlines; looked up with Twilio). Cell phones and internet (VoIP) numbers still need consent.")
    nonconsent_campaign = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                            help_text="Leads this campaign can't call (no consent, not a landline) move to this campaign for people to call.")
    bc_message_text = models.TextField(blank=True, help_text="Voice broadcast: what people hear (read out), unless a recording is given.")
    bc_message_url = models.URLField(blank=True, help_text="Voice broadcast: a recorded message (MP3 or WAV link).")
    bc_press1 = models.BooleanField(default=True, help_text="Voice broadcast: press 1 to talk to an agent on this campaign.")
    bc_no_agent_text = models.CharField(max_length=300, blank=True, default="Sorry, everyone is busy right now. We'll call you back shortly.")
    bc_voicemail_only = models.BooleanField(default=False, help_text="Voice broadcast: only leave voicemails. People who answer hear a short line and the call ends.")
    ai_email_tpl = models.PositiveIntegerField(null=True, blank=True, help_text="Email template the AI fills in after a call (mail.Template id). Empty: no follow-up email.")
    ai_email_from = models.PositiveIntegerField(null=True, blank=True, help_text="Mailbox to send from (mail.MailAccount id). Empty: the lead owner's mailbox.")
    ai_email_review = models.BooleanField(default=True, help_text="Follow-up emails wait in Emails to Review until someone approves them.")
    ai_email_outcomes = models.JSONField(default=list, blank=True, help_text="Disposition keys that get an email. Empty: every answered call except Do Not Call.")
    AI_EMAIL_MODES = [("off", "No follow-up email"), ("review", "Draft it and wait for review"), ("auto", "Send it automatically")]
    AI_EMAIL_STYLES = [("fill", "Use the template as it is, only fill in the blanks"),
                       ("adapt", "Follow the template, adjust a little to the call"),
                       ("free", "Write freely, using the template and notes as a guide")]
    ai_email_mode = models.CharField(max_length=8, choices=AI_EMAIL_MODES, default="off")
    ai_email_style = models.CharField(max_length=8, choices=AI_EMAIL_STYLES, default="adapt")
    ai_email_brief = models.TextField(blank=True, help_text="Notes for the AI on what the follow-up email should do or include.")
    ai_collect = models.JSONField(default=default_collect, blank=True,
                                  help_text='What the AI finds out on each call: [{"n": "Email address", "ask": true}]. Saved to the lead after the call.')
    # AI books video meetings on a calendar, and (optionally) puts its own callbacks on the calendar too
    ai_book = models.BooleanField(default=False, help_text="The AI can book video meetings on the calendar when someone wants one.")
    ai_book_user = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                     help_text="Whose calendar meetings go on. Empty: the lead's owner (or the campaign owner).")
    ai_book_minutes = models.PositiveSmallIntegerField(default=30, help_text="Length of a meeting the AI books.")
    ai_book_title = models.CharField(max_length=200, blank=True, default="Intro call: {{lead.name}}")
    ai_book_start = models.CharField(max_length=5, default="09:00", help_text="Earliest meeting start, in the host's time (the CRM's time zone).")
    ai_book_end = models.CharField(max_length=5, default="17:00", help_text="Meetings end by then.")
    ai_book_days = models.JSONField(default=default_book_days, blank=True, help_text="0=Mon..6=Sun.")
    ai_book_notice = models.PositiveSmallIntegerField(default=2, help_text="Hours from now before the first time the AI offers.")
    ai_book_link = models.CharField(max_length=500, blank=True, help_text="Meeting link to use when the host's calendar can't make one (e.g. a Zoom room).")
    ai_callback_calendar = models.BooleanField(default=False, help_text="Callbacks the AI agrees to also go on the calendar (they stay tasks too).")
    quick = models.BooleanField(default=False, help_text="A one-person calling list started from the Leads or Calls list (Start calling).")
    ai_concurrent = models.PositiveSmallIntegerField(default=3, help_text="Most AI calls at the same time (AI mode paces by this instead of ready agents).")
    cur_ratio = models.FloatField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.name


DEFAULT_DISPOSITIONS = [
    {"k": "interested", "n": "Interested", "done": True},
    {"k": "appointment", "n": "Appointment set", "done": True},
    {"k": "sale", "n": "Sale", "done": True},
    {"k": "callback", "n": "Call back", "callback": True},
    {"k": "not_interested", "n": "Not interested", "done": True},
    {"k": "voicemail", "n": "Left voicemail", "retry": True},
    {"k": "no_answer", "n": "No answer", "retry": True},
    {"k": "gatekeeper", "n": "Gatekeeper", "retry": True},
    {"k": "wrong_number", "n": "Wrong number", "next_number": True},
    {"k": "dnc", "n": "Do not call", "dnc": True, "done": True},
]


class DialerLead(models.Model):
    STATUSES = [("pending", "Waiting"), ("preview", "With an agent (preview)"), ("dialing", "Dialing"), ("connected", "On a call"),
                ("callback", "Call back"), ("done", "Done"), ("dnc", "Do Not Call"), ("failed", "Out of attempts"), ("skipped", "Skipped")]
    campaign = models.ForeignKey(DialerCampaign, on_delete=models.CASCADE, related_name="queue")
    lead_id = models.CharField(max_length=80, db_index=True)
    lead_name = models.CharField(max_length=200, blank=True)
    phones = models.JSONField(default=list, help_text="[{phone, name}] in dialing order")
    phone_idx = models.PositiveSmallIntegerField(default=0)
    phone = models.CharField(max_length=20, blank=True, help_text="Number to dial next")
    contact_name = models.CharField(max_length=150, blank=True)
    source_group = models.CharField(max_length=80, blank=True, help_text="The Lead Group this lead was loaded from.")
    status = models.CharField(max_length=10, choices=STATUSES, default="pending", db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_attempt = models.DateTimeField(null=True, blank=True)
    next_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_result = models.CharField(max_length=100, blank=True)
    last_disposition = models.CharField(max_length=60, blank=True)
    callback_user = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    held_by = models.ForeignKey("AgentSession", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    priority = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("campaign", "lead_id")]
        indexes = [models.Index(fields=["campaign", "status", "next_at"])]

    def __str__(self):
        return f"{self.lead_name} {self.phone}"


class AgentSession(models.Model):
    STATES = [("offline", "Offline"), ("connecting", "Connecting"), ("ready", "Ready"), ("reserved", "Dialing for agent"),
              ("on_call", "On a call"), ("wrap", "Wrap-up"), ("paused", "Paused")]
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="agent_sessions")
    campaign = models.ForeignKey(DialerCampaign, on_delete=models.CASCADE, related_name="sessions")
    state = models.CharField(max_length=10, choices=STATES, default="connecting", db_index=True)
    since = models.DateTimeField(auto_now_add=True)
    pause_reason = models.CharField(max_length=60, blank=True)
    agent_call_sid = models.CharField(max_length=64, blank=True)
    current_call = models.ForeignKey("Call", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    current_lead = models.ForeignKey(DialerLead, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    pause_after = models.BooleanField(default=False)
    wrap_until = models.DateTimeField(null=True, blank=True)
    last_seen = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    calls = models.PositiveIntegerField(default=0)
    talk_secs = models.PositiveIntegerField(default=0)
    idle_since = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"{self.user} on {self.campaign}"

    @property
    def conference(self):
        return f"crmninja-agent-{self.pk}"


class Call(models.Model):
    STATUSES = [("queued", "Queued"), ("ringing", "Ringing"), ("in-progress", "In progress"), ("completed", "Completed"),
                ("busy", "Busy"), ("no-answer", "No answer"), ("failed", "Failed"), ("canceled", "Canceled"),
                ("voicemail", "Voicemail"), ("abandoned", "Abandoned"), ("machine", "Answering machine"), ("logged", "Logged by hand")]
    KINDS = [("manual", "Phone"), ("dialer", "Dialer"), ("inbound", "Incoming"), ("monitor", "Monitoring"), ("agent", "Agent line"),
             ("ai", "AI test call")]
    provider = models.ForeignKey(PhoneProvider, null=True, blank=True, on_delete=models.SET_NULL, related_name="calls")
    sid = models.CharField(max_length=64, blank=True, db_index=True)
    child_sid = models.CharField(max_length=64, blank=True, db_index=True)
    direction = models.CharField(max_length=3, choices=[("in", "Incoming"), ("out", "Outgoing")], default="out")
    kind = models.CharField(max_length=8, choices=KINDS, default="manual")
    from_number = models.CharField(max_length=24, blank=True, db_index=True)
    to_number = models.CharField(max_length=24, blank=True, db_index=True)
    user = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="calls")
    lead_id = models.CharField(max_length=80, blank=True, db_index=True)
    lead_name = models.CharField(max_length=200, blank=True)
    contact_name = models.CharField(max_length=150, blank=True)
    status = models.CharField(max_length=12, choices=STATUSES, default="queued", db_index=True)
    answered_by = models.CharField(max_length=24, blank=True)
    started_at = models.DateTimeField(auto_now_add=True, db_index=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    duration = models.PositiveIntegerField(default=0)
    recording_sid = models.CharField(max_length=64, blank=True)
    recording_url = models.URLField(max_length=500, blank=True)
    recording_secs = models.PositiveIntegerField(default=0)
    disposition = models.CharField(max_length=60, blank=True)
    notes = models.TextField(blank=True)
    campaign = models.ForeignKey(DialerCampaign, null=True, blank=True, on_delete=models.SET_NULL, related_name="calls")
    dialer_lead = models.ForeignKey(DialerLead, null=True, blank=True, on_delete=models.SET_NULL, related_name="calls")
    agent = models.ForeignKey(AgentSession, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    logged = models.BooleanField(default=False, help_text="Written to the lead's activity timeline.")
    seen = models.BooleanField(default=True)
    error = models.TextField(blank=True)
    meta = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"{self.get_direction_display()} {self.to_number if self.direction == 'out' else self.from_number}"


class Sms(models.Model):
    STATUSES = [("queued", "Queued"), ("sending", "Sending"), ("sent", "Sent"), ("delivered", "Delivered"), ("received", "Received"),
                ("failed", "Failed"), ("undelivered", "Undelivered")]
    provider = models.ForeignKey(PhoneProvider, null=True, blank=True, on_delete=models.SET_NULL, related_name="texts")
    sid = models.CharField(max_length=64, blank=True, db_index=True)
    direction = models.CharField(max_length=3, choices=[("in", "Received"), ("out", "Sent")], default="out")
    from_number = models.CharField(max_length=24, db_index=True)
    to_number = models.CharField(max_length=24, db_index=True)
    body = models.TextField(blank=True)
    media = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=12, choices=STATUSES, default="queued", db_index=True)
    user = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="texts")
    lead_id = models.CharField(max_length=80, blank=True, db_index=True)
    lead_name = models.CharField(max_length=200, blank=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    read = models.BooleanField(default=True)
    error = models.TextField(blank=True)
    batch = models.CharField(max_length=40, blank=True, help_text="Bulk send id")

    class Meta:
        ordering = ["-at"]
        verbose_name = "text message"

    def __str__(self):
        return (self.body or "")[:60]


class SmsTemplate(models.Model):
    """A saved text message. Merge fields like {{contact.first_name}} are filled in when it's used."""
    name = models.CharField(max_length=150)
    body = models.TextField()
    shared = models.BooleanField(default=True)
    owner = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    close_id = models.CharField(max_length=80, blank=True, db_index=True, help_text="Close template it was imported from")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "text template"

    def __str__(self):
        return self.name
