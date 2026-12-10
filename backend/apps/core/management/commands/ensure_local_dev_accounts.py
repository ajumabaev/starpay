from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from apps.core.dev_browser_auth import DEV_BROWSER_TELEGRAM_ID
from apps.core.giveaway_tickets import get_or_create_ticket_balance

DEFAULT_SUPERUSER = "admin"
DEFAULT_SUPERUSER_EMAIL = "admin@local.test"
DEFAULT_SUPERUSER_PASSWORD = "admin123"


class Command(BaseCommand):
    help = "Create local Django superuser and dev browser Mini App user (Docker development)."

    def add_arguments(self, parser):
        parser.add_argument("--username", default=DEFAULT_SUPERUSER)
        parser.add_argument("--email", default=DEFAULT_SUPERUSER_EMAIL)
        parser.add_argument("--password", default=DEFAULT_SUPERUSER_PASSWORD)
        parser.add_argument("--dev-tickets", type=int, default=100)

    def handle(self, *args, **options):
        User = get_user_model()
        username = str(options["username"]).strip()
        email = str(options["email"]).strip()
        password = str(options["password"])
        dev_tickets = max(0, int(options["dev_tickets"]))

        admin = User.objects.filter(username=username).first()
        if admin is None:
            admin = User.objects.create_superuser(username=username, email=email, password=password)
            self.stdout.write(self.style.SUCCESS(f"superuser created: {username}"))
        else:
            admin.is_staff = True
            admin.is_superuser = True
            admin.email = email
            admin.set_password(password)
            admin.save()
            self.stdout.write(self.style.SUCCESS(f"superuser updated: {username}"))

        dev_user, created = User.objects.get_or_create(
            telegram_id=DEV_BROWSER_TELEGRAM_ID,
            defaults={
                "username": f"tg_{DEV_BROWSER_TELEGRAM_ID}",
                "telegram_first_name": "Dev",
                "telegram_last_name": "Local",
                "telegram_username": "dev_local",
                "locale": "ru",
                "preferred_currency": "USD",
            },
        )
        if created:
            dev_user.set_unusable_password()
            dev_user.save(update_fields=["password"])
            self.stdout.write(self.style.SUCCESS(f"dev browser user created: tg_{DEV_BROWSER_TELEGRAM_ID}"))
        else:
            self.stdout.write(self.style.SUCCESS(f"dev browser user ok: {dev_user.username}"))

        bal = get_or_create_ticket_balance(dev_user)
        if dev_tickets and int(bal.available or 0) < dev_tickets:
            bal.available = dev_tickets
            bal.lifetime_earned = max(int(bal.lifetime_earned or 0), dev_tickets)
            bal.spend_remainder_uzs = Decimal("0.00")
            bal.save(update_fields=["available", "lifetime_earned", "spend_remainder_uzs", "updated_at"])
            self.stdout.write(self.style.SUCCESS(f"dev giveaway tickets: {dev_tickets}"))

        self.stdout.write(
            self.style.WARNING(
                f"Admin: http://127.0.0.1:8000/admin/ — {username} / {password}\n"
                "Mini App (browser): open http://127.0.0.1:3000/ru/shop with DEV_BROWSER_AUTH enabled."
            )
        )