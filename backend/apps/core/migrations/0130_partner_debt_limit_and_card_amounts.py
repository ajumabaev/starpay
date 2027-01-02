from django.db import migrations, models
import django.core.validators
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0129_partner_username"),
    ]

    operations = [
        migrations.AddField(
            model_name="partner",
            name="debt_limit_uzs",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Unpaid commission at or above this amount freezes the partner until they pay. Empty disables it.",
                max_digits=18,
                null=True,
                validators=[django.core.validators.MinValueValidator(0)],
                verbose_name="Debt limit (UZS)",
            ),
        ),
        migrations.AddField(
            model_name="partner",
            name="freeze_reason",
            field=models.CharField(
                blank=True,
                default="",
                help_text="debt is lifted after payment. admin stays until staff unfreeze the partner.",
                max_length=16,
                verbose_name="Freeze reason",
            ),
        ),
        migrations.AddField(
            model_name="payment",
            name="partner_card",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="payments",
                to="core.partnercard",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="payment",
            name="payment_unique_pending_amount_uzs",
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ("card__isnull", True),
                    ("fiat_currency", "UZS"),
                    ("partner_card__isnull", True),
                    ("provider", "card_tg"),
                    ("status", "pending"),
                ),
                fields=("amount_to_pay",),
                name="payment_unique_pending_amount_uzs",
            ),
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ("fiat_currency", "UZS"),
                    ("partner_card__isnull", False),
                    ("provider", "card_tg"),
                    ("status", "pending"),
                ),
                fields=("partner_card", "amount_to_pay"),
                name="payment_unique_pending_partner_card_amount_uzs",
            ),
        ),
    ]
