from django.db import migrations, models


def backfill_order_numbers(apps, schema_editor):
    BuyOrder = apps.get_model("core", "BuyOrder")
    n = 1
    for order in BuyOrder.objects.order_by("created_at", "id").iterator():
        BuyOrder.objects.filter(pk=order.pk).update(number=n)
        n += 1


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0009_encrypt_phone_api_id_card_number"),
    ]

    operations = [
        migrations.AddField(
            model_name="buyorder",
            name="number",
            field=models.PositiveBigIntegerField(db_index=True, editable=False, null=True),
        ),
        migrations.RunPython(backfill_order_numbers, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="buyorder",
            name="number",
            field=models.PositiveBigIntegerField(db_index=True, editable=False, unique=True),
        ),
    ]
