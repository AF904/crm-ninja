from django.contrib import admin

from .models import Campaign, Enrollment, MailAccount, MailSettings, Message, Suppression, Template


@admin.register(MailAccount)
class MailAccountAdmin(admin.ModelAdmin):
    list_display = ("email", "user", "provider", "shared", "last_sync", "last_error")
    exclude = ("secret_enc", "sync_state")


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("subject", "account", "direction", "folder", "date", "lead_id", "opens", "clicks")
    list_filter = ("folder", "direction")
    search_fields = ("subject", "from_addr", "lead_id")


@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "status", "owner", "start_at")


@admin.register(Enrollment)
class EnrollmentAdmin(admin.ModelAdmin):
    list_display = ("email", "campaign", "status", "step", "next_at")
    list_filter = ("status", "campaign")


admin.site.register(Template)
admin.site.register(Suppression)
admin.site.register(MailSettings)
