# Acquisition source from Telegram /start (non-referral deep links).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0087_prize_leaderboard"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="acquisition_source",
            field=models.CharField(
                blank=True,
                db_index=True,
                default="",
                help_text=(
                    "Where the user first arrived from (Telegram /start payload that is not a "
                    "referral code), e.g. instagram. Empty = organic / unknown."
                ),
                max_length=64,
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="acquisition_source_at",
            field=models.DateTimeField(
                blank=True,
                help_text="When acquisition_source was first set.",
                null=True,
            ),
        ),
    ]
