# Localized broadcast message texts + preset buttons.

from django.db import migrations, models


def forwards_copy_text(apps, schema_editor):
    BroadcastMessage = apps.get_model("core", "BroadcastMessage")
    for row in BroadcastMessage.objects.all().iterator():
        old = (getattr(row, "text", None) or "").strip()
        if old and not (row.text_en or "").strip():
            row.text_en = old
            row.save(update_fields=["text_en"])


def forwards_migrate_buttons(apps, schema_editor):
    BroadcastMessageButton = apps.get_model("core", "BroadcastMessageButton")
    for row in BroadcastMessageButton.objects.all().iterator():
        old_text = (getattr(row, "text", None) or "").strip()
        if old_text and not (row.label_en or "").strip():
            row.label_en = old_text[:64]
        row.preset = "open_starpay"
        row.save(update_fields=["label_en", "preset"])


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0072_broadcast_message_sticker"),
    ]

    operations = [
        migrations.AddField(
            model_name="broadcastmessage",
            name="text_en",
            field=models.TextField(
                blank=True,
                default="",
                help_text="English body (required for text messages).",
            ),
        ),
        migrations.AddField(
            model_name="broadcastmessage",
            name="text_ru",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="broadcastmessage",
            name="text_uz",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="broadcastmessagebutton",
            name="preset",
            field=models.CharField(
                choices=[("open_starpay", "Open StarPay")],
                default="open_starpay",
                help_text="Built-in button. Empty labels use bot defaults per locale.",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="broadcastmessagebutton",
            name="label_en",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="broadcastmessagebutton",
            name="label_ru",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="broadcastmessagebutton",
            name="label_uz",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.RunPython(forwards_copy_text, migrations.RunPython.noop),
        migrations.RunPython(forwards_migrate_buttons, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="broadcastmessage",
            name="text",
        ),
        migrations.RemoveField(
            model_name="broadcastmessagebutton",
            name="text",
        ),
        migrations.RemoveField(
            model_name="broadcastmessagebutton",
            name="url",
        ),
        migrations.RemoveField(
            model_name="broadcastmessagebutton",
            name="kind",
        ),
        migrations.AlterField(
            model_name="broadcastmessage",
            name="content_type",
            field=models.CharField(
                choices=[("text", "Text"), ("sticker", "Sticker")],
                db_index=True,
                default="text",
                help_text="Text: localized body + buttons. Sticker: sticker_file_id only (+ optional buttons).",
                max_length=16,
            ),
        ),
    ]
