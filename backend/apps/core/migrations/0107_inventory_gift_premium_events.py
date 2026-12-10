import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0106_prize_award_miniapp_win_toast_ack"),
    ]

    operations = [
        migrations.CreateModel(
            name="UserPremiumGrant",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                (
                    "premium_months",
                    models.PositiveSmallIntegerField(
                        choices=[(3, "3 months"), (6, "6 months"), (12, "12 months")]
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("prize", "Prize leaderboard"),
                            ("admin", "Admin"),
                        ],
                        db_index=True,
                        default="prize",
                        max_length=16,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("in_inventory", "In inventory"),
                            ("redeeming", "Redeeming"),
                            ("redeemed", "Redeemed"),
                            ("failed", "Failed"),
                        ],
                        db_index=True,
                        default="in_inventory",
                        max_length=16,
                    ),
                ),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "prize_award",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="premium_grant",
                        to="core.prizeaward",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="premium_grants",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "User premium grant",
                "verbose_name_plural": "User premium grants",
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="UserGiftEvent",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("gift_row_id", models.UUIDField(db_index=True)),
                (
                    "catalog_gift_id",
                    models.CharField(blank=True, db_index=True, default="", max_length=64),
                ),
                (
                    "title_snapshot",
                    models.CharField(blank=True, default="", max_length=128),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("credited", "Credited"),
                            ("withdraw_started", "Withdraw started"),
                            ("withdrawn", "Withdrawn"),
                            ("withdraw_failed", "Withdraw failed"),
                        ],
                        db_index=True,
                        max_length=24,
                    ),
                ),
                ("payload", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="gift_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "user_gift",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="events",
                        to="core.usergift",
                    ),
                ),
            ],
            options={
                "verbose_name": "User gift event",
                "verbose_name_plural": "User gift events",
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="UserPremiumEvent",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("grant_row_id", models.UUIDField(db_index=True)),
                ("premium_months", models.PositiveSmallIntegerField(default=0)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("credited", "Credited"),
                            ("redeem_started", "Redeem started"),
                            ("redeemed", "Redeemed"),
                            ("redeem_failed", "Redeem failed"),
                        ],
                        db_index=True,
                        max_length=24,
                    ),
                ),
                ("payload", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "grant",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="events",
                        to="core.userpremiumgrant",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="premium_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "User premium event",
                "verbose_name_plural": "User premium events",
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="usergiftevent",
            index=models.Index(fields=["user", "-created_at"], name="core_usergi_user_id_b8a0b8_idx"),
        ),
        migrations.AddIndex(
            model_name="userpremiumgrant",
            index=models.Index(fields=["user", "status"], name="core_userpr_user_id_5c0de2_idx"),
        ),
        migrations.AddIndex(
            model_name="userpremiumevent",
            index=models.Index(fields=["user", "-created_at"], name="core_userpr_user_id_f4d8ac_idx"),
        ),
    ]