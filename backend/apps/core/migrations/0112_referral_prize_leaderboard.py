# Referral weekly prize board — separate toggle, slots, and contest weeks.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0111_remove_giveaway_title"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="referral_prize_leaderboard_enabled",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "When True, Mini App /rating shows the weekly referral contest "
                    "(distinct prizes from the buyer prize board)."
                ),
            ),
        ),
        migrations.AddField(
            model_name="prizeslotconfig",
            name="board",
            field=models.CharField(
                choices=[
                    ("buyers", "Buyer leaderboard"),
                    ("referrals", "Referral leaderboard"),
                ],
                db_index=True,
                default="buyers",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="prizecontestweek",
            name="board",
            field=models.CharField(
                choices=[
                    ("buyers", "Buyer leaderboard"),
                    ("referrals", "Referral leaderboard"),
                ],
                db_index=True,
                default="buyers",
                max_length=16,
            ),
        ),
        migrations.AlterField(
            model_name="prizeslotconfig",
            name="place",
            field=models.PositiveSmallIntegerField(
                choices=[(1, "1st place"), (2, "2nd place"), (3, "3rd place"), (0, "Others (4+)")],
                db_index=True,
            ),
        ),
        migrations.AlterField(
            model_name="prizecontestweek",
            name="week_key",
            field=models.CharField(db_index=True, max_length=16),
        ),
        migrations.AddConstraint(
            model_name="prizeslotconfig",
            constraint=models.UniqueConstraint(
                fields=("board", "place"),
                name="prize_slot_board_place_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="prizecontestweek",
            constraint=models.UniqueConstraint(
                fields=("board", "week_key"),
                name="prize_week_board_key_uniq",
            ),
        ),
    ]