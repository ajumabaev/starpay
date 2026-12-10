from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0110_rename_core_prizeaward_status_created_idx_core_prizea_status_734131_idx_and_more"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="giveaway",
            name="title",
        ),
    ]