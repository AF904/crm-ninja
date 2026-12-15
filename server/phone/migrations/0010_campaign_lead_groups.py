from django.db import migrations, models


def seed_groups(apps, schema_editor):
    """Campaigns that already had a Lead Group keep it in the new list."""
    C = apps.get_model("phone", "DialerCampaign")
    for c in C.objects.exclude(lead_group_name=""):
        c.lead_groups = [{"id": c.lead_group or "all", "name": c.lead_group_name, "added": 0, "at": c.updated_at.isoformat() if c.updated_at else ""}]
        c.save(update_fields=["lead_groups"])


class Migration(migrations.Migration):

    dependencies = [
        ('phone', '0009_quick_lists'),
    ]

    operations = [
        migrations.AddField(
            model_name='dialercampaign',
            name='lead_groups',
            field=models.JSONField(blank=True, default=list, help_text='Lead Groups loaded into the queue: [{id, name, added, at}] in the order they were added.'),
        ),
        migrations.AddField(
            model_name='dialerlead',
            name='source_group',
            field=models.CharField(blank=True, help_text='The Lead Group this lead was loaded from.', max_length=80),
        ),
        migrations.RunPython(seed_groups, migrations.RunPython.noop),
    ]
