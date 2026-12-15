"""AI calling: the API keys for the AI services that power AI phone calls, the default
voice and the AI disclosure line. Campaign AI agent settings live on phone.DialerCampaign.

Keys are encrypted at rest and the API never sends them back, only a masked hint like ••••abcd."""
from django.conf import settings
from django.db import models

from mail.crypto import decrypt, encrypt

PROVIDERS = [("mistral", "Mistral"), ("elevenlabs", "ElevenLabs"), ("anthropic", "Anthropic")]
# Who does the talking and listening on AI calls (speech-to-text and text-to-speech). Claude writes the words either way.
SPEECH_PROVIDERS = [("mistral", "Mistral"), ("elevenlabs", "ElevenLabs")]
DEFAULT_DISCLOSURE = "Hi, this is an AI assistant calling on behalf of {{company}}."


def mask(key):
    """••••abcd for long keys; just •••• for short ones, so we never show most of a key."""
    if not key:
        return ""
    return "••••" + (key[-4:] if len(key) >= 12 else "")


class AISettings(models.Model):
    key = models.CharField(max_length=10, unique=True, default="main")
    mistral_api_key_enc = models.TextField(blank=True, help_text="Mistral API key, encrypted.")
    mistral_last_check = models.DateTimeField(null=True, blank=True)
    mistral_last_error = models.TextField(blank=True)
    elevenlabs_api_key_enc = models.TextField(blank=True, help_text="ElevenLabs API key, encrypted.")
    elevenlabs_last_check = models.DateTimeField(null=True, blank=True)
    elevenlabs_last_error = models.TextField(blank=True)
    speech_provider = models.CharField(max_length=12, default="mistral", choices=SPEECH_PROVIDERS,
                                       help_text="Voice service for AI calls: speech-to-text and the AI's voice.")
    anthropic_api_key_enc = models.TextField(blank=True, help_text="Anthropic API key, encrypted.")
    anthropic_last_check = models.DateTimeField(null=True, blank=True)
    anthropic_last_error = models.TextField(blank=True)
    default_voice_id = models.CharField(max_length=120, blank=True, help_text="Mistral voice used when a campaign doesn't pick one.")
    default_voice_name = models.CharField(max_length=120, blank=True)
    elevenlabs_voice_id = models.CharField(max_length=120, blank=True, help_text="ElevenLabs voice used when a campaign doesn't pick one.")
    elevenlabs_voice_name = models.CharField(max_length=120, blank=True)
    disclosure_on = models.BooleanField(default=True, help_text="Suggested: the AI says it's an AI in its first line.")
    disclosure_text = models.CharField(max_length=300, blank=True, default=DEFAULT_DISCLOSURE)
    # Agent training: applies to every AI call. Campaign instructions add to it.
    instructions = models.TextField(blank=True, help_text="How every AI agent should behave, on top of each campaign's instructions.")
    knowledge = models.JSONField(default=list, blank=True, help_text='Knowledge base: [{"title": ..., "text": ...}]')
    response_speed = models.CharField(max_length=10, default="normal", choices=[("fast", "Fast"), ("normal", "Normal"), ("patient", "Patient")])
    interruptions = models.CharField(max_length=10, default="normal", choices=[("easy", "Easy"), ("normal", "Normal"), ("hard", "Hard")])
    reply_length = models.CharField(max_length=10, default="short", choices=[("short", "Short"), ("normal", "Normal"), ("detailed", "Detailed")])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "AI calling settings"
        verbose_name_plural = "AI calling settings"

    @classmethod
    def load(cls):
        return cls.objects.get_or_create(key="main")[0]

    def __str__(self):
        return "AI calling settings"

    @property
    def mistral_api_key(self):
        return decrypt(self.mistral_api_key_enc)

    @mistral_api_key.setter
    def mistral_api_key(self, v):
        self.mistral_api_key_enc = encrypt(v) if v else ""

    @property
    def anthropic_api_key(self):
        return decrypt(self.anthropic_api_key_enc)

    @anthropic_api_key.setter
    def anthropic_api_key(self, v):
        self.anthropic_api_key_enc = encrypt(v) if v else ""

    @property
    def elevenlabs_api_key(self):
        return decrypt(self.elevenlabs_api_key_enc)

    @elevenlabs_api_key.setter
    def elevenlabs_api_key(self, v):
        self.elevenlabs_api_key_enc = encrypt(v) if v else ""

    @property
    def speech_key(self):
        """The API key of the voice service in use."""
        return self.get_key(self.speech_provider or "mistral")

    @property
    def speech_name(self):
        return dict(SPEECH_PROVIDERS).get(self.speech_provider, "Mistral")

    def voice_fields(self, provider=None):
        """The (id, name) field names of the default voice for a voice service: each service keeps its own."""
        return ("elevenlabs_voice_id", "elevenlabs_voice_name") if (provider or self.speech_provider) == "elevenlabs" \
            else ("default_voice_id", "default_voice_name")

    @property
    def default_voice(self):
        f_id, f_name = self.voice_fields()
        return {"id": getattr(self, f_id), "name": getattr(self, f_name)}

    def get_key(self, provider):
        return getattr(self, f"{provider}_api_key")

    def set_key(self, provider, value):
        """Save a new key (or clear it with "") and forget the old test result."""
        setattr(self, f"{provider}_api_key", value)
        setattr(self, f"{provider}_last_check", None)
        setattr(self, f"{provider}_last_error", "")


class AICall(models.Model):
    """One conversation with the AI agent: a test call, a dialer call, or a practice session in the
    browser. The voiceai service writes the transcript here as the call goes, so the CRM screens can
    show it live by polling."""
    KINDS = [("test", "Test call"), ("dialer", "Dialer call"), ("practice", "Practice in the browser"),
             ("setup", "Set-up call (the AI interviews you to fill in a campaign)")]
    STATUSES = [("starting", "Starting"), ("live", "Talking"), ("transferring", "Transferring"), ("ended", "Ended"), ("failed", "Failed")]
    kind = models.CharField(max_length=10, choices=KINDS)
    status = models.CharField(max_length=12, choices=STATUSES, default="starting", db_index=True)
    call = models.ForeignKey("phone.Call", null=True, blank=True, on_delete=models.SET_NULL, related_name="ai_calls")
    campaign = models.ForeignKey("phone.DialerCampaign", null=True, blank=True, on_delete=models.SET_NULL, related_name="ai_calls")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                             help_text="Who started it (test and practice calls).")
    proposed = models.JSONField(default=dict, blank=True, help_text="Set-up calls: campaign settings agreed so far, applied with Apply.")
    lead_id = models.CharField(max_length=80, blank=True, db_index=True)
    lead_name = models.CharField(max_length=200, blank=True)
    contact_name = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=24, blank=True)
    voice_id = models.CharField(max_length=120, blank=True)
    voice_name = models.CharField(max_length=120, blank=True)
    # [{"who": "ai"|"caller"|"note", "text": str, "t": seconds since start, "cut": bool}]
    transcript = models.JSONField(default=list, blank=True)
    summary = models.TextField(blank=True)
    outcome = models.CharField(max_length=60, blank=True, help_text="Disposition key the AI picked.")
    outcome_name = models.CharField(max_length=120, blank=True)
    callback_at = models.DateTimeField(null=True, blank=True)
    transferred = models.BooleanField(default=False)
    transfer_to = models.CharField(max_length=40, blank=True, help_text="agents, number, or client:<user id> for a take-over.")
    # {"stt_secs", "tts_chars", "in_tokens", "out_tokens", "cache_read_tokens"} and the dollar estimate
    usage = models.JSONField(default=dict, blank=True)
    cost = models.JSONField(default=dict, blank=True)
    # per reply: {"heard_ms", "llm_ms", "tts_ms", "total_ms"} (ms from the caller finishing to each step)
    timings = models.JSONField(default=list, blank=True)
    error = models.TextField(blank=True)
    collected = models.JSONField(default=dict, blank=True, help_text='What the AI found out: {"email_address": {"n": "Email address", "v": "jo@x.com"}}.')
    collect_state = models.CharField(max_length=8, blank=True, default="", help_text="pending, busy, done or error: pulling the collected data out of the transcript.")
    started_at = models.DateTimeField(auto_now_add=True, db_index=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]
        verbose_name = "AI call"

    def __str__(self):
        return f"{self.get_kind_display()} {self.phone or self.lead_name}".strip()
