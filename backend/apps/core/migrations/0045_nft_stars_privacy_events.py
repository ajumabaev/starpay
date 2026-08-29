# NFT Stars pricing + history events + privacy flags

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0044_nft_inventory_custody"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="privacy_show_leaderboard",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="user",
            name="privacy_show_purchases_stars",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="user",
            name="privacy_show_purchases_premium",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="user",
            name="privacy_show_purchases_gifts",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="user",
            name="privacy_show_purchases_nft",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="usernft",
            name="list_price_stars",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.RemoveIndex(
            model_name="usernft",
            name="core_usernf_status_0c1a2b_idx",
        ),
        migrations.RemoveField(
            model_name="usernft",
            name="list_price_uzs",
        ),
        migrations.AddIndex(
            model_name="usernft",
            index=models.Index(
                fields=["status", "list_price_stars"],
                name="core_usernf_status_stars_idx",
            ),
        ),
        migrations.CreateModel(
            name="UserNftEvent",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("slug", models.CharField(db_index=True, max_length=128)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("deposited", "Deposited"),
                            ("claimed", "Claimed"),
                            ("listed", "Listed"),
                            ("unlisted", "Unlisted"),
                            ("price_changed", "Price changed"),
                            ("sold", "Sold"),
                            ("bought", "Bought"),
                            ("withdrawn", "Withdrawn"),
                            ("missing", "Missing"),
                        ],
                        db_index=True,
                        max_length=24,
                    ),
                ),
                ("payload", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "asset",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="events",
                        to="core.nftasset",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="nft_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "User NFT event",
                "verbose_name_plural": "User NFT events",
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="usernftevent",
            index=models.Index(fields=["user", "-created_at"], name="core_usernf_user_id_evt_idx"),
        ),
    ]
