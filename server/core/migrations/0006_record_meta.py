from django.db import migrations, models


def fill(apps, schema_editor):
    from core import summary

    summary.rebuild_all(apps.get_model("core", "Record"))


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0005_record_updated_index"),
    ]

    operations = [
        migrations.AddField(
            model_name="record",
            name="meta",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
