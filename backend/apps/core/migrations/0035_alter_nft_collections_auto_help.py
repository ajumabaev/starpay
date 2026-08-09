# Generated manually for nft_collections help_text update.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0034_alter_appconfigsingleton_nft_collections"),
    ]

    operations = [
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="nft_collections",
            field=models.TextField(
                blank=True,
                default="",
                help_text=(
                    "Optional manual allowlist of Telegram collectible base gift type IDs "
                    "(one long integer per line). Leave empty to use automatic discovery "
                    "from Telegram (GetStarGifts availability_resale). Not TON addresses."
                ),
            ),
        ),
    ]
