"""Lead Status: move the Close status from the custom field close_status to
lead.status, and keep the list of statuses in the CRM settings (statuses)."""
from django.db import migrations


def forwards(apps, schema_editor):
    Record = apps.get_model("core", "Record")
    Config = apps.get_model("core", "Config")
    for cfg in Config.objects.all():
        data = dict(cfg.data or {})
        if not data.get("statuses"):
            f = next((f for f in data.get("fields") or [] if f.get("k") == "close_status"), None)
            if f and f.get("options"):
                data["statuses"] = list(f["options"])
                cfg.data = data
                cfg.save(update_fields=["data"])
    for r in Record.objects.filter(collection="leads").iterator():
        d = dict(r.data or {})
        custom = dict(d.get("custom") or {})
        if "close_status" in custom:
            if not d.get("status"):
                d["status"] = custom["close_status"]
            del custom["close_status"]
            d["custom"] = custom
            r.data = d
            r.save(update_fields=["data"])


class Migration(migrations.Migration):
    dependencies = [("core", "0003_user_perms")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
