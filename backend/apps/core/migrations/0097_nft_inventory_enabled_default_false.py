# NFT inventory marketplace stays off by default (admin section hidden).

from django.db import migrations, models


def disable_nft_inventory(apps, schema_editor):
    AppConfigSingleton = apps.get_model("core", "AppConfigSingleton")
    AppConfigSingleton.objects.filter(nft_inventory_enabled=True).update(
        nft_inventory_enabled=False
    )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0096_drop_referral_percent_help_text"),
    ]

    operations = [
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="nft_inventory_enabled",
            field=models.BooleanField(
                default=False,
                help_text="Enable user NFT inventory + marketplace (custody account required).",
            ),
        ),
        migrations.RunPython(disable_nft_inventory, migrations.RunPython.noop),
    ]
