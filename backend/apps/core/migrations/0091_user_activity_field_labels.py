# Drop verbose help_text on user activity fields (labels only in admin).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0090_prize_slot_premium"),
    ]

    operations = [
        migrations.AlterField(
            model_name="user",
            name="bot_blocked",
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name="user",
            name="last_bot_interaction_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="user",
            name="last_miniapp_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
