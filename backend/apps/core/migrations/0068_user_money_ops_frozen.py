# Generated manually: User.money_ops_frozen soft account freeze (browse OK).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0067_riskassessment_immutable_context"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="money_ops_frozen",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Soft freeze: user can browse Mini App, but all money ops are blocked "
                    "(buy Stars/Premium/gifts/NFT, top-up, withdraw, subscription, NFT withdraw). "
                    "Does not show the blocked splash screen."
                ),
            ),
        ),
    ]
