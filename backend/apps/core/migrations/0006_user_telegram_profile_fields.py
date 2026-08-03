from django.db import migrations, models


def copy_legacy_names(apps, schema_editor):
    User = apps.get_model("core", "User")
    for user in User.objects.all().iterator():
        updates = []
        if not user.telegram_first_name and user.first_name:
            user.telegram_first_name = user.first_name
            updates.append("telegram_first_name")
        if not user.telegram_last_name and user.last_name:
            user.telegram_last_name = user.last_name
            updates.append("telegram_last_name")
        if updates:
            # Clear Django name fields so they are not confused with Telegram profile.
            user.first_name = ""
            user.last_name = ""
            updates.extend(["first_name", "last_name"])
            user.save(update_fields=updates)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0005_account_wallet_admin_ux"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="telegram_first_name",
            field=models.CharField(blank=True, default="", max_length=150),
        ),
        migrations.AddField(
            model_name="user",
            name="telegram_last_name",
            field=models.CharField(blank=True, default="", max_length=150),
        ),
        migrations.AlterField(
            model_name="user",
            name="telegram_username",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.RunPython(copy_legacy_names, migrations.RunPython.noop),
    ]
