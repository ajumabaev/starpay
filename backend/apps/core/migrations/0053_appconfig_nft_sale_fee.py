from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0052_appconfig_nft_withdraw_fee_stars"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="nft_sale_fee_percent",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("1.00"),
                help_text="Platform fee on inventory NFT sales (% of list price). Default 1%.",
                max_digits=5,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="nft_sale_fee_min_stars",
            field=models.PositiveIntegerField(
                default=1,
                help_text="Minimum platform fee (Stars) on inventory NFT sales.",
            ),
        ),
    ]
