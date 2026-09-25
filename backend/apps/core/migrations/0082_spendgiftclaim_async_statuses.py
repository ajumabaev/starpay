# SpendGiftClaim: submitting/cancelled + partial unique for active daily slot.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0081_spendgiftclaim_number"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="spendgiftclaim",
            name="core_spendgiftclaim_user_tier_day",
        ),
        migrations.AlterField(
            model_name="spendgiftclaim",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pending"),
                    ("submitting", "Submitting"),
                    ("completed", "Completed"),
                    ("failed", "Failed"),
                    ("cancelled", "Cancelled"),
                ],
                db_index=True,
                default="pending",
                max_length=16,
            ),
        ),
        migrations.AddConstraint(
            model_name="spendgiftclaim",
            constraint=models.UniqueConstraint(
                condition=models.Q(status__in=["pending", "submitting", "completed"]),
                fields=("user", "tier", "claim_date"),
                name="core_spendgiftclaim_active_day",
            ),
        ),
    ]
