from django.db import migrations, models


def mark_current_monitor(apps, schema_editor):
    Account = apps.get_model("core", "Account")
    Account.objects.filter(monitor_enabled=True).update(ops_payment=True)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0116_shop_announcement_is_active"),
    ]

    operations = [
        migrations.AddField(
            model_name="account",
            name="ops_payment",
            field=models.BooleanField(
                default=False,
                help_text="Console payment-monitor account. Stays set when the listener is stopped.",
            ),
        ),
        migrations.RunPython(mark_current_monitor, migrations.RunPython.noop),
    ]
