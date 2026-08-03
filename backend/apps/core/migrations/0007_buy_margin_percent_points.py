from django.db import migrations, models


def convert_margin_to_points(apps, schema_editor):
    """Legacy stored 103 for +3%. Convert values ≥100 to markup points."""
    AppConfigSingleton = apps.get_model("core", "AppConfigSingleton")
    for row in AppConfigSingleton.objects.all():
        value = int(row.buy_margin_percent or 0)
        if value >= 100:
            AppConfigSingleton.objects.filter(pk=row.pk).update(buy_margin_percent=value - 100)

    BuyOrder = apps.get_model("core", "BuyOrder")
    for row in BuyOrder.objects.filter(margin_percent__gte=100).iterator():
        BuyOrder.objects.filter(pk=row.pk).update(margin_percent=int(row.margin_percent) - 100)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0006_user_telegram_profile_fields"),
    ]

    operations = [
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="buy_margin_percent",
            field=models.PositiveSmallIntegerField(
                default=3,
                help_text="Markup on top of STON.fi USDT cost. 3 = +3%.",
            ),
        ),
        migrations.AlterField(
            model_name="buyorder",
            name="margin_percent",
            field=models.PositiveSmallIntegerField(default=3),
        ),
        migrations.RunPython(convert_margin_to_points, migrations.RunPython.noop),
    ]
