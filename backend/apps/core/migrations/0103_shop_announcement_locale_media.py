import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0102_shop_announcement_frames"),
    ]

    operations = [
        migrations.AddField(
            model_name="shopannouncementframe",
            name="same_image_all_locales",
            field=models.BooleanField(
                default=True,
                help_text="When enabled, one image is shown for every app language.",
            ),
        ),
        migrations.CreateModel(
            name="ShopAnnouncementLocaleMedia",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "locale",
                    models.CharField(
                        choices=[("en", "English"), ("ru", "Русский"), ("uz", "O‘zbekcha")],
                        max_length=5,
                    ),
                ),
                (
                    "frame",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="locale_media",
                        to="core.shopannouncementframe",
                    ),
                ),
                (
                    "media",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="shop_announcement_locale_media",
                        to="core.mediaasset",
                    ),
                ),
            ],
            options={
                "verbose_name": "Shop announcement locale image",
                "verbose_name_plural": "Shop announcement locale images",
                "unique_together": {("frame", "locale")},
            },
        ),
    ]