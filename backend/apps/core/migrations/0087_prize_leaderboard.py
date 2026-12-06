# Generated manually for prize leaderboard (Asia/Tashkent weekly contest).

import django.db.models.deletion
import uuid
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0086_risk_event_history"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="prize_leaderboard_enabled",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "When True, Mini App /rating shows the weekly prize contest "
                    "(Asia/Tashkent week) instead of day/week/month tabs."
                ),
            ),
        ),
        migrations.CreateModel(
            name="PrizeSlotConfig",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "place",
                    models.PositiveSmallIntegerField(
                        choices=[(1, "1st place"), (2, "2nd place"), (3, "3rd place"), (0, "Others (4+)")],
                        db_index=True,
                        unique=True,
                    ),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("stars", "Stars (reward balance)"),
                            ("gift", "Telegram gift (inventory)"),
                            ("nft", "NFT (inventory)"),
                        ],
                        default="stars",
                        max_length=16,
                    ),
                ),
                (
                    "stars_amount",
                    models.PositiveIntegerField(
                        default=0,
                        help_text="Stars credited to reward balance when kind=stars.",
                    ),
                ),
                (
                    "label_override",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Optional prize chip label (e.g. +500). Empty → auto from kind.",
                        max_length=32,
                    ),
                ),
                ("is_active", models.BooleanField(default=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "telegram_gift",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="prize_slots",
                        to="core.telegramgift",
                    ),
                ),
                (
                    "nft_asset",
                    models.ForeignKey(
                        blank=True,
                        help_text="Optional NFT template/asset for kind=nft (assigned on payout if available).",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="prize_slots",
                        to="core.nftasset",
                    ),
                ),
            ],
            options={
                "verbose_name": "Prize leaderboard slot",
                "verbose_name_plural": "Prize leaderboard slots",
                "ordering": ["place"],
            },
        ),
        migrations.CreateModel(
            name="PrizeContestWeek",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("week_key", models.CharField(db_index=True, max_length=16, unique=True)),
                ("starts_at", models.DateTimeField(db_index=True)),
                ("ends_at", models.DateTimeField(db_index=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("open", "Open"),
                            ("closed", "Closed"),
                            ("paid_out", "Paid out"),
                        ],
                        db_index=True,
                        default="open",
                        max_length=16,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Prize contest week",
                "verbose_name_plural": "Prize contest weeks",
                "ordering": ["-starts_at"],
            },
        ),
        migrations.CreateModel(
            name="UserGift",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "source",
                    models.CharField(
                        choices=[("prize", "Prize leaderboard"), ("admin", "Admin")],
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
                            ("withdrawing", "Withdrawing"),
                            ("withdrawn", "Withdrawn"),
                        ],
                        db_index=True,
                        default="in_inventory",
                        max_length=24,
                    ),
                ),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "telegram_gift",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="user_gifts",
                        to="core.telegramgift",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="owned_gifts",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "User gift",
                "verbose_name_plural": "User gifts",
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="PrizeAward",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("place", models.PositiveIntegerField(db_index=True)),
                ("total_spent", models.DecimalField(decimal_places=2, default=Decimal("0"), max_digits=18)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("stars", "Stars (reward balance)"),
                            ("gift", "Telegram gift (inventory)"),
                            ("nft", "NFT (inventory)"),
                        ],
                        max_length=16,
                    ),
                ),
                ("stars_amount", models.PositiveIntegerField(default=0)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("credited", "Stars credited"),
                            ("inventory", "In inventory"),
                            ("failed", "Failed"),
                            ("skipped", "Skipped"),
                        ],
                        db_index=True,
                        default="pending",
                        max_length=16,
                    ),
                ),
                ("idempotency_key", models.CharField(max_length=128, unique=True)),
                ("failure_code", models.CharField(blank=True, default="", max_length=64)),
                ("failure_reason", models.CharField(blank=True, default="", max_length=255)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "contest_week",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="awards",
                        to="core.prizecontestweek",
                    ),
                ),
                (
                    "nft_asset",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="prize_awards",
                        to="core.nftasset",
                    ),
                ),
                (
                    "reward_ledger_entry",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="prize_awards",
                        to="core.rewardledgerentry",
                    ),
                ),
                (
                    "telegram_gift",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="prize_awards",
                        to="core.telegramgift",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="prize_awards",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "user_gift",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="prize_awards",
                        to="core.usergift",
                    ),
                ),
                (
                    "user_nft",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="prize_awards",
                        to="core.usernft",
                    ),
                ),
            ],
            options={
                "verbose_name": "Prize award",
                "verbose_name_plural": "Prize awards",
                "ordering": ["contest_week", "place"],
            },
        ),
        migrations.AddIndex(
            model_name="usergift",
            index=models.Index(fields=["user", "status"], name="core_usergift_user_status_idx"),
        ),
        migrations.AddIndex(
            model_name="usergift",
            index=models.Index(fields=["source", "status"], name="core_usergift_source_status_idx"),
        ),
        migrations.AddIndex(
            model_name="prizeaward",
            index=models.Index(fields=["status", "created_at"], name="core_prizeaward_status_created_idx"),
        ),
        migrations.AddIndex(
            model_name="prizeaward",
            index=models.Index(fields=["contest_week", "status"], name="core_prizeaward_week_status_idx"),
        ),
        migrations.AddConstraint(
            model_name="prizeaward",
            constraint=models.UniqueConstraint(
                fields=("contest_week", "user", "place"),
                name="prize_award_week_user_place_uniq",
            ),
        ),
    ]
