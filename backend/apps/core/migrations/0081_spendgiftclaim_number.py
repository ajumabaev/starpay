# Generated manually for SpendGiftClaim.number (public integer id like BuyOrder).

from django.db import migrations, models


def backfill_numbers(apps, schema_editor):
    Claim = apps.get_model("core", "SpendGiftClaim")
    n = 0
    for row in Claim.objects.order_by("created_at", "pk").iterator():
        n += 1
        row.number = n
        row.save(update_fields=["number"])


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0080_spend_gift_rewards"),
    ]

    operations = [
        migrations.AddField(
            model_name="spendgiftclaim",
            name="number",
            field=models.PositiveBigIntegerField(db_index=True, editable=False, null=True),
        ),
        migrations.RunPython(backfill_numbers, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="spendgiftclaim",
            name="number",
            field=models.PositiveBigIntegerField(db_index=True, editable=False, unique=True),
        ),
    ]
