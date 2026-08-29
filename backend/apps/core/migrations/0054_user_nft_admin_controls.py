from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0053_appconfig_nft_sale_fee"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="nft_inventory_frozen",
            field=models.BooleanField(
                default=False,
                help_text="When True, user cannot list/unlist/withdraw NFTs or buy from inventory.",
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="reward_balance_frozen",
            field=models.BooleanField(
                default=False,
                help_text="When True, Stars debits (buy, withdraw, NFT fees) are blocked.",
            ),
        ),
        migrations.AddField(
            model_name="usernft",
            name="is_frozen",
            field=models.BooleanField(
                default=False,
                help_text="When True, owner cannot list/withdraw; hidden from marketplace.",
            ),
        ),
    ]
