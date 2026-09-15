# Generated manually for antifraud / AML risk engine

from decimal import Decimal

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0059_alter_wallet_binance_usdt_topup_amount"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="risk_engine_enabled",
            field=models.BooleanField(
                default=True,
                help_text="When True, post-payment fulfillment goes through the risk engine.",
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="risk_hold_amount_uzs",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("500000"),
                help_text="Amounts at/above this UZS may be held for new/low-history accounts.",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="risk_new_account_hours",
            field=models.PositiveIntegerField(
                default=24,
                help_text="Account younger than this many hours counts as new for risk scoring.",
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="risk_limits",
            field=models.JSONField(
                blank=True,
                default=dict,
                help_text=(
                    "Optional per-level overrides: "
                    '{ "LOW": { "max_order_uzs": "...", "max_withdraw_stars": "...", '
                    '"max_topup_uzs": "...", "daily_volume_uzs": "...", "auto_fulfill": true }, ... }'
                ),
            ),
        ),
        migrations.AlterField(
            model_name="user",
            name="is_blocked",
            field=models.BooleanField(
                default=False,
                help_text="Mini App ban: blocks API mutations and money settlement/fulfillment.",
            ),
        ),
        migrations.AlterField(
            model_name="user",
            name="reward_balance_frozen",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "When True, Stars debits (buy, withdraw, NFT fees) and balance top-ups "
                    "are blocked; pending top-up credits are held."
                ),
            ),
        ),
        migrations.AddField(
            model_name="buyorder",
            name="frozen_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="buyorder",
            name="freeze_code",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="buyorder",
            name="freeze_reason",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="buyorder",
            name="freeze_source",
            field=models.CharField(
                blank=True,
                default="",
                help_text="risk_engine | system | admin",
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="buyorder",
            name="status",
            field=models.CharField(
                choices=[
                    ("quote", "Quote"),
                    ("pending_payment", "Pending payment"),
                    ("paid", "Paid"),
                    ("fulfilling", "Fulfilling"),
                    ("swapping", "Swapping"),
                    ("sending", "Sending"),
                    ("completed", "Completed"),
                    ("failed", "Failed"),
                    ("frozen", "Frozen"),
                    ("cancelled", "Cancelled"),
                    ("expired", "Expired"),
                ],
                db_index=True,
                default="pending_payment",
                max_length=24,
            ),
        ),
        migrations.AddField(
            model_name="cryptooperation",
            name="frozen_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="cryptooperation",
            name="freeze_code",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="cryptooperation",
            name="freeze_reason",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="cryptooperation",
            name="freeze_source",
            field=models.CharField(
                blank=True,
                default="",
                help_text="risk_engine | system | admin",
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="cryptooperation",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pending"),
                    ("submitting", "Submitting"),
                    ("completed", "Completed"),
                    ("failed", "Failed"),
                    ("frozen", "Frozen"),
                    ("cancelled", "Cancelled"),
                ],
                db_index=True,
                default="pending",
                max_length=24,
            ),
        ),
        migrations.CreateModel(
            name="UserRiskProfile",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("risk_score", models.PositiveSmallIntegerField(default=0)),
                (
                    "risk_level",
                    models.CharField(
                        choices=[
                            ("LOW", "Low"),
                            ("MEDIUM", "Medium"),
                            ("HIGH", "High"),
                            ("BLOCKED", "Blocked"),
                        ],
                        db_index=True,
                        default="LOW",
                        max_length=16,
                    ),
                ),
                ("velocity_score", models.PositiveSmallIntegerField(default=0)),
                ("payment_score", models.PositiveSmallIntegerField(default=0)),
                ("account_score", models.PositiveSmallIntegerField(default=0)),
                ("device_score", models.PositiveSmallIntegerField(default=0)),
                ("behavior_score", models.PositiveSmallIntegerField(default=0)),
                ("amount_score", models.PositiveSmallIntegerField(default=0)),
                (
                    "manual_override_level",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("LOW", "Low"),
                            ("MEDIUM", "Medium"),
                            ("HIGH", "High"),
                            ("BLOCKED", "Blocked"),
                        ],
                        default="",
                        help_text="When set, overrides computed risk_level.",
                        max_length=16,
                    ),
                ),
                ("override_reason", models.CharField(blank=True, default="", max_length=255)),
                ("first_seen_at", models.DateTimeField(blank=True, null=True)),
                ("last_payment_at", models.DateTimeField(blank=True, null=True)),
                ("last_review_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="risk_profile",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "User risk profile",
                "verbose_name_plural": "User risk profiles",
                "ordering": ["-updated_at"],
            },
        ),
        migrations.CreateModel(
            name="RiskAssessment",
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
                            ("order", "Order"),
                            ("topup", "Top-up"),
                            ("withdraw", "Withdraw"),
                            ("subscription", "Subscription"),
                        ],
                        db_index=True,
                        max_length=32,
                    ),
                ),
                (
                    "decision",
                    models.CharField(
                        choices=[
                            ("allow", "Allow"),
                            ("delay", "Delay"),
                            ("hold", "Hold"),
                            ("reject", "Reject"),
                        ],
                        db_index=True,
                        max_length=16,
                    ),
                ),
                ("risk_score", models.PositiveSmallIntegerField(default=0)),
                ("risk_level", models.CharField(blank=True, default="", max_length=16)),
                ("user_risk_score", models.PositiveSmallIntegerField(default=0)),
                ("user_risk_level", models.CharField(blank=True, default="", max_length=16)),
                ("factors", models.JSONField(blank=True, default=list)),
                (
                    "fingerprint",
                    models.JSONField(
                        blank=True,
                        default=dict,
                        help_text="Safe payment fingerprint (provider ref, IP, card_id) — never PAN/CVV.",
                    ),
                ),
                (
                    "amount_uzs",
                    models.DecimalField(blank=True, decimal_places=2, max_digits=18, null=True),
                ),
                (
                    "amount_stars",
                    models.DecimalField(blank=True, decimal_places=18, max_digits=28, null=True),
                ),
                ("reason", models.CharField(blank=True, default="", max_length=255)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "crypto_operation",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="risk_assessments",
                        to="core.cryptooperation",
                    ),
                ),
                (
                    "order",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="risk_assessments",
                        to="core.buyorder",
                    ),
                ),
                (
                    "payment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="risk_assessments",
                        to="core.payment",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="risk_assessments",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="riskassessment",
            index=models.Index(fields=["user", "created_at"], name="risk_assess_user_created_idx"),
        ),
        migrations.AddIndex(
            model_name="riskassessment",
            index=models.Index(fields=["decision", "created_at"], name="risk_assess_decision_idx"),
        ),
    ]
