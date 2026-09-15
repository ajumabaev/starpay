# Generated manually: personal limit bonus/penalty fields.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0064_uzb_risk_hold_default"),
    ]

    operations = [
        migrations.AddField(
            model_name="userriskprofile",
            name="limit_bonus_bp",
            field=models.PositiveIntegerField(
                default=10000,
                help_text="Personal limit growth factor in basis points (10000=1.0). Grows on clean settles.",
            ),
        ),
        migrations.AddField(
            model_name="userriskprofile",
            name="limit_penalty_bp",
            field=models.PositiveIntegerField(
                default=10000,
                help_text="Personal limit shrink factor in basis points (10000=1.0). Shrinks on hard/emergency.",
            ),
        ),
        migrations.AddField(
            model_name="userriskprofile",
            name="last_limit_adjust_on",
            field=models.DateField(
                blank=True,
                help_text="Local date of last personal limit bonus/penalty adjust.",
                null=True,
            ),
        ),
    ]
