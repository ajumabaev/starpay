# Per-product buy margins (Stars / Premium / Gifts).

from django.db import migrations, models


def copy_legacy_margin(apps, schema_editor):
    AppConfigSingleton = apps.get_model("core", "AppConfigSingleton")
    for row in AppConfigSingleton.objects.all().iterator():
        value = int(row.buy_margin_percent or 3)
        AppConfigSingleton.objects.filter(pk=row.pk).update(
            buy_margin_percent_premium=value,
            buy_margin_percent_gifts=value,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0027_gifts_and_multi_account"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="buy_margin_percent_gifts",
            field=models.PositiveSmallIntegerField(
                default=3,
                help_text="Gifts markup on Fragment/Stars USDT cost. 3 = +3%.",
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="buy_margin_percent_premium",
            field=models.PositiveSmallIntegerField(
                default=3,
                help_text="Premium markup on Fragment USDT cost. 3 = +3%.",
            ),
        ),
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="buy_margin_percent",
            field=models.PositiveSmallIntegerField(
                default=3,
                help_text="Stars markup on Fragment USDT cost. 3 = +3%.",
            ),
        ),
        migrations.RunPython(copy_legacy_margin, migrations.RunPython.noop),
    ]
