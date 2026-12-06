# Drop help_text on referral percent settings (admin labels only).

from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0095_drop_rewards_help_text"),
    ]

    operations = [
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="referral_referrer_percent",
            field=models.DecimalField(decimal_places=2, default=Decimal("5"), max_digits=5),
        ),
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="referral_invitee_percent_1",
            field=models.DecimalField(decimal_places=2, default=Decimal("1"), max_digits=5),
        ),
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="referral_invitee_percent_2",
            field=models.DecimalField(decimal_places=2, default=Decimal("2"), max_digits=5),
        ),
        migrations.AlterField(
            model_name="appconfigsingleton",
            name="referral_invitee_percent_3",
            field=models.DecimalField(decimal_places=2, default=Decimal("3"), max_digits=5),
        ),
    ]
