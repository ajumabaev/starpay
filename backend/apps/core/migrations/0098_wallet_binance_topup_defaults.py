# Binance top-up defaults: threshold 5 USDT, amount 10 USDT.

from decimal import Decimal

from django.db import migrations, models


def set_binance_topup_defaults(apps, schema_editor):
    Wallet = apps.get_model("core", "Wallet")
    Wallet.objects.all().update(
        binance_usdt_min_threshold=Decimal("5"),
        binance_usdt_topup_amount=Decimal("10"),
    )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0097_nft_inventory_enabled_default_false"),
    ]

    operations = [
        migrations.AlterField(
            model_name="wallet",
            name="binance_usdt_min_threshold",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("5"),
                help_text=(
                    "Trigger a Binance USDT (TON) withdraw when Fragment wallet USDT is below this."
                ),
                max_digits=18,
            ),
        ),
        migrations.AlterField(
            model_name="wallet",
            name="binance_usdt_topup_amount",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("10"),
                help_text=(
                    "USDT that must arrive on the Fragment TON wallet per top-up. "
                    "Withdraw fee is added on Binance. Floor is Binance USDT/TON withdrawMin."
                ),
                max_digits=18,
            ),
        ),
        migrations.RunPython(set_binance_topup_defaults, migrations.RunPython.noop),
    ]
