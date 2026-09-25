# Spend gift thresholds: USD 6dp + UZS mirror (like fixed Stars prices).

from decimal import Decimal

from django.db import migrations, models


def forwards_fill_threshold_uzs(apps, schema_editor):
    SpendGiftTier = apps.get_model("core", "SpendGiftTier")
    AppConfig = apps.get_model("core", "AppConfigSingleton")
    cfg = AppConfig.objects.order_by("id").first()
    rate = Decimal(getattr(cfg, "usd_uzs_rate", None) or 0) if cfg else Decimal("0")
    if rate <= 0:
        rate = Decimal("12500")
    for tier in SpendGiftTier.objects.all().iterator():
        usd = Decimal(tier.threshold_usd or 0)
        uzs = Decimal(getattr(tier, "threshold_uzs", 0) or 0)
        if usd > 0 and uzs <= 0:
            tier.threshold_uzs = (usd * rate).quantize(Decimal("0.01"))
            tier.save(update_fields=["threshold_uzs"])


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0083_spendgifttier_active_help"),
    ]

    operations = [
        migrations.AlterField(
            model_name="spendgiftclaim",
            name="threshold_usd",
            field=models.DecimalField(decimal_places=6, default=Decimal("0"), max_digits=18),
        ),
        migrations.AlterField(
            model_name="spendgifttier",
            name="threshold_usd",
            field=models.DecimalField(
                decimal_places=6,
                help_text=(
                    "Required today spend in USD (sum amount_usdt_charged). "
                    "Admin may enter UZS; both sides sync via FX like fixed Stars prices."
                ),
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="spendgifttier",
            name="threshold_uzs",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0"),
                help_text=(
                    "UZS display/entry mirror of threshold_usd "
                    "(synced via FX; USD is canonical for unlock)."
                ),
                max_digits=18,
            ),
        ),
        migrations.RunPython(forwards_fill_threshold_uzs, migrations.RunPython.noop),
    ]
