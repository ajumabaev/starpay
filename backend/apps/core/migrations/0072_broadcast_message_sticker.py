# BroadcastMessage: content_type text|sticker + sticker_file_id.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0071_broadcast_drag_order_drop_priority"),
    ]

    operations = [
        migrations.AddField(
            model_name="broadcastmessage",
            name="content_type",
            field=models.CharField(
                choices=[("text", "Text"), ("sticker", "Sticker")],
                db_index=True,
                default="text",
                help_text="Text: send body + buttons. Sticker: send only sticker_file_id (+ optional buttons).",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="broadcastmessage",
            name="sticker_file_id",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Telegram sticker file_id. Used when content type is Sticker (text is ignored).",
                max_length=256,
            ),
        ),
        migrations.AlterField(
            model_name="broadcastmessage",
            name="text",
            field=models.TextField(
                blank=True,
                default="",
                help_text="Telegram message body (max ~4096 chars). Used when content type is Text.",
            ),
        ),
    ]
