# Fingerprint ActionSnapshot + account risk_hold fields

import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0060_antifraud_risk_engine"),
    ]

    operations = [
        migrations.AddField(
            model_name="userriskprofile",
            name="risk_hold_active",
            field=models.BooleanField(
                db_index=True,
                default=False,
                help_text="When True, subsequent money ops are force-held (user can still browse).",
            ),
        ),
        migrations.AddField(
            model_name="userriskprofile",
            name="risk_hold_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="userriskprofile",
            name="risk_hold_code",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="userriskprofile",
            name="risk_hold_reason",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="userriskprofile",
            name="risk_hold_trigger_order",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="core.buyorder",
            ),
        ),
        migrations.AddField(
            model_name="userriskprofile",
            name="risk_hold_trigger_op",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="core.cryptooperation",
            ),
        ),
        migrations.CreateModel(
            name="ActionSnapshot",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("login", "Login"),
                            ("create_order", "Create order"),
                            ("checkout", "Checkout"),
                            ("create_topup", "Create top-up"),
                            ("create_withdraw", "Create withdraw"),
                            ("create_subscription", "Create subscription"),
                            ("nft_withdraw", "NFT withdraw"),
                            ("settle_payment", "Settle payment"),
                            ("fulfill_start", "Fulfill start"),
                            ("withdraw_execute", "Withdraw execute"),
                        ],
                        db_index=True,
                        max_length=32,
                    ),
                ),
                ("subject_type", models.CharField(blank=True, db_index=True, default="", max_length=32)),
                ("subject_id", models.CharField(blank=True, db_index=True, default="", max_length=64)),
                ("client_ip", models.CharField(blank=True, default="", max_length=64)),
                ("user_agent", models.CharField(blank=True, default="", max_length=512)),
                ("accept_language", models.CharField(blank=True, default="", max_length=128)),
                ("device_id", models.CharField(blank=True, db_index=True, default="", max_length=64)),
                ("tg_platform", models.CharField(blank=True, default="", max_length=32)),
                ("tg_version", models.CharField(blank=True, default="", max_length=32)),
                ("telegram_id", models.BigIntegerField(blank=True, null=True)),
                ("auth_date", models.CharField(blank=True, default="", max_length=32)),
                ("payment_provider", models.CharField(blank=True, default="", max_length=32)),
                ("provider_ref", models.CharField(blank=True, default="", max_length=128)),
                ("card_id", models.CharField(blank=True, default="", max_length=64)),
                ("raw", models.JSONField(blank=True, default=dict)),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("api", "API"),
                            ("webhook", "Webhook"),
                            ("worker", "Worker"),
                            ("humo", "HUMO"),
                        ],
                        db_index=True,
                        default="api",
                        max_length=16,
                    ),
                ),
                ("captured_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="action_snapshots",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Action snapshot",
                "verbose_name_plural": "Action snapshots",
                "ordering": ["-captured_at"],
            },
        ),
        migrations.AddIndex(
            model_name="actionsnapshot",
            index=models.Index(fields=["user", "captured_at"], name="action_snap_user_captured_idx"),
        ),
        migrations.AddIndex(
            model_name="actionsnapshot",
            index=models.Index(fields=["kind", "captured_at"], name="action_snap_kind_captured_idx"),
        ),
        migrations.AddIndex(
            model_name="actionsnapshot",
            index=models.Index(fields=["subject_type", "subject_id"], name="action_snap_subject_idx"),
        ),
    ]
