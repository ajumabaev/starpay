from django.db import migrations, models


def split_holder_name(apps, schema_editor):
    PaymentCard = apps.get_model("core", "PaymentCard")
    for card in PaymentCard.objects.all():
        raw = (getattr(card, "holder_name", "") or "").strip()
        if not raw:
            continue
        parts = raw.split(None, 1)
        card.first_name = parts[0][:64]
        card.last_name = (parts[1] if len(parts) > 1 else "")[:64]
        card.save(update_fields=["first_name", "last_name"])


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0007_buy_margin_percent_points"),
    ]

    operations = [
        migrations.AddField(
            model_name="paymentcard",
            name="first_name",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="paymentcard",
            name="last_name",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.RunPython(split_holder_name, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="paymentcard",
            name="holder_name",
        ),
    ]
