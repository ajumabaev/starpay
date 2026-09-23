# Remove campaign priority; enable Unfold drag-sort on message/button position.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0070_broadcast_message_buttons"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="broadcastcampaignmessage",
            name="bcast_campaign_position_uniq",
        ),
        migrations.RemoveIndex(
            model_name="broadcastmessagebutton",
            name="bcast_msg_btn_pos_idx",
        ),
        migrations.RemoveField(
            model_name="broadcastcampaign",
            name="priority",
        ),
        migrations.AlterField(
            model_name="broadcastcampaignmessage",
            name="position",
            field=models.PositiveIntegerField(db_index=True, default=0),
        ),
        migrations.AlterField(
            model_name="broadcastmessagebutton",
            name="position",
            field=models.PositiveIntegerField(db_index=True, default=0),
        ),
        migrations.AlterModelOptions(
            name="broadcastcampaign",
            options={"ordering": ["id"]},
        ),
    ]
