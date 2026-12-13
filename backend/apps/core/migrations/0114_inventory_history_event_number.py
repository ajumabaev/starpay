from django.db import migrations, models


def backfill_inventory_history_event_numbers(apps, schema_editor):
    UserNftEvent = apps.get_model("core", "UserNftEvent")
    UserGiftEvent = apps.get_model("core", "UserGiftEvent")
    UserPremiumEvent = apps.get_model("core", "UserPremiumEvent")

    rows: list[tuple[str, object, object]] = []
    for event in UserNftEvent.objects.all().only("id", "created_at").iterator():
        rows.append(("nft", event.id, event.created_at))
    for event in UserGiftEvent.objects.all().only("id", "created_at").iterator():
        rows.append(("gift", event.id, event.created_at))
    for event in UserPremiumEvent.objects.all().only("id", "created_at").iterator():
        rows.append(("premium", event.id, event.created_at))

    rows.sort(key=lambda row: (row[2], str(row[1])))
    number = 1
    for kind, pk, _ in rows:
        if kind == "nft":
            UserNftEvent.objects.filter(pk=pk).update(number=number)
        elif kind == "gift":
            UserGiftEvent.objects.filter(pk=pk).update(number=number)
        else:
            UserPremiumEvent.objects.filter(pk=pk).update(number=number)
        number += 1


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0113_alter_prizeslotconfig_options"),
    ]

    operations = [
        migrations.AddField(
            model_name="usernftevent",
            name="number",
            field=models.PositiveBigIntegerField(db_index=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name="usergiftevent",
            name="number",
            field=models.PositiveBigIntegerField(db_index=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name="userpremiumevent",
            name="number",
            field=models.PositiveBigIntegerField(db_index=True, editable=False, null=True),
        ),
        migrations.RunPython(backfill_inventory_history_event_numbers, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="usernftevent",
            name="number",
            field=models.PositiveBigIntegerField(db_index=True, editable=False, unique=True),
        ),
        migrations.AlterField(
            model_name="usergiftevent",
            name="number",
            field=models.PositiveBigIntegerField(db_index=True, editable=False, unique=True),
        ),
        migrations.AlterField(
            model_name="userpremiumevent",
            name="number",
            field=models.PositiveBigIntegerField(db_index=True, editable=False, unique=True),
        ),
    ]