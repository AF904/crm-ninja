from django.contrib import admin

from .models import AISettings


@admin.register(AISettings)
class AISettingsAdmin(admin.ModelAdmin):
    list_display = ("key", "speech_provider", "mistral_last_check", "elevenlabs_last_check", "anthropic_last_check", "updated_at")
    exclude = ("mistral_api_key_enc", "elevenlabs_api_key_enc", "anthropic_api_key_enc")
