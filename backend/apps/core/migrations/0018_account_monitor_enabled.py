from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0017_alter_appconfigsingleton_buy_margin_percent_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="account",
            name="monitor_enabled",
            field=models.BooleanField(
                default=False,
                help_text="Start HUMO payment listener (Telethon). Turn on after Auth.",
            ),
        ),
    ]
