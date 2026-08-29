from django.db import migrations, models
import django.db.models.deletion


def migrate_json_guide_images(apps, schema_editor):
    AppConfigSingleton = apps.get_model("core", "AppConfigSingleton")
    MediaAsset = apps.get_model("core", "MediaAsset")
    DepositGiftGuideFrame = apps.get_model("core", "DepositGiftGuideFrame")

    cfg = AppConfigSingleton.objects.order_by("pk").first()
    if cfg is None:
        return

    raw = getattr(cfg, "nft_deposit_gift_guide_images", None) or []
    if not isinstance(raw, list):
        raw = []

    sort_order = 0
    for item in raw:
        url = str(item or "").strip()
        if not url:
            continue
        asset = MediaAsset.objects.create(
            title=f"Deposit guide {sort_order + 1}",
            kind="image",
            external_url=url,
            is_validated=True,
        )
        DepositGiftGuideFrame.objects.create(
            app_config=cfg,
            media=asset,
            sort_order=sort_order,
        )
        sort_order += 1


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0055_user_onboarding"),
    ]

    operations = [
        migrations.CreateModel(
            name="DepositGiftGuideFrame",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("sort_order", models.PositiveIntegerField(db_index=True, default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "app_config",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="deposit_gift_guide_frames",
                        to="core.appconfigsingleton",
                    ),
                ),
                (
                    "media",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="deposit_gift_guide_frames",
                        to="core.mediaasset",
                    ),
                ),
            ],
            options={
                "verbose_name": "Deposit gift guide frame",
                "verbose_name_plural": "Deposit gift guide frames",
                "ordering": ["sort_order", "pk"],
            },
        ),
        migrations.RunPython(migrate_json_guide_images, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="appconfigsingleton",
            name="nft_deposit_gift_guide_images",
        ),
    ]
