"""Ensure CollectibleGiftListing + CollectibleMediaRevision tables exist."""

import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0031_nft_catalog_config"),
    ]

    operations = [
        migrations.CreateModel(
            name="CollectibleGiftListing",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("slug", models.CharField(db_index=True, max_length=128, unique=True)),
                ("base_gift_id", models.BigIntegerField(db_index=True, default=0)),
                ("num", models.PositiveIntegerField(default=0)),
                ("title", models.CharField(blank=True, default="", max_length=256)),
                ("collection_name", models.CharField(blank=True, default="", max_length=256)),
                ("stars_price", models.PositiveIntegerField(default=0)),
                ("model", models.CharField(blank=True, default="", max_length=128)),
                ("backdrop", models.CharField(blank=True, default="", max_length=128)),
                ("symbol", models.CharField(blank=True, default="", max_length=128)),
                ("attributes_json", models.JSONField(blank=True, default=dict)),
                ("telegram_url", models.URLField(blank=True, default="")),
                ("is_listed", models.BooleanField(db_index=True, default=True)),
                ("synced_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Collectible gift listing",
                "verbose_name_plural": "Collectible gift listings",
                "ordering": ["stars_price", "slug"],
            },
        ),
        migrations.CreateModel(
            name="CollectibleMediaRevision",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "telegram_file_unique_id",
                    models.CharField(blank=True, db_index=True, default="", max_length=128),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "animated",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="core.mediaasset",
                    ),
                ),
                (
                    "listing",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="media_revisions",
                        to="core.collectiblegiftlisting",
                    ),
                ),
                (
                    "preview",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="core.mediaasset",
                    ),
                ),
                (
                    "thumb",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="core.mediaasset",
                    ),
                ),
            ],
            options={
                "verbose_name": "Collectible media revision",
                "verbose_name_plural": "Collectible media revisions",
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddField(
            model_name="collectiblegiftlisting",
            name="media_revision",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="core.collectiblemediarevision",
            ),
        ),
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="buy_margin_percent_nft",
            field=models.PositiveSmallIntegerField(
                default=3,
                help_text="NFT catalog markup on collectible resale Stars→USDT cost. 3 = +3%.",
            ),
        ),
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="nft_collections",
            field=models.TextField(
                blank=True,
                default="",
                help_text=(
                    "Collectible base gift type IDs for Telegram resale sync (one long integer per line). "
                    "Synced via payments.getResaleStarGifts; media stored locally like gifts."
                ),
            ),
        ),
    ]
