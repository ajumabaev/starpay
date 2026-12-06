# Drop verbose help_text on rewards settings fields (admin labels only).

from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0094_giveaway_tickets_enabled_default_true"),
    ]

    operations = [
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="giveaway_ticket_spend_uzs",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("5000.00"),
                max_digits=18,
            ),
        ),
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="prize_leaderboard_enabled",
            field=models.BooleanField(default=False),
        ),
    ]
