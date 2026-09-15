from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0065_personal_limit_adjusters"),
    ]

    operations = [
        migrations.AddField(
            model_name="actionsnapshot",
            name="session_id",
            field=models.CharField(blank=True, db_index=True, default="", max_length=64),
        ),
    ]
