from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0128_partner_max_open_orders"),
    ]

    operations = [
        migrations.AlterField(
            model_name="partner",
            name="username",
            field=models.CharField(blank=True, default="", max_length=32, verbose_name="Username"),
        ),
    ]
