from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0004_account_wallet_split"),
    ]

    operations = [
        migrations.AddField(
            model_name="account",
            name="phone",
            field=models.CharField(
                blank=True,
                default="",
                help_text="E.164 phone, e.g. +998…",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="account",
            name="is_authorized",
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.RemoveField(
            model_name="account",
            name="is_enabled",
        ),
        migrations.AlterField(
            model_name="account",
            name="session_path",
            field=models.CharField(blank=True, default="", editable=False, max_length=512),
        ),
        migrations.RemoveField(
            model_name="wallet",
            name="swap_execution_enabled",
        ),
        migrations.RemoveField(
            model_name="paymentcard",
            name="is_active",
        ),
    ]
