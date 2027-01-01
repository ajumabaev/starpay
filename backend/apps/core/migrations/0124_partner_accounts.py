from django.db import migrations, models
import django.db.models.deletion


def _pk():
    return ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID"))


def _partner(related_name):
    return (
        "partner",
        models.ForeignKey(
            on_delete=django.db.models.deletion.CASCADE, related_name=related_name, to="core.partner"
        ),
    )


class Migration(migrations.Migration):

    dependencies = [("core", "0123_usersubscription_snapshot")]

    operations = [
        migrations.CreateModel(
            name="Partner",
            fields=[
                _pk(),
                ("external_id", models.CharField(max_length=64, unique=True, verbose_name="Partner ID")),
                ("notify_telegram", models.CharField(blank=True, default="", max_length=64, verbose_name="Notification username")),
                ("notify_telegram_id", models.BigIntegerField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ["id"], "verbose_name": "Partner", "verbose_name_plural": "Partners"},
        ),
        migrations.CreateModel(
            name="PartnerCard",
            fields=[
                _pk(),
                ("brand", models.CharField(choices=[("humo", "HUMO"), ("uzcard", "Uzcard")], default="humo", max_length=16)),
                ("number_encrypted", models.TextField(blank=True, default="")),
                ("first_name", models.CharField(blank=True, default="", max_length=64)),
                ("last_name", models.CharField(blank=True, default="", max_length=64)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                _partner("cards"),
            ],
            options={"ordering": ["id"], "verbose_name": "Partner card", "verbose_name_plural": "Partner cards"},
        ),
        migrations.CreateModel(
            name="PartnerWallet",
            fields=[
                _pk(),
                ("version", models.CharField(default="V5R1", max_length=16)),
                ("address", models.CharField(max_length=128)),
                ("mnemonic_encrypted", models.TextField(blank=True, default="")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                _partner("wallets"),
            ],
            options={"ordering": ["id"], "verbose_name": "Partner wallet", "verbose_name_plural": "Partner wallets"},
        ),
        migrations.CreateModel(
            name="PartnerTelegramAccount",
            fields=[
                _pk(),
                ("phone_encrypted", models.TextField(blank=True, default="")),
                ("roles", models.JSONField(blank=True, default=list)),
                ("is_authorized", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                _partner("telegram_accounts"),
            ],
            options={
                "ordering": ["id"],
                "verbose_name": "Partner Telegram account",
                "verbose_name_plural": "Partner Telegram accounts",
            },
        ),
        migrations.AddConstraint(
            model_name="partnerwallet",
            constraint=models.UniqueConstraint(fields=("partner", "address"), name="partnerwallet_unique_address"),
        ),
    ]
