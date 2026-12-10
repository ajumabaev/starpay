from django.db import migrations, models
import django.db.models.deletion


def sync_system_messages(apps, schema_editor):
    from apps.core.system_broadcast_sync import sync_system_broadcast_messages

    sync_system_broadcast_messages()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0107_inventory_gift_premium_events"),
    ]

    operations = [
        migrations.AddField(
            model_name="broadcastmessage",
            name="message_kind",
            field=models.CharField(
                choices=[("campaign", "Campaign library"), ("system", "System (fixed)")],
                db_index=True,
                default="campaign",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="broadcastmessage",
            name="schedule_notes",
            field=models.TextField(
                blank=True,
                default="",
                help_text="When/how this system message is sent (read-only in admin).",
            ),
        ),
        migrations.AddField(
            model_name="broadcastmessage",
            name="system_group",
            field=models.CharField(
                blank=True,
                db_index=True,
                default="",
                help_text="order_system, prize_rating — for admin filters and schedule notes.",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="broadcastmessage",
            name="system_key",
            field=models.CharField(
                blank=True,
                db_index=True,
                default="",
                help_text="Stable slug for automated sends (order_unpaid_reminder, prize_daily_place_1, …).",
                max_length=64,
                null=True,
                unique=True,
            ),
        ),
        migrations.AddField(
            model_name="broadcastmessage",
            name="webapp_page_key",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Open button target: home, stars, orders, rating, …",
                max_length=32,
            ),
        ),
        migrations.CreateModel(
            name="SystemBroadcastDelivery",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "status",
                    models.CharField(
                        choices=[("sent", "Sent"), ("failed", "Failed"), ("skipped", "Skipped")],
                        db_index=True,
                        default="sent",
                        max_length=16,
                    ),
                ),
                ("error_detail", models.CharField(blank=True, default="", max_length=255)),
                ("sent_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "buy_order",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="system_broadcast_deliveries",
                        to="core.buyorder",
                    ),
                ),
                (
                    "message",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="system_deliveries",
                        to="core.broadcastmessage",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="system_broadcast_deliveries",
                        to="core.user",
                    ),
                ),
            ],
            options={
                "verbose_name": "System broadcast delivery",
                "verbose_name_plural": "System broadcast deliveries",
                "ordering": ["-sent_at"],
            },
        ),
        migrations.AddIndex(
            model_name="systembroadcastdelivery",
            index=models.Index(fields=["message", "status"], name="sys_bcast_msg_status_idx"),
        ),
        migrations.RunPython(sync_system_messages, migrations.RunPython.noop),
    ]