# Payment method admin toggles + optional encrypted provider credentials.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0023_payment_multi_providers"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="pay_click_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="pay_payme_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="pay_whop_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="pay_prime_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="inpay_merchant_id",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="inpay_merchant_token_encrypted",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="inpay_webhook_secret_encrypted",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="whop_company_id",
            field=models.CharField(blank=True, default="", max_length=128),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="whop_api_key_encrypted",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="whop_webhook_secret_encrypted",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="prime_project_id",
            field=models.CharField(blank=True, default="", max_length=128),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="prime_secret1_encrypted",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="prime_secret2_encrypted",
            field=models.TextField(blank=True, default=""),
        ),
    ]
