# Generated manually: BroadcastMessageButton for configurable inline buttons.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0069_broadcast_campaigns"),
    ]

    operations = [
        migrations.CreateModel(
            name="BroadcastMessageButton",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "text",
                    models.CharField(
                        help_text='Button label, e.g. "Открыть StarPay".',
                        max_length=64,
                    ),
                ),
                (
                    "url",
                    models.URLField(
                        help_text="HTTPS URL (Mini App entry or any link).",
                        max_length=512,
                    ),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("web_app", "Mini App (web_app) — same as bot Open StarPay"),
                            ("url", "URL — opens in browser"),
                        ],
                        default="web_app",
                        help_text="web_app opens inside Telegram like /start; url opens externally.",
                        max_length=16,
                    ),
                ),
                ("position", models.PositiveIntegerField(default=0)),
                ("is_active", models.BooleanField(default=True)),
                (
                    "message",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="buttons",
                        to="core.broadcastmessage",
                    ),
                ),
            ],
            options={
                "ordering": ["position", "id"],
            },
        ),
        migrations.AddIndex(
            model_name="broadcastmessagebutton",
            index=models.Index(fields=["message", "position"], name="bcast_msg_btn_pos_idx"),
        ),
    ]
