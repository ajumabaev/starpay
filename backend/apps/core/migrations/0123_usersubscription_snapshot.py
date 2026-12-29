from django.db import migrations, models


def backfill_subscription_snapshots(apps, schema_editor):
    UserSubscription = apps.get_model("core", "UserSubscription")
    for sub in UserSubscription.objects.select_related("plan", "subscription_order").iterator():
        order = sub.subscription_order
        plan = sub.plan
        update_fields = []
        if not sub.plan_code and plan is not None:
            sub.plan_code = plan.code
            update_fields.append("plan_code")
        if not sub.plan_title and plan is not None:
            sub.plan_title = plan.title
            update_fields.append("plan_title")
        if sub.discount_percent is None:
            if order is not None and order.discount_percent is not None:
                sub.discount_percent = order.discount_percent
            elif plan is not None:
                sub.discount_percent = plan.discount_percent
            if sub.discount_percent is not None:
                update_fields.append("discount_percent")
        if sub.price_uzs is None:
            if order is not None and order.amount_fiat is not None:
                sub.price_uzs = order.amount_fiat
            elif plan is not None:
                sub.price_uzs = plan.price_uzs
            if sub.price_uzs is not None:
                update_fields.append("price_uzs")
        if sub.duration_days is None:
            if order is not None and order.duration_days is not None:
                sub.duration_days = order.duration_days
            elif plan is not None:
                sub.duration_days = plan.duration_days
            if sub.duration_days is not None:
                update_fields.append("duration_days")
        if update_fields:
            sub.save(update_fields=update_fields)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0122_user_client_channel"),
    ]

    operations = [
        migrations.AddField(
            model_name="usersubscription",
            name="plan_code",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
        migrations.AddField(
            model_name="usersubscription",
            name="plan_title",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="usersubscription",
            name="discount_percent",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True),
        ),
        migrations.AddField(
            model_name="usersubscription",
            name="price_uzs",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=18, null=True),
        ),
        migrations.AddField(
            model_name="usersubscription",
            name="duration_days",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.RunPython(backfill_subscription_snapshots, migrations.RunPython.noop),
    ]
