from decimal import Decimal

from django.core.management.base import BaseCommand

from apps.core.services import get_or_create_app_config
from apps.core.subscriptions import seed_subscription_plans
from apps.core.task_progress import seed_default_tasks


class Command(BaseCommand):
    help = "Seed default subscription plans, task definitions, and referral invitee percents."

    def handle(self, *args, **options):
        plans = seed_subscription_plans()
        tasks = seed_default_tasks()
        cfg = get_or_create_app_config()
        cfg.referral_invitee_percent_1 = Decimal("1")
        cfg.referral_invitee_percent_2 = Decimal("2")
        cfg.referral_invitee_percent_3 = Decimal("3")
        cfg.save(
            update_fields=[
                "referral_invitee_percent_1",
                "referral_invitee_percent_2",
                "referral_invitee_percent_3",
            ]
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded plans_created={plans} tasks_upserted={tasks} "
                f"invitee_percents=1/2/3"
            )
        )
