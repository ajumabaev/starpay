# User profile photos (Telegram userpic revision + stored file).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0098_wallet_binance_topup_defaults"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="telegram_photo_revision",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Fingerprint of the current Telegram userpic (empty = none).",
                max_length=128,
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="profile_photo",
            field=models.FileField(
                blank=True,
                max_length=512,
                null=True,
                upload_to="users/avatars/",
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="profile_photo_updated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]