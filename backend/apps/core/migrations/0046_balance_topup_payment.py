from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0045_nft_stars_privacy_events"),
    ]

    operations = [
        migrations.AlterField(
            model_name="cryptooperation",
            name="op_type",
            field=models.CharField(
                choices=[
                    ("reward_withdraw", "Reward withdraw"),
                    ("balance_topup", "Balance top-up"),
                ],
                db_index=True,
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="payment",
            name="crypto_operation",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="payments",
                to="core.cryptooperation",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="payment",
            name="payment_exactly_one_target",
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.CheckConstraint(
                check=(
                    models.Q(
                        ("crypto_operation__isnull", True),
                        ("order__isnull", False),
                        ("subscription_order__isnull", True),
                    )
                    | models.Q(
                        ("crypto_operation__isnull", True),
                        ("order__isnull", True),
                        ("subscription_order__isnull", False),
                    )
                    | models.Q(
                        ("crypto_operation__isnull", False),
                        ("order__isnull", True),
                        ("subscription_order__isnull", True),
                    )
                ),
                name="payment_exactly_one_target",
            ),
        ),
    ]
