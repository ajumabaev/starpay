from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0038_wallet_binance_usdt_topup"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="wallet",
            name="binance_api_key_encrypted",
        ),
        migrations.RemoveField(
            model_name="wallet",
            name="binance_api_secret_encrypted",
        ),
    ]
