from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0013_remove_payment_payment_unique_pending_amount_uzs_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="ops_alert_resolved_for",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="ops_alert_telegram_id",
            field=models.BigIntegerField(blank=True, default=None, null=True),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="ops_alert_telegram_username",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
    ]
