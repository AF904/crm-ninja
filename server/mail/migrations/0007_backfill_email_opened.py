"""Copy the open time of emails already opened onto their timeline entries (Email Opened column)."""
from django.db import migrations


def forwards(apps, schema_editor):
    Message = apps.get_model("mail", "Message")
    Record = apps.get_model("core", "Record")
    for mid, first in Message.objects.filter(opens__gt=0, first_open_at__isnull=False).values_list("id", "first_open_at").iterator():
        rec = Record.objects.filter(collection="activities", rid=f"em{mid}").first()
        if not rec or (rec.data or {}).get("openedAt"):
            continue
        at = int(first.timestamp() * 1000)
        rec.data = {**(rec.data or {}), "openedAt": at, "firstOpenedAt": at}
        rec.save(update_fields=["data", "updated_at"])


class Migration(migrations.Migration):
    dependencies = [
        ("mail", "0006_mailaccount_share_teams_mailaccount_share_users_and_more"),
        ("core", "0005_record_updated_index"),
    ]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
