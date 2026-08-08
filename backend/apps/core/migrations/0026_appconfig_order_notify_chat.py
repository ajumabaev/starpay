# Generated manually for order completion Telegram chat notifications.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0025_alter_appconfigsingleton_usd_rub_rate_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="order_notify_chat",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Telegram group/channel: @username, -100… id, or t.me link.",
                max_length=128,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="order_notify_chat_id",
            field=models.BigIntegerField(blank=True, default=None, null=True),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="order_notify_resolved_for",
            field=models.CharField(blank=True, default="", max_length=128),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="order_notify_status",
            field=models.CharField(blank=True, default="", max_length=200),
        ),
    ]
