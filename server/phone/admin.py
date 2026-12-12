from django.contrib import admin

from .models import AgentSession, Call, DialerCampaign, DialerLead, DncEntry, PhoneNumber, PhoneProvider, PhoneSettings, Sms


@admin.register(PhoneProvider)
class ProviderAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "enabled", "is_default", "account", "last_error")
    exclude = ("secret_enc", "api_secret_enc")


@admin.register(Call)
class CallAdmin(admin.ModelAdmin):
    list_display = ("started_at", "direction", "kind", "from_number", "to_number", "user", "status", "duration", "disposition")
    list_filter = ("kind", "status", "direction")
    search_fields = ("from_number", "to_number", "lead_name", "notes")


@admin.register(Sms)
class SmsAdmin(admin.ModelAdmin):
    list_display = ("at", "direction", "from_number", "to_number", "status", "body")
    search_fields = ("from_number", "to_number", "body")


admin.site.register([PhoneNumber, PhoneSettings, DncEntry, DialerCampaign, DialerLead, AgentSession])
