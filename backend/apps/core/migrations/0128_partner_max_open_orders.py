import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0127_partner_lifecycle")]

    operations = [
        migrations.AddField(
            model_name="partner",
            name="max_open_orders",
            field=models.PositiveIntegerField(
                default=1,
                help_text="Unpaid and processing orders this partner may hold at once. Main StarPay is not limited.",
                validators=[django.core.validators.MinValueValidator(1)],
                verbose_name="Orders in progress",
            ),
        ),
    ]
