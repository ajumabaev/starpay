# Generated manually for CollectibleGiftListing browse indexes.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0036_nft_db_catalog_pool"),
    ]

    operations = [
        migrations.AddIndex(
            model_name="collectiblegiftlisting",
            index=models.Index(
                fields=["is_listed", "base_gift_id", "stars_price"],
                name="core_collec_is_list_base_gid_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="collectiblegiftlisting",
            index=models.Index(
                fields=["is_listed", "model"],
                name="core_collec_is_list_model_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="collectiblegiftlisting",
            index=models.Index(
                fields=["is_listed", "backdrop"],
                name="core_collec_is_list_backdr_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="collectiblegiftlisting",
            index=models.Index(
                fields=["is_listed", "symbol"],
                name="core_collec_is_list_symbol_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="collectiblegiftlisting",
            index=models.Index(
                fields=["is_listed", "collection_name"],
                name="core_collec_is_list_coll_nm_idx",
            ),
        ),
    ]
