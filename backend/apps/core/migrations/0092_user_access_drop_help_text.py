# Drop help_text on user access / freeze flags (admin labels only).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0091_user_activity_field_labels"),
    ]

    operations = [
        migrations.AlterField(
            model_name="user",
            name="is_blocked",
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name="user",
            name="money_ops_frozen",
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name="user",
            name="reward_balance_frozen",
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name="user",
            name="nft_inventory_frozen",
            field=models.BooleanField(default=False),
        ),
    ]
