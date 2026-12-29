from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0120_premium_1m_and_payment_brand"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="pwa_installed_at",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
        migrations.AddField(
            model_name="user",
            name="pwa_install_source",
            field=models.CharField(blank=True, db_index=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="user",
            name="pwa_install_platform",
            field=models.CharField(blank=True, db_index=True, default="", max_length=16),
        ),
    ]
