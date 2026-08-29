from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0050_appconfig_nft_deposit_gift_guide_images"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="nft_list_max_stars",
            field=models.PositiveIntegerField(
                default=1000000,
                help_text="Maximum Stars price when listing an NFT for sale.",
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="nft_list_min_stars",
            field=models.PositiveIntegerField(
                default=1,
                help_text="Minimum Stars price when listing an NFT for sale.",
            ),
        ),
    ]
