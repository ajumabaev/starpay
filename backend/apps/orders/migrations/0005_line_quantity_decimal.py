from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('orders', '0004_line_data_alter_line_recipient_address_and_more'),
    ]

    operations = [
        migrations.AlterField(
            model_name='line',
            name='quantity',
            field=models.DecimalField(
                max_digits=20,
                decimal_places=9,
                verbose_name='Quantity',
            ),
        ),
    ]
