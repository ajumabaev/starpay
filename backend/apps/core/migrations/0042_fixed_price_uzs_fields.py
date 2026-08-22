from decimal import Decimal

from django.db import migrations, models


def backfill_uzs_from_usd(apps, schema_editor):
    AppConfig = apps.get_model("core", "AppConfigSingleton")
    for cfg in AppConfig.objects.all():
        rate = Decimal(cfg.usd_uzs_rate or 0)
        if rate <= 0:
            rate = Decimal("12500")
        updates = []
        pairs = (
            ("stars_usd_per_star", "stars_uzs_per_star"),
            ("gifts_usd_per_star", "gifts_uzs_per_star"),
            ("nft_usd_per_star", "nft_uzs_per_star"),
            ("premium_usd_price_3", "premium_uzs_price_3"),
            ("premium_usd_price_6", "premium_uzs_price_6"),
            ("premium_usd_price_12", "premium_uzs_price_12"),
        )
        for usd_f, uzs_f in pairs:
            usd = Decimal(getattr(cfg, usd_f) or 0)
            uzs = Decimal(getattr(cfg, uzs_f) or 0)
            if usd > 0 and uzs <= 0:
                setattr(cfg, uzs_f, (usd * rate).quantize(Decimal("0.01")))
                updates.append(uzs_f)
        if updates:
            cfg.save(update_fields=updates)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0041_volume_discounts_and_order_ttl"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="stars_uzs_per_star",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0"),
                help_text="Fixed UZS price for one Star (synced with USD via FX rate).",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="premium_uzs_price_3",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0"),
                help_text="Fixed UZS price for 3 months Premium (synced with USD via FX rate).",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="premium_uzs_price_6",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0"),
                help_text="Fixed UZS price for 6 months Premium (synced with USD via FX rate).",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="premium_uzs_price_12",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0"),
                help_text="Fixed UZS price for 12 months Premium (synced with USD via FX rate).",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="gifts_uzs_per_star",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0"),
                help_text="Fixed UZS price for one Star when pricing gifts (synced with USD via FX rate).",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="nft_uzs_per_star",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0"),
                help_text="Fixed UZS price for one Star when pricing NFT resales (synced with USD via FX rate).",
                max_digits=18,
            ),
        ),
        migrations.RunPython(backfill_uzs_from_usd, migrations.RunPython.noop),
    ]
