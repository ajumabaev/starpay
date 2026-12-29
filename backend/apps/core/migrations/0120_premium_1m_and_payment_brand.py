from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0119_alter_actionsnapshot_kind"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="premium_usd_price_1",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("0"),
                help_text="USD price for 1 month Premium. Manual fulfill; hidden from the shop while 0.",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="premium_uzs_price_1",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0"),
                help_text="UZS price for 1 month Premium (synced with USD via FX rate). Hidden while 0.",
                max_digits=18,
            ),
        ),
        migrations.AddField(
            model_name="paymentcard",
            name="brand",
            field=models.CharField(
                choices=[("humo", "HUMO"), ("uzcard", "Uzcard")],
                default="humo",
                help_text="Which bank bot the payment monitor listens to. Does not change Telethon auth.",
                max_length=16,
            ),
        ),
    ]
