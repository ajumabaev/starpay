import django.db.models.deletion
from django.db import migrations, models


def copy_locale_media_to_variants(apps, schema_editor):
    LocaleMedia = apps.get_model("core", "ShopAnnouncementLocaleMedia")
    Variant = apps.get_model("core", "ShopAnnouncementMediaVariant")
    for row in LocaleMedia.objects.all().iterator():
        Variant.objects.get_or_create(
            frame_id=row.frame_id,
            locale=row.locale,
            appearance="any",
            defaults={"media_id": row.media_id},
        )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0103_shop_announcement_locale_media"),
    ]

    operations = [
        migrations.AddField(
            model_name="shopannouncementframe",
            name="same_image_all_themes",
            field=models.BooleanField(
                default=True,
                help_text="When enabled, one image is used for both light and dark theme.",
            ),
        ),
        migrations.AlterField(
            model_name="shopannouncementframe",
            name="href",
            field=models.CharField(
                help_text="https://… external, or in-app path like /shop.",
                max_length=512,
            ),
        ),
        migrations.CreateModel(
            name="ShopAnnouncementMediaVariant",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "locale",
                    models.CharField(
                        choices=[
                            ("all", "All languages"),
                            ("en", "English"),
                            ("ru", "Русский"),
                            ("uz", "O‘zbekcha"),
                        ],
                        max_length=5,
                    ),
                ),
                (
                    "appearance",
                    models.CharField(
                        choices=[
                            ("any", "Light and dark"),
                            ("light", "Light"),
                            ("dark", "Dark"),
                        ],
                        max_length=8,
                    ),
                ),
                (
                    "frame",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="media_variants",
                        to="core.shopannouncementframe",
                    ),
                ),
                (
                    "media",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="shop_announcement_media_variants",
                        to="core.mediaasset",
                    ),
                ),
            ],
            options={
                "verbose_name": "Shop announcement media variant",
                "verbose_name_plural": "Shop announcement media variants",
                "unique_together": {("frame", "locale", "appearance")},
            },
        ),
        migrations.RunPython(copy_locale_media_to_variants, migrations.RunPython.noop),
        migrations.DeleteModel(
            name="ShopAnnouncementLocaleMedia",
        ),
    ]