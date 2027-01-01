from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0126_partner_settlements")]

    operations = [
        migrations.AddField("buyorder", "provider_snapshot", models.JSONField(blank=True, default=dict, editable=False)),
        migrations.AddField("partner", "name", models.CharField(blank=True, default="", max_length=128, verbose_name="Partner name")),
        migrations.AddField("partner", "username", models.CharField(blank=True, default="", max_length=16, verbose_name="Login (phone)")),
        migrations.AddField("partner", "is_blocked", models.BooleanField(default=False, verbose_name="Blocked")),
        migrations.AddField("partner", "is_frozen", models.BooleanField(default=False, verbose_name="Frozen (read-only)")),
        migrations.AddField("partner", "deleted_at", models.DateTimeField(blank=True, null=True, verbose_name="Deleted at")),
    ]
