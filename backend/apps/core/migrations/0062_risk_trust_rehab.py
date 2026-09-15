# Generated manually for multi-dimensional risk trust fields.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0061_fingerprint_risk_hold"),
    ]

    operations = [
        migrations.AddField(
            model_name="userriskprofile",
            name="successful_money_settles",
            field=models.PositiveIntegerField(
                default=0,
                help_text="Count of successful buy/topup/withdraw/subscription/NFT settles.",
            ),
        ),
        migrations.AddField(
            model_name="userriskprofile",
            name="rehab_required",
            field=models.BooleanField(
                default=False,
                help_text="Elevated scrutiny after risk hold; cleared after successful settles.",
            ),
        ),
    ]
