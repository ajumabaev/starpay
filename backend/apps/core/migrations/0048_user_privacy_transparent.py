from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0047_rename_core_collec_is_list_base_gid_idx_core_collec_is_list_5f20d9_idx_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="privacy_transparent",
            field=models.BooleanField(default=True),
        ),
    ]
