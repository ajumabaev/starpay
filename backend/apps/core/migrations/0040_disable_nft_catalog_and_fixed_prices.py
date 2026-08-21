from decimal import Decimal

from django.db import migrations, models


def clear_nft_catalog(apps, schema_editor):
    """Wipe marketplace NFT catalog data; keep schema for a future user-owned flow."""
    CollectibleGiftListing = apps.get_model("core", "CollectibleGiftListing")
    CollectibleMediaRevision = apps.get_model("core", "CollectibleMediaRevision")
    NftGiftCollection = apps.get_model("core", "NftGiftCollection")
    NftGiftModel = apps.get_model("core", "NftGiftModel")
    NftGiftBackdrop = apps.get_model("core", "NftGiftBackdrop")
    NftGiftSymbol = apps.get_model("core", "NftGiftSymbol")
    MediaAsset = apps.get_model("core", "MediaAsset")
    GiftMediaRevision = apps.get_model("core", "GiftMediaRevision")
    AppConfigSingleton = apps.get_model("core", "AppConfigSingleton")

    rev_qs = CollectibleMediaRevision.objects.all()
    media_ids: set = set()
    for field in ("preview_id", "thumb_id", "animated_id"):
        media_ids.update(rev_qs.exclude(**{field: None}).values_list(field, flat=True))

    CollectibleGiftListing.objects.all().delete()
    NftGiftCollection.objects.all().delete()
    NftGiftModel.objects.all().delete()
    NftGiftBackdrop.objects.all().delete()
    NftGiftSymbol.objects.all().delete()

    gift_media: set = set()
    for field in ("preview_id", "thumb_id", "animated_id"):
        gift_media.update(
            GiftMediaRevision.objects.exclude(**{field: None}).values_list(field, flat=True)
        )
    if media_ids:
        MediaAsset.objects.filter(id__in=media_ids).exclude(id__in=gift_media).delete()

    AppConfigSingleton.objects.update(nft_catalog_enabled=False)

    try:
        from django.conf import settings
        from django.core.cache import cache

        prefixes = (
            "nft_",
            "nft_frag_",
            "nft_resale_",
            "nft_catalog_",
            "nft_frag_preview_v2:",
        )
        deleted_pattern = False
        delete_pattern = getattr(cache, "delete_pattern", None)
        if callable(delete_pattern):
            for prefix in prefixes:
                try:
                    delete_pattern(f"{prefix}*")
                    deleted_pattern = True
                except Exception:  # noqa: BLE001
                    pass
        if not deleted_pattern:
            redis_url = (getattr(settings, "REDIS_URL", None) or "").strip()
            if redis_url:
                try:
                    import redis

                    client = redis.from_url(redis_url)
                    for prefix in ("nft_*", "nft_frag_*", "nft_resale_*", "nft_catalog_*"):
                        for key in client.scan_iter(match=prefix, count=200):
                            client.delete(key)
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        pass


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0039_wallet_binance_keys_env"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="buy_price_fixed_stars",
            field=models.BooleanField(
                default=False,
                help_text="When True, charge stars_usd_per_star × quantity (USD) instead of margin %.",
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="stars_usd_per_star",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("0"),
                help_text="Fixed USD price for one Star (Stars product). Required when fixed is on.",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="buy_price_fixed_premium",
            field=models.BooleanField(
                default=False,
                help_text="When True, charge premium_usd_price_{3,6,12} instead of margin %.",
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="premium_usd_price_3",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("0"),
                help_text="Fixed USD price for 3 months Premium. Required when fixed is on.",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="premium_usd_price_6",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("0"),
                help_text="Fixed USD price for 6 months Premium. Required when fixed is on.",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="premium_usd_price_12",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("0"),
                help_text="Fixed USD price for 12 months Premium. Required when fixed is on.",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="buy_price_fixed_gifts",
            field=models.BooleanField(
                default=False,
                help_text="When True, charge gifts_usd_per_star × gift star_count (USD) instead of margin %.",
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="gifts_usd_per_star",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("0"),
                help_text="Fixed USD price for one Star when pricing gifts. Required when fixed is on.",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="buy_price_fixed_nft",
            field=models.BooleanField(
                default=False,
                help_text="When True, charge nft_usd_per_star × listing stars_price (USD) instead of margin %.",
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="nft_usd_per_star",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("0"),
                help_text="Fixed USD price for one Star when pricing NFT resales. Required when fixed is on.",
                max_digits=18,
            ),
        ),
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="buy_margin_percent",
            field=models.PositiveSmallIntegerField(
                default=3,
                help_text="Stars markup on Fragment USDT cost. 3 = +3%. Ignored when fixed price is on.",
            ),
        ),
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="buy_margin_percent_premium",
            field=models.PositiveSmallIntegerField(
                default=3,
                help_text="Premium markup on Fragment USDT cost. 3 = +3%. Ignored when fixed price is on.",
            ),
        ),
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="buy_margin_percent_gifts",
            field=models.PositiveSmallIntegerField(
                default=3,
                help_text="Gifts markup on Fragment/Stars USDT cost. 3 = +3%. Ignored when fixed price is on.",
            ),
        ),
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="buy_margin_percent_nft",
            field=models.PositiveSmallIntegerField(
                default=3,
                help_text="NFT catalog markup on collectible resale Stars→USDT cost. 3 = +3%. Ignored when fixed.",
            ),
        ),
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="nft_catalog_enabled",
            field=models.BooleanField(
                default=False,
                help_text="When False, NFT list/detail API returns empty / unavailable.",
            ),
        ),
        migrations.RunPython(clear_nft_catalog, noop_reverse),
    ]
