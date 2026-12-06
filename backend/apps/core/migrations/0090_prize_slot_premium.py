# Premium display-only prize slots for weekly prize leaderboard.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0089_giveaway_tickets"),
    ]

    operations = [
        migrations.AddField(
            model_name="prizeslotconfig",
            name="premium_months",
            field=models.PositiveSmallIntegerField(
                blank=True,
                choices=[(3, "3 months"), (6, "6 months"), (12, "12 months")],
                help_text=(
                    "Premium duration shown on the leaderboard chip. "
                    "Display only — not granted to inventory."
                ),
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name="prizeslotconfig",
            name="kind",
            field=models.CharField(
                choices=[
                    ("stars", "Stars (reward balance)"),
                    ("gift", "Telegram gift (inventory)"),
                    ("nft", "NFT (inventory)"),
                    ("premium", "Premium (display only — no inventory)"),
                ],
                default="stars",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="prizeaward",
            name="premium_months",
            field=models.PositiveSmallIntegerField(
                blank=True,
                choices=[(3, "3 months"), (6, "6 months"), (12, "12 months")],
                help_text="Copied from slot when kind=premium. Display-only; payout marks skipped.",
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name="prizeaward",
            name="kind",
            field=models.CharField(
                choices=[
                    ("stars", "Stars (reward balance)"),
                    ("gift", "Telegram gift (inventory)"),
                    ("nft", "NFT (inventory)"),
                    ("premium", "Premium (display only — no inventory)"),
                ],
                max_length=16,
            ),
        ),
    ]
