# Giveaway ticket accrual: AppConfig threshold + per-user balance/ledger.

from decimal import Decimal

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0088_user_acquisition_source"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="giveaway_tickets_enabled",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "When True, completed BuyOrders accrue giveaway tickets toward the "
                    "spend threshold (UZS)."
                ),
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="giveaway_ticket_spend_uzs",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("5000.00"),
                help_text="UZS spend required for 1 giveaway ticket. Default 5000.",
                max_digits=18,
            ),
        ),
        migrations.CreateModel(
            name="GiveawayTicketBalance",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("available", models.PositiveIntegerField(default=0)),
                ("lifetime_earned", models.PositiveIntegerField(default=0)),
                (
                    "spend_remainder_uzs",
                    models.DecimalField(
                        decimal_places=2,
                        default=Decimal("0.00"),
                        help_text="UZS spend carried toward the next ticket (below threshold).",
                        max_digits=18,
                    ),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="giveaway_ticket_balance",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Giveaway ticket balance",
                "verbose_name_plural": "Giveaway ticket balances",
            },
        ),
        migrations.CreateModel(
            name="GiveawayTicketLedgerEntry",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("tickets", models.PositiveIntegerField(default=0)),
                (
                    "spend_uzs",
                    models.DecimalField(
                        decimal_places=2, default=Decimal("0.00"), max_digits=18
                    ),
                ),
                (
                    "remainder_before_uzs",
                    models.DecimalField(
                        decimal_places=2, default=Decimal("0.00"), max_digits=18
                    ),
                ),
                (
                    "remainder_after_uzs",
                    models.DecimalField(
                        decimal_places=2, default=Decimal("0.00"), max_digits=18
                    ),
                ),
                (
                    "threshold_uzs",
                    models.DecimalField(
                        decimal_places=2, default=Decimal("0.00"), max_digits=18
                    ),
                ),
                ("idempotency_key", models.CharField(max_length=128, unique=True)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "order",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="giveaway_ticket_ledger_entries",
                        to="core.buyorder",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="giveaway_ticket_ledger_entries",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Giveaway ticket ledger entry",
                "verbose_name_plural": "Giveaway ticket ledger entries",
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="giveawayticketledgerentry",
            index=models.Index(
                fields=["user", "created_at"], name="gwt_ledger_user_created_idx"
            ),
        ),
    ]
