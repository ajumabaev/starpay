from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0011_buyorder_failure_code"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "pending"), ("provider", "card_tg"), ("fiat_currency", "UZS")),
                fields=("amount_to_pay",),
                name="payment_unique_pending_amount_uzs",
            ),
        ),
        migrations.AlterField(
            model_name="payment",
            name="payment_id",
            field=models.PositiveSmallIntegerField(
                blank=True,
                db_index=True,
                help_text="UZS suffix 0–99 among open payments (0 = base amount; bumped only on clash).",
                null=True,
            ),
        ),
    ]
