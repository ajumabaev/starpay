# Promo codes — Stars reward-balance grants.

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0099_user_profile_photo"),
    ]

    operations = [
        migrations.CreateModel(
            name="PromoCode",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("code", models.CharField(db_index=True, max_length=16, unique=True)),
                (
                    "kind",
                    models.CharField(
                        choices=[("stars", "Stars")], default="stars", max_length=16
                    ),
                ),
                (
                    "stars_amount",
                    models.PositiveIntegerField(
                        help_text="Stars credited to reward balance when redeemed."
                    ),
                ),
                (
                    "max_redemptions",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Empty = unlimited global activations.",
                        null=True,
                    ),
                ),
                ("redemption_count", models.PositiveIntegerField(default=0)),
                (
                    "expires_at",
                    models.DateTimeField(
                        blank=True, help_text="Empty = no expiry.", null=True
                    ),
                ),
                (
                    "ended_at",
                    models.DateTimeField(
                        blank=True,
                        help_text="Set when an admin ends the code early.",
                        null=True,
                    ),
                ),
                ("internal_note", models.CharField(blank=True, default="", max_length=255)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "ended_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="promo_codes_ended",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Promo code",
                "verbose_name_plural": "Promo codes",
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="PromoCodeRedemption",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("stars_amount", models.PositiveIntegerField()),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "promo_code",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="redemptions",
                        to="core.promocode",
                    ),
                ),
                (
                    "reward_ledger_entry",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="promo_redemptions",
                        to="core.rewardledgerentry",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="promo_code_redemptions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Promo code redemption",
                "verbose_name_plural": "Promo code redemptions",
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="promocoderedemption",
            index=models.Index(fields=["user", "created_at"], name="promo_red_user_created_idx"),
        ),
        migrations.AddConstraint(
            model_name="promocoderedemption",
            constraint=models.UniqueConstraint(
                fields=("promo_code", "user"), name="promo_redemption_code_user_uniq"
            ),
        ),
    ]