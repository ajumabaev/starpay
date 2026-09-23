# Generated manually: Telegram broadcast campaigns + user bot activity fields.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0068_user_money_ops_frozen"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="bot_blocked",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "User blocked the Telegram bot (or chat is inaccessible). "
                    "Broadcasts still attempt delivery; cleared on successful send or inbound touch."
                ),
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="bot_blocked_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="user",
            name="last_bot_interaction_at",
            field=models.DateTimeField(
                blank=True,
                help_text="Last inbound contact with the Telegram bot (e.g. /start).",
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="last_miniapp_at",
            field=models.DateTimeField(
                blank=True,
                help_text="Last Mini App / WebApp auth touch.",
                null=True,
            ),
        ),
        migrations.CreateModel(
            name="BroadcastMessage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=128)),
                ("text", models.TextField(help_text="Telegram message body (max ~4096 chars).")),
                (
                    "parse_mode",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("HTML", "HTML"),
                            ("Markdown", "Markdown"),
                            ("MarkdownV2", "MarkdownV2"),
                            ("", "Plain text"),
                        ],
                        default="HTML",
                        max_length=16,
                    ),
                ),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "ordering": ["-updated_at"],
            },
        ),
        migrations.CreateModel(
            name="BroadcastCampaign",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=128)),
                ("is_active", models.BooleanField(db_index=True, default=False)),
                (
                    "audience_mode",
                    models.CharField(
                        choices=[
                            ("all", "All users"),
                            ("selected", "Selected users"),
                            ("single", "Single user"),
                        ],
                        default="all",
                        max_length=16,
                    ),
                ),
                (
                    "inactive_only",
                    models.BooleanField(
                        default=False,
                        help_text="Only users with no bot and no Mini App activity within the threshold.",
                    ),
                ),
                (
                    "inactive_unit",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("minutes", "Minutes"),
                            ("hours", "Hours"),
                            ("days", "Days"),
                            ("weeks", "Weeks"),
                            ("months", "Months"),
                        ],
                        default="days",
                        max_length=16,
                    ),
                ),
                ("inactive_value", models.PositiveIntegerField(default=7)),
                (
                    "schedule_mode",
                    models.CharField(
                        choices=[("once", "Once"), ("cyclic", "Cyclic")],
                        default="once",
                        max_length=16,
                    ),
                ),
                (
                    "interval_unit",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("minutes", "Minutes"),
                            ("hours", "Hours"),
                            ("days", "Days"),
                            ("weeks", "Weeks"),
                            ("months", "Months"),
                        ],
                        default="days",
                        max_length=16,
                    ),
                ),
                (
                    "interval_value",
                    models.PositiveIntegerField(default=1, help_text="Required for cyclic campaigns."),
                ),
                ("next_run_at", models.DateTimeField(blank=True, db_index=True, null=True)),
                ("last_run_at", models.DateTimeField(blank=True, null=True)),
                ("once_completed_at", models.DateTimeField(blank=True, null=True)),
                (
                    "priority",
                    models.IntegerField(
                        default=100,
                        help_text="Lower runs first when multiple campaigns are due.",
                    ),
                ),
                (
                    "min_gap_seconds",
                    models.PositiveIntegerField(
                        default=1,
                        help_text="Pause between messages to the same user within one run.",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "audience_users",
                    models.ManyToManyField(
                        blank=True,
                        related_name="broadcast_campaigns",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["priority", "id"],
            },
        ),
        migrations.CreateModel(
            name="BroadcastCampaignMessage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("position", models.PositiveIntegerField(default=0)),
                (
                    "campaign",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="campaign_messages",
                        to="core.broadcastcampaign",
                    ),
                ),
                (
                    "message",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="campaign_links",
                        to="core.broadcastmessage",
                    ),
                ),
            ],
            options={
                "ordering": ["position", "id"],
            },
        ),
        migrations.CreateModel(
            name="BroadcastRun",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("running", "Running"),
                            ("completed", "Completed"),
                            ("failed", "Failed"),
                            ("cancelled", "Cancelled"),
                        ],
                        db_index=True,
                        default="pending",
                        max_length=16,
                    ),
                ),
                ("started_at", models.DateTimeField(blank=True, null=True)),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                ("targeted_count", models.PositiveIntegerField(default=0)),
                ("sent_count", models.PositiveIntegerField(default=0)),
                ("failed_count", models.PositiveIntegerField(default=0)),
                ("skipped_count", models.PositiveIntegerField(default=0)),
                ("error_detail", models.CharField(blank=True, default="", max_length=255)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "campaign",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="runs",
                        to="core.broadcastcampaign",
                    ),
                ),
            ],
            options={
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="BroadcastDelivery",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("queued", "Queued"),
                            ("sent", "Sent"),
                            ("failed", "Failed"),
                            ("skipped", "Skipped"),
                        ],
                        db_index=True,
                        default="queued",
                        max_length=16,
                    ),
                ),
                ("error_code", models.CharField(blank=True, default="", max_length=64)),
                ("error_detail", models.CharField(blank=True, default="", max_length=255)),
                ("sent_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "campaign",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="deliveries",
                        to="core.broadcastcampaign",
                    ),
                ),
                (
                    "message",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="deliveries",
                        to="core.broadcastmessage",
                    ),
                ),
                (
                    "run",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="deliveries",
                        to="core.broadcastrun",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="broadcast_deliveries",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["id"],
            },
        ),
        migrations.AddIndex(
            model_name="broadcastcampaign",
            index=models.Index(fields=["is_active", "next_run_at"], name="bcast_active_nextrun_idx"),
        ),
        migrations.AddConstraint(
            model_name="broadcastcampaignmessage",
            constraint=models.UniqueConstraint(
                fields=("campaign", "position"),
                name="bcast_campaign_position_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="broadcastcampaignmessage",
            constraint=models.UniqueConstraint(
                fields=("campaign", "message"),
                name="bcast_campaign_message_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="broadcastrun",
            index=models.Index(fields=["campaign", "status"], name="bcast_run_campaign_status_idx"),
        ),
        migrations.AddConstraint(
            model_name="broadcastdelivery",
            constraint=models.UniqueConstraint(
                fields=("run", "user", "message"),
                name="bcast_delivery_run_user_msg_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="broadcastdelivery",
            index=models.Index(fields=["run", "status"], name="bcast_delivery_run_status_idx"),
        ),
        migrations.AddIndex(
            model_name="broadcastdelivery",
            index=models.Index(fields=["user", "sent_at"], name="bcast_delivery_user_sent_idx"),
        ),
    ]
