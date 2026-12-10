import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0101_user_theme_mode"),
    ]

    operations = [
        migrations.CreateModel(
            name="ShopAnnouncementFrame",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("href", models.URLField(max_length=512)),
                ("sort_order", models.PositiveIntegerField(db_index=True, default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "app_config",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="shop_announcement_frames",
                        to="core.appconfigsingleton",
                    ),
                ),
                (
                    "media",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="shop_announcement_frames",
                        to="core.mediaasset",
                    ),
                ),
            ],
            options={
                "verbose_name": "Shop announcement slide",
                "verbose_name_plural": "Shop announcement slides",
                "ordering": ["sort_order", "pk"],
            },
        ),
    ]