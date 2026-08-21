from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0040_disable_nft_catalog_and_fixed_prices"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="order_pending_ttl_minutes",
            field=models.PositiveIntegerField(
                default=30,
                help_text="Auto-cancel pending_payment buy orders older than this many minutes. Default 30.",
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="stars_volume_discounts",
            field=models.JSONField(
                blank=True,
                default=list,
                help_text=(
                    'Stars volume tiers as JSON list: [{"min_qty":50,"percent":0},{"min_qty":500,"percent":3}]. '
                    "Nearest lower min_qty wins. percent 0–50."
                ),
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="premium_volume_discounts",
            field=models.JSONField(
                blank=True,
                default=list,
                help_text=(
                    'Premium volume tiers as JSON list: [{"min_qty":3,"percent":0},{"min_qty":12,"percent":7}]. '
                    "min_qty is months (3/6/12). percent 0–50."
                ),
            ),
        ),
    ]
