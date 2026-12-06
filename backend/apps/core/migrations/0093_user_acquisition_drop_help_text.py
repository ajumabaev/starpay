# Drop help_text on acquisition_source fields (admin labels only).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0092_user_access_drop_help_text"),
    ]

    operations = [
        migrations.AlterField(
            model_name="user",
            name="acquisition_source",
            field=models.CharField(blank=True, db_index=True, default="", max_length=64),
        ),
        migrations.AlterField(
            model_name="user",
            name="acquisition_source_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
