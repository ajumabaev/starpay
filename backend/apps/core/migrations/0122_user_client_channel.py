from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0121_user_pwa_install"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="last_browser_at",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
        migrations.AddField(
            model_name="user",
            name="last_client_channel",
            field=models.CharField(blank=True, db_index=True, default="", max_length=16),
        ),
        migrations.AddField(
            model_name="user",
            name="last_client_channel_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="user",
            name="last_pwa_at",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
    ]
