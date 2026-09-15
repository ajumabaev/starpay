# Generated manually: rehab_until_settles + backfill successful_money_settles.

from django.db import migrations, models
from django.db.models import Count, Q


def backfill_successful_settles(apps, schema_editor):
    User = apps.get_model("core", "User")
    UserRiskProfile = apps.get_model("core", "UserRiskProfile")
    BuyOrder = apps.get_model("core", "BuyOrder")
    CryptoOperation = apps.get_model("core", "CryptoOperation")
    UserSubscription = apps.get_model("core", "UserSubscription")

    # Prefetch counts per user.
    buy_counts = {
        row["user_id"]: row["c"]
        for row in BuyOrder.objects.filter(status="completed")
        .values("user_id")
        .annotate(c=Count("id"))
    }
    topup_counts = {
        row["user_id"]: row["c"]
        for row in CryptoOperation.objects.filter(
            op_type="balance_topup", status="completed"
        )
        .values("user_id")
        .annotate(c=Count("id"))
    }
    withdraw_counts = {
        row["user_id"]: row["c"]
        for row in CryptoOperation.objects.filter(
            op_type="reward_withdraw", status="completed"
        )
        .values("user_id")
        .annotate(c=Count("id"))
    }
    sub_counts = {
        row["user_id"]: row["c"]
        for row in UserSubscription.objects.exclude(status="cancelled")
        .values("user_id")
        .annotate(c=Count("id"))
    }

    user_ids = set(buy_counts) | set(topup_counts) | set(withdraw_counts) | set(sub_counts)
    for uid in user_ids:
        total = (
            int(buy_counts.get(uid) or 0)
            + int(topup_counts.get(uid) or 0)
            + int(withdraw_counts.get(uid) or 0)
            + int(sub_counts.get(uid) or 0)
        )
        if total <= 0:
            continue
        profile, _ = UserRiskProfile.objects.get_or_create(
            user_id=uid,
            defaults={"successful_money_settles": total},
        )
        if int(profile.successful_money_settles or 0) < total:
            profile.successful_money_settles = total
            profile.save(update_fields=["successful_money_settles", "updated_at"])


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0062_risk_trust_rehab"),
    ]

    operations = [
        migrations.AddField(
            model_name="userriskprofile",
            name="rehab_until_settles",
            field=models.PositiveIntegerField(
                default=0,
                help_text="Clear rehab_required once successful_money_settles reaches this value.",
            ),
        ),
        migrations.RunPython(backfill_successful_settles, noop_reverse),
    ]
