# Meta ordering matches board + place (no schema change).

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0112_referral_prize_leaderboard"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="prizeslotconfig",
            options={
                "ordering": ["board", "place"],
                "verbose_name": "Prize leaderboard slot",
                "verbose_name_plural": "Prize leaderboard slots",
            },
        ),
    ]