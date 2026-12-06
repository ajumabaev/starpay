# Hide toggle in admin; giveaway tickets accrual on by default.

from django.db import migrations, models


def enable_giveaway_tickets(apps, schema_editor):
    AppConfigSingleton = apps.get_model("core", "AppConfigSingleton")
    AppConfigSingleton.objects.filter(giveaway_tickets_enabled=False).update(
        giveaway_tickets_enabled=True
    )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0093_user_acquisition_drop_help_text"),
    ]

    operations = [
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="giveaway_tickets_enabled",
            field=models.BooleanField(
                default=True,
                help_text=(
                    "When True, completed BuyOrders accrue giveaway tickets toward the "
                    "spend threshold (UZS)."
                ),
            ),
        ),
        migrations.RunPython(enable_giveaway_tickets, migrations.RunPython.noop),
    ]
