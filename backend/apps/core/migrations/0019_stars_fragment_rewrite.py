# Generated manually for Stars / Fragment rewrite (clean DB expected).

import django.db.models.deletion
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0018_account_monitor_enabled"),
    ]

    operations = [
        migrations.CreateModel(
            name="StarsPackage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("quantity", models.PositiveIntegerField(unique=True)),
                ("sort_order", models.PositiveSmallIntegerField(db_index=True, default=0)),
                ("is_enabled", models.BooleanField(db_index=True, default=True)),
                (
                    "is_default",
                    models.BooleanField(
                        default=False,
                        help_text="Exactly one enabled package should be default (auto-selected on home).",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Stars package",
                "verbose_name_plural": "Stars packages",
                "ordering": ["sort_order", "quantity"],
            },
        ),
        migrations.AddField(
            model_name="wallet",
            name="fragment_cookies_encrypted",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="wallet",
            name="fragment_phone",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
        migrations.AddField(
            model_name="wallet",
            name="fragment_authenticated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="wallet",
            name="wallet_version",
            field=models.CharField(blank=True, default="V5R1", max_length=16),
        ),
        migrations.AddField(
            model_name="buyorder",
            name="recipient",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AlterField(
            model_name="buyorder",
            name="destination_address",
            field=models.CharField(blank=True, default="", max_length=128),
        ),
        migrations.AlterField(
            model_name="buyorder",
            name="status",
            field=models.CharField(
                choices=[
                    ("quote", "Quote"),
                    ("pending_payment", "Pending payment"),
                    ("paid", "Paid"),
                    ("fulfilling", "Fulfilling"),
                    ("swapping", "Swapping"),
                    ("sending", "Sending"),
                    ("completed", "Completed"),
                    ("failed", "Failed"),
                    ("cancelled", "Cancelled"),
                    ("expired", "Expired"),
                ],
                db_index=True,
                default="pending_payment",
                max_length=24,
            ),
        ),
        migrations.AlterField(
            model_name="buyorder",
            name="amount_usdt_cost",
            field=models.DecimalField(
                decimal_places=18,
                help_text="USDT cost on Fragment (pre-margin) for this Stars quantity.",
                max_digits=28,
            ),
        ),
        migrations.AlterField(
            model_name="asset",
            name="chain",
            field=models.CharField(default="telegram", max_length=32),
        ),
        migrations.AlterField(
            model_name="asset",
            name="decimals",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AlterField(
            model_name="asset",
            name="min_buy_amount",
            field=models.DecimalField(decimal_places=18, default=Decimal("50"), max_digits=28),
        ),
        migrations.AlterField(
            model_name="asset",
            name="max_buy_amount",
            field=models.DecimalField(decimal_places=18, default=Decimal("3000"), max_digits=28),
        ),
    ]
