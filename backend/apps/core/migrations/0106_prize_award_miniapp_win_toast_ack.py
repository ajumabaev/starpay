from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0105_prize_leaderboard_notify"),
    ]

    operations = [
        migrations.AddField(
            model_name="prizeaward",
            name="miniapp_win_toast_ack_at",
            field=models.DateTimeField(
                blank=True,
                db_index=True,
                help_text="When the user dismissed the post-week win toast in the Mini App.",
                null=True,
            ),
        ),
    ]