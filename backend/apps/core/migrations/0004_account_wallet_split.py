from django.db import migrations, models


def forwards_split_config(apps, schema_editor):
    AppConfig = apps.get_model("core", "AppConfigSingleton")
    Account = apps.get_model("core", "Account")
    Wallet = apps.get_model("core", "Wallet")

    cfg = AppConfig.objects.order_by("id").first()
    if cfg is None:
        return

    if not Account.objects.exists():
        Account.objects.create(
            is_enabled=bool(getattr(cfg, "humo_monitor_enabled", False)),
            api_id=getattr(cfg, "humo_monitor_api_id", "") or "",
            api_hash_encrypted=getattr(cfg, "humo_monitor_api_hash_encrypted", "") or "",
            session_path=getattr(cfg, "humo_monitor_session_path", "") or "",
        )

    if not Wallet.objects.exists():
        Wallet.objects.create(
            address=getattr(cfg, "treasury_address", "") or "",
            mnemonic_encrypted=getattr(cfg, "treasury_mnemonic_encrypted", "") or "",
            swap_execution_enabled=bool(getattr(cfg, "swap_execution_enabled", False)),
        )


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0003_remove_sort_order"),
    ]

    operations = [
        migrations.CreateModel(
            name="Account",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "is_enabled",
                    models.BooleanField(
                        default=False,
                        help_text="When ON and credentials are set, the HUMO monitor can run.",
                    ),
                ),
                ("api_id", models.CharField(blank=True, default="", max_length=32)),
                ("api_hash_encrypted", models.TextField(blank=True, default="")),
                (
                    "session_path",
                    models.CharField(
                        blank=True,
                        default="",
                        help_text="Telethon session file path inside the monitor container.",
                        max_length=512,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Account",
                "verbose_name_plural": "Account",
            },
        ),
        migrations.CreateModel(
            name="Wallet",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("address", models.CharField(blank=True, default="", max_length=128)),
                ("mnemonic_encrypted", models.TextField(blank=True, default="")),
                (
                    "swap_execution_enabled",
                    models.BooleanField(
                        default=False,
                        help_text="When ON and mnemonic set, fulfill swaps on-chain via STON.fi. Otherwise dry-run.",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Wallet",
                "verbose_name_plural": "Wallet",
            },
        ),
        migrations.RunPython(forwards_split_config, noop_reverse),
        migrations.RemoveField(model_name="appconfigsingleton", name="card_payment_enabled"),
        migrations.RemoveField(model_name="appconfigsingleton", name="humo_monitor_api_hash_encrypted"),
        migrations.RemoveField(model_name="appconfigsingleton", name="humo_monitor_api_id"),
        migrations.RemoveField(model_name="appconfigsingleton", name="humo_monitor_enabled"),
        migrations.RemoveField(model_name="appconfigsingleton", name="humo_monitor_session_path"),
        migrations.RemoveField(model_name="appconfigsingleton", name="payment_mock_enabled"),
        migrations.RemoveField(model_name="appconfigsingleton", name="payment_ttl_seconds"),
        migrations.RemoveField(model_name="appconfigsingleton", name="swap_execution_enabled"),
        migrations.RemoveField(model_name="appconfigsingleton", name="treasury_address"),
        migrations.RemoveField(model_name="appconfigsingleton", name="treasury_mnemonic_encrypted"),
        migrations.AlterModelOptions(
            name="paymentcard",
            options={
                "ordering": ["id"],
                "verbose_name": "Payment card",
                "verbose_name_plural": "Payment card",
            },
        ),
    ]
