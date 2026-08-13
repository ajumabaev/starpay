from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0037_collectible_listing_browse_indexes"),
    ]

    operations = [
        migrations.AddField(
            model_name="wallet",
            name="binance_topup_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="wallet",
            name="binance_usdt_min_threshold",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("20"),
                help_text="Trigger a Binance USDT (TON) withdraw when Fragment wallet USDT is below this.",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="wallet",
            name="binance_usdt_topup_amount",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("50"),
                help_text="USDT amount to withdraw from Binance per top-up (TON network). Must exceed the threshold.",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="wallet",
            name="binance_api_key_encrypted",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="wallet",
            name="binance_api_secret_encrypted",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="wallet",
            name="binance_topup_status",
            field=models.CharField(blank=True, default="", max_length=240),
        ),
        migrations.AddField(
            model_name="wallet",
            name="binance_last_withdraw_id",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="wallet",
            name="binance_pending_withdraw_id",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="wallet",
            name="binance_pending_amount",
            field=models.DecimalField(decimal_places=6, default=Decimal("0"), max_digits=18),
        ),
        migrations.AddField(
            model_name="wallet",
            name="binance_last_topup_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="wallet",
            name="binance_awaiting_credit_until",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
