"""Encrypt Account phone/api_id and PaymentCard number at rest (Fernet)."""

from django.db import migrations, models


def encrypt_account_fields(apps, schema_editor):
    from apps.core.crypto import encrypt_text

    Account = apps.get_model("core", "Account")
    for row in Account.objects.all():
        phone = (row.phone_encrypted or "").strip()
        api_id = (row.api_id_encrypted or "").strip()
        updates = []
        # Values were renamed from plaintext columns — encrypt if not already Fernet-looking.
        if phone and not phone.startswith("gAAAA"):
            row.phone_encrypted = encrypt_text(phone)
            updates.append("phone_encrypted")
        if api_id and not api_id.startswith("gAAAA"):
            row.api_id_encrypted = encrypt_text(api_id)
            updates.append("api_id_encrypted")
        if updates:
            row.save(update_fields=updates)


def encrypt_card_numbers(apps, schema_editor):
    from apps.core.crypto import encrypt_text

    PaymentCard = apps.get_model("core", "PaymentCard")
    for row in PaymentCard.objects.all():
        number = (row.number_encrypted or "").strip()
        if number and not number.startswith("gAAAA"):
            row.number_encrypted = encrypt_text(number)
            row.save(update_fields=["number_encrypted"])


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0008_paymentcard_first_last_name"),
    ]

    operations = [
        migrations.RenameField(
            model_name="account",
            old_name="phone",
            new_name="phone_encrypted",
        ),
        migrations.RenameField(
            model_name="account",
            old_name="api_id",
            new_name="api_id_encrypted",
        ),
        migrations.AlterField(
            model_name="account",
            name="phone_encrypted",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AlterField(
            model_name="account",
            name="api_id_encrypted",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.RenameField(
            model_name="paymentcard",
            old_name="number",
            new_name="number_encrypted",
        ),
        migrations.AlterField(
            model_name="paymentcard",
            name="number_encrypted",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.RunPython(encrypt_account_fields, migrations.RunPython.noop),
        migrations.RunPython(encrypt_card_numbers, migrations.RunPython.noop),
    ]
