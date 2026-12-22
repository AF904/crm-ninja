from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0006_record_meta")]

    operations = [
        migrations.CreateModel(
            name="Gone",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("collection", models.CharField(max_length=20)),
                ("rid", models.CharField(max_length=80)),
                ("at", models.DateTimeField(auto_now_add=True, db_index=True)),
            ],
            options={"indexes": [models.Index(fields=["collection", "at"], name="core_gone_collect_745464_idx")]},
        ),
    ]
