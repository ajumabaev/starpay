from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0066_actionsnapshot_session_id"),
    ]

    operations = [
        migrations.AddField(
            model_name="riskassessment",
            name="reason_codes",
            field=models.JSONField(
                blank=True,
                default=list,
                help_text="Immutable machine reason codes at decision time (e.g. LIMIT_HARD, NEW_DEVICE).",
            ),
        ),
        migrations.AddField(
            model_name="riskassessment",
            name="context_snapshot",
            field=models.JSONField(
                blank=True,
                default=dict,
                help_text="Immutable layered context: device/network/payment/account/velocity/tx/relationship.",
            ),
        ),
        migrations.AddField(
            model_name="riskassessment",
            name="engine_version",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
        migrations.AddField(
            model_name="riskassessment",
            name="policy_version",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="riskassessment",
            name="limit_stage",
            field=models.CharField(blank=True, default="", max_length=16),
        ),
        migrations.AddField(
            model_name="riskassessment",
            name="arm_account_hold",
            field=models.BooleanField(default=False),
        ),
    ]
