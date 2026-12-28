from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0115_broadcastmessage_system_key_null"),
    ]

    operations = [
        migrations.AddField(
            model_name="shopannouncementframe",
            name="is_active",
            field=models.BooleanField(
                default=True,
                help_text="Inactive slides stay in the list and are hidden in the shop.",
            ),
        ),
    ]
