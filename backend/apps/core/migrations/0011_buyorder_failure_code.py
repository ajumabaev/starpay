from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0010_buyorder_number"),
    ]

    operations = [
        migrations.AddField(
            model_name="buyorder",
            name="failure_code",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
    ]
