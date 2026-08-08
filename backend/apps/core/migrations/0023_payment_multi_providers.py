# Generated manually for multi-provider payments.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0022_user_preferred_currency_default_usd"),
    ]

    operations = [
        migrations.AddField(
            model_name="payment",
            name="checkout_url",
            field=models.URLField(blank=True, default="", max_length=1024),
        ),
        migrations.AlterField(
            model_name="payment",
            name="provider",
            field=models.CharField(
                choices=[
                    ("mock", "Mock"),
                    ("card_tg", "Card (Telegram scrape)"),
                    ("inpay_click", "Click (inPAY)"),
                    ("inpay_payme", "Payme (inPAY)"),
                    ("whop", "Card (Whop)"),
                    ("prime", "Card / SBP (PrimePayments)"),
                ],
                default="card_tg",
                max_length=32,
            ),
        ),
    ]
