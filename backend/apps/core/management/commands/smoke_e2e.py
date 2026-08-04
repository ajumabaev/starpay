from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from apps.core.models import Asset, StarsPackage
from apps.core.services import build_quote, create_buy_order, treasury_balance


class Command(BaseCommand):
    help = "Smoke-check Stars product + optional Fragment quote."

    def handle(self, *args, **options):
        if not Asset.objects.filter(symbol="STARS", is_enabled=True).exists():
            self.stderr.write(self.style.ERROR("STARS asset missing — run seed_assets"))
            return
        packages = StarsPackage.objects.filter(is_enabled=True).count()
        self.stdout.write(self.style.SUCCESS(f"STARS ok; packages={packages}; treasury_usdt={treasury_balance('USDT')}"))

        try:
            quote = build_quote(asset_symbol="STARS", fiat_currency="UZS", quantity=50)
            self.stdout.write(self.style.SUCCESS(f"quote 50 Stars → {quote['amount_fiat']} {quote['fiat_currency']}"))
        except Exception as exc:  # noqa: BLE001
            self.stdout.write(self.style.WARNING(f"Fragment quote skipped/failed: {exc}"))
            return

        User = get_user_model()
        user = User.objects.filter(is_staff=True).first() or User.objects.first()
        if not user:
            self.stdout.write(self.style.WARNING("No user for order smoke"))
            return
        try:
            order = create_buy_order(
                user=user,
                asset_symbol="STARS",
                fiat_currency="UZS",
                recipient="telegram",
                idempotency_key=f"smoke:{user.id}:stars50",
                quantity=50,
                validate_recipient_live=False,
            )
            self.stdout.write(self.style.SUCCESS(f"order №{order.number} created status={order.status}"))
        except Exception as exc:  # noqa: BLE001
            self.stdout.write(self.style.WARNING(f"order create skipped/failed: {exc}"))
