from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0014_appconfig_ops_alert_telegram"),
    ]

    operations = [
        migrations.AddField(
            model_name="wallet",
            name="swap_execution_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="wallet",
            name="wallet_version",
            field=models.CharField(blank=True, default="", max_length=16),
        ),
    ]
