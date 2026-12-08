from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0100_promo_codes"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="theme_mode",
            field=models.CharField(
                choices=[
                    ("system", "System"),
                    ("light", "Light"),
                    ("dark", "Dark"),
                ],
                default="system",
                max_length=8,
            ),
        ),
    ]