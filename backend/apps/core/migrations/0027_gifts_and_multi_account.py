# Generated manually for gifts catalog + multi-account Telethon.

import django.db.models.deletion
from django.db import migrations, models
import uuid


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0026_appconfig_order_notify_chat"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="account",
            options={"ordering": ["id"], "verbose_name": "Account", "verbose_name_plural": "Accounts"},
        ),
        migrations.AddField(
            model_name="account",
            name="gift_ops",
            field=models.BooleanField(
                default=False,
                help_text="Use this session for Telegram gift catalog sync and gift sends.",
            ),
        ),
        migrations.AddField(
            model_name="account",
            name="telegram_username",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Filled from Telethon get_me after Auth (Fragment Stars top-up target).",
                max_length=64,
            ),
        ),
        migrations.AddField(
            model_name="account",
            name="telegram_user_id",
            field=models.BigIntegerField(blank=True, default=None, null=True),
        ),
        migrations.CreateModel(
            name="TelegramGift",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("gift_id", models.CharField(db_index=True, max_length=64, unique=True)),
                ("star_count", models.PositiveIntegerField(default=0)),
                ("is_animated", models.BooleanField(default=False)),
                ("title_en", models.CharField(blank=True, default="", max_length=128)),
                ("title_ru", models.CharField(blank=True, default="", max_length=128)),
                ("title_uz", models.CharField(blank=True, default="", max_length=128)),
                (
                    "is_available",
                    models.BooleanField(
                        db_index=True,
                        default=False,
                        help_text="Shown in the Mini App only when True and all titles are filled.",
                    ),
                ),
                (
                    "telegram_present",
                    models.BooleanField(
                        default=True,
                        help_text="False when the last catalog sync no longer returned this gift.",
                    ),
                ),
                ("sort_order", models.PositiveIntegerField(default=0)),
                ("synced_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Telegram gift",
                "verbose_name_plural": "Telegram gifts",
                "ordering": ["sort_order", "star_count", "gift_id"],
            },
        ),
        migrations.CreateModel(
            name="GiftMediaRevision",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("telegram_file_unique_id", models.CharField(blank=True, db_index=True, default="", max_length=128)),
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
                    "gift",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="media_revisions",
                        to="core.telegramgift",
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
                "verbose_name": "Gift media revision",
                "verbose_name_plural": "Gift media revisions",
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddField(
            model_name="telegramgift",
            name="media_revision",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="core.giftmediarevision",
            ),
        ),
    ]
