from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('aicalls', '0005_agent_training'),
    ]

    operations = [
        migrations.AddField(
            model_name='aisettings',
            name='elevenlabs_api_key_enc',
            field=models.TextField(blank=True, help_text='ElevenLabs API key, encrypted.'),
        ),
        migrations.AddField(
            model_name='aisettings',
            name='elevenlabs_last_check',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='aisettings',
            name='elevenlabs_last_error',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='aisettings',
            name='speech_provider',
            field=models.CharField(choices=[('mistral', 'Mistral'), ('elevenlabs', 'ElevenLabs')], default='mistral', help_text='Voice service for AI calls: speech-to-text and the AI\'s voice.', max_length=12),
        ),
        migrations.AddField(
            model_name='aisettings',
            name='elevenlabs_voice_id',
            field=models.CharField(blank=True, help_text="ElevenLabs voice used when a campaign doesn't pick one.", max_length=120),
        ),
        migrations.AddField(
            model_name='aisettings',
            name='elevenlabs_voice_name',
            field=models.CharField(blank=True, max_length=120),
        ),
    ]
