"""AI calling: the API keys for the AI services that power AI phone calls, the default
voice and the AI disclosure line. Campaign AI agent settings live on phone.DialerCampaign.

Keys are encrypted at rest and the API never sends them back, only a masked hint like ••••abcd."""
from django.db import models

from mail.crypto import decrypt, encrypt

PROVIDERS = [("mistral", "Mistral"), ("anthropic", "Anthropic")]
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
    anthropic_api_key_enc = models.TextField(blank=True, help_text="Anthropic API key, encrypted.")
    anthropic_last_check = models.DateTimeField(null=True, blank=True)
    anthropic_last_error = models.TextField(blank=True)
    default_voice_id = models.CharField(max_length=120, blank=True, help_text="Mistral voice used when a campaign doesn't pick one.")
    default_voice_name = models.CharField(max_length=120, blank=True)
    disclosure_on = models.BooleanField(default=True, help_text="Suggested: the AI says it's an AI in its first line.")
    disclosure_text = models.CharField(max_length=300, blank=True, default=DEFAULT_DISCLOSURE)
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

    def get_key(self, provider):
        return getattr(self, f"{provider}_api_key")

    def set_key(self, provider, value):
        """Save a new key (or clear it with "") and forget the old test result."""
        setattr(self, f"{provider}_api_key", value)
        setattr(self, f"{provider}_last_check", None)
        setattr(self, f"{provider}_last_error", "")
