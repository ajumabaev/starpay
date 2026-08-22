# Generated manually for stars_volume_max_percent

from decimal import Decimal

from django.db import migrations, models


def backfill_stars_volume_max(apps, schema_editor):
    AppConfig = apps.get_model("core", "AppConfigSingleton")
    for row in AppConfig.objects.all():
        raw = row.stars_volume_discounts or []
        if not isinstance(raw, list) or not raw:
            continue
        best = Decimal("0")
        for item in raw:
            if not isinstance(item, dict):
                continue
            try:
                pct = Decimal(str(item.get("percent") or "0"))
            except Exception:
                continue
            if pct > best:
                best = pct
        if best > 0 and (row.stars_volume_max_percent or 0) == 0:
            row.stars_volume_max_percent = min(best, Decimal("50"))
            row.save(update_fields=["stars_volume_max_percent"])


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0042_fixed_price_uzs_fields"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="stars_volume_max_percent",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0"),
                help_text=(
                    "Max Stars volume discount %% (0–50). When > 0, tiers are auto-spread across "
                    "enabled Stars packages from 0% (smallest) to this max (largest), step ~0.5."
                ),
                max_digits=5,
            ),
        ),
        migrations.RunPython(backfill_stars_volume_max, migrations.RunPython.noop),
    ]
