from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0030_gifts_use_monitor_account"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="buy_margin_percent_nft",
            field=models.PositiveSmallIntegerField(
                default=3,
                help_text="NFT catalog markup on TonAPI listing TON→USDT cost. 3 = +3%.",
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="nft_catalog_enabled",
            field=models.BooleanField(
                default=True,
                help_text="When False, NFT list/detail API returns empty / unavailable.",
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="nft_collections",
            field=models.TextField(
                blank=True,
                default="",
                help_text=(
                    "TonAPI NFT collection addresses to browse (one per line). "
                    "Only items currently listed for sale (TON) are shown. Media uses TonAPI CDN URLs."
                ),
            ),
        ),
    ]
