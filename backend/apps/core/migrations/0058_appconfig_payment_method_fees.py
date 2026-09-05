# Generated manually for payment method checkout fees.

from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0057_alter_appconfigsingleton_nft_sale_fee_percent_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="pay_p2p_fee_percent",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0"),
                help_text="Extra %% charged on P2P card checkout (on top of order amount). Default 0.",
                max_digits=5,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="pay_click_fee_percent",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("5"),
                help_text="Extra %% charged on Click (inPAY) checkout. Default 5.",
                max_digits=5,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="pay_payme_fee_percent",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("5"),
                help_text="Extra %% charged on Payme (inPAY) checkout. Default 5.",
                max_digits=5,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="pay_whop_fee_percent",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0"),
                help_text="Extra %% charged on Whop card checkout. Default 0.",
                max_digits=5,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="pay_prime_fee_percent",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0"),
                help_text="Extra %% charged on PrimePayments checkout. Default 0.",
                max_digits=5,
            ),
        ),
    ]
