from django.db import migrations


def keep_single_payment_card(apps, schema_editor):
    PaymentCard = apps.get_model("core", "PaymentCard")
    keep_id = PaymentCard.objects.order_by("id").values_list("id", flat=True).first()
    if keep_id is None:
        return
    PaymentCard.objects.exclude(id=keep_id).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0002_paymentcard_paymentevent_and_more"),
    ]

    operations = [
        migrations.RunPython(keep_single_payment_card, migrations.RunPython.noop),
        migrations.AlterModelOptions(
            name="asset",
            options={"ordering": ["symbol"]},
        ),
        migrations.AlterModelOptions(
            name="paymentcard",
            options={
                "ordering": ["id"],
                "verbose_name": "Payment card",
                "verbose_name_plural": "Payment card",
            },
        ),
        migrations.RemoveField(
            model_name="asset",
            name="sort_order",
        ),
        migrations.RemoveField(
            model_name="paymentcard",
            name="sort_order",
        ),
    ]
