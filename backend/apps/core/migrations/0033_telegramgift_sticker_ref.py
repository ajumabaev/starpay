"""Add TelegramGift.sticker_ref for on-demand media proxy (no local file persist)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0032_collectible_gift_listings"),
    ]

    operations = [
        migrations.AddField(
            model_name="telegramgift",
            name="sticker_ref",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
