# Generated manually: align AppConfig.risk_hold_amount_uzs default to UZB 400000.

from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0063_risk_readiness_tiers"),
    ]

    operations = [
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="risk_hold_amount_uzs",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("400000"),
                help_text="Amounts at/above this UZS may be held for new/low-history accounts.",
                max_digits=18,
            ),
        ),
    ]
