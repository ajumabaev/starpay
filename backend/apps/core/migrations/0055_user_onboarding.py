from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0054_user_nft_admin_controls"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="onboarding_pages_visited",
            field=models.JSONField(
                blank=True,
                default=list,
                help_text="Page ids where the user finished (or skipped) the planned onboarding flow.",
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="onboarding_elements_seen",
            field=models.JSONField(
                blank=True,
                default=list,
                help_text="Global element ids the user has been introduced to.",
            ),
        ),
    ]
