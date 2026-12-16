from django.db import migrations, models


def empty_system_keys_to_null(apps, schema_editor):
    BroadcastMessage = apps.get_model("core", "BroadcastMessage")
    BroadcastMessage.objects.filter(system_key="").update(system_key=None)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0114_inventory_history_event_number"),
    ]

    operations = [
        migrations.RunPython(empty_system_keys_to_null, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="broadcastmessage",
            name="system_key",
            field=models.CharField(
                blank=True,
                db_index=True,
                default=None,
                help_text="Stable slug for automated sends (order_unpaid_reminder, prize_daily_place_1, …).",
                max_length=64,
                null=True,
                unique=True,
            ),
        ),
    ]