# Gifts may reuse the HUMO monitor Telethon account (default).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0029_fragment_send_anonymous"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="gifts_use_monitor_account",
            field=models.BooleanField(
                default=True,
                help_text="When True, gift catalog/send uses the HUMO monitor Telethon session.",
            ),
        ),
    ]
