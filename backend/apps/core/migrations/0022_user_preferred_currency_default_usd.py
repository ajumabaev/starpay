# Generated manually for preferred_currency default USD.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0021_growth_features"),
    ]

    operations = [
        migrations.AlterField(
            model_name="user",
            name="preferred_currency",
            field=models.CharField(default="USD", max_length=3),
        ),
    ]
