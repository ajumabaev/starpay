import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0104_shop_announcement_theme_href_variants"),
    ]

    operations = [
        migrations.AddField(
            model_name="prizecontestweek",
            name="results_channel_chat_id",
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="prizecontestweek",
            name="results_channel_message_id",
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name="PrizeLeaderboardDailyPlace",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("week_key", models.CharField(db_index=True, max_length=16)),
                ("local_date", models.DateField(db_index=True)),
                (
                    "place",
                    models.PositiveIntegerField(
                        default=0,
                        help_text="1-based rank in the prize week; 0 = outside top leaderboard slice.",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "contest_week",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="daily_places",
                        to="core.prizecontestweek",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="prize_daily_places",
                        to="core.user",
                    ),
                ),
            ],
            options={
                "verbose_name": "Prize daily place",
                "verbose_name_plural": "Prize daily places",
                "unique_together": {("user", "week_key", "local_date")},
            },
        ),
        migrations.CreateModel(
            name="PrizeLeaderboardNotifyLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("week_key", models.CharField(db_index=True, max_length=16)),
                ("notify_key", models.CharField(db_index=True, max_length=64)),
                ("sent_at", models.DateTimeField(auto_now_add=True)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="prize_notify_logs",
                        to="core.user",
                    ),
                ),
            ],
            options={
                "verbose_name": "Prize notify log",
                "verbose_name_plural": "Prize notify logs",
                "unique_together": {("user", "week_key", "notify_key")},
            },
        ),
        migrations.AddIndex(
            model_name="prizeleaderboarddailyplace",
            index=models.Index(fields=["week_key", "local_date", "place"], name="prize_daily_wk_dt_pl_idx"),
        ),
    ]