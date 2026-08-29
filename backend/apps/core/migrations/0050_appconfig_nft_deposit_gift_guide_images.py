from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0049_user_privacy_show_channel"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="nft_deposit_gift_guide_images",
            field=models.JSONField(
                blank=True,
                default=list,
                help_text=(
                    "Up to 4 image URLs for the gift-deposit guide carousel in the Mini App "
                    "(1:1, scroll-x). Empty slots fall back to built-in placeholders."
                ),
            ),
        ),
    ]
