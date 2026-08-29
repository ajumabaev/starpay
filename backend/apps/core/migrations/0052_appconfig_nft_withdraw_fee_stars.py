from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0051_appconfig_nft_list_price_bounds"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="nft_withdraw_fee_stars",
            field=models.PositiveIntegerField(
                default=25,
                help_text="Stars fee debited from the owner when withdrawing an NFT to Telegram.",
            ),
        ),
    ]
