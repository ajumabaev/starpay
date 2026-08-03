from django.db import migrations, models


def enable_swap_execution(apps, schema_editor):
    Wallet = apps.get_model("core", "Wallet")
    Wallet.objects.all().update(swap_execution_enabled=True)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0015_wallet_swap_execution"),
    ]

    operations = [
        migrations.AlterField(
            model_name="wallet",
            name="swap_execution_enabled",
            field=models.BooleanField(default=True),
        ),
        migrations.RunPython(enable_swap_execution, migrations.RunPython.noop),
    ]
