from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0048_user_privacy_transparent"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="privacy_show_channel",
            field=models.BooleanField(default=True),
        ),
    ]
