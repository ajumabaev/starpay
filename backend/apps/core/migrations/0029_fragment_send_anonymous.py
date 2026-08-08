# Fragment Stars/Premium anonymous send toggle (default on).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0028_per_product_buy_margins"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="fragment_send_anonymous",
            field=models.BooleanField(
                default=True,
                help_text="Hide sender on Fragment Stars/Premium purchases (show_sender=0).",
            ),
        ),
    ]
