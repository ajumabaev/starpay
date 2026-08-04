from decimal import Decimal

from django.core.management.base import BaseCommand

from apps.core.models import Asset, StarsPackage


DEFAULT_PACKAGES = (50, 100, 250, 500, 1000, 1500, 2000, 2500, 3000)


class Command(BaseCommand):
    help = "Seed STARS product + default Stars packages (50–3000)."

    def handle(self, *args, **options):
        # Disable legacy crypto assets if they still exist on a reused DB.
        Asset.objects.filter(symbol__in=["GRAM", "TON", "USDT", "BTC", "ETH"]).update(is_enabled=False)

        stars, created = Asset.objects.update_or_create(
            symbol="STARS",
            defaults={
                "name": "Telegram Stars",
                "chain": "telegram",
                "decimals": 0,
                "contract_address": "",
                "icon_url": "",
                "is_enabled": True,
                "is_native": False,
                "min_buy_amount": Decimal("50"),
                "max_buy_amount": Decimal("3000"),
                "metadata": {"product_type": "stars", "provider": "fragment"},
            },
        )

        for idx, qty in enumerate(DEFAULT_PACKAGES):
            StarsPackage.objects.update_or_create(
                quantity=qty,
                defaults={
                    "sort_order": idx,
                    "is_enabled": True,
                    "is_default": qty == 50,
                },
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"STARS asset {'created' if created else 'updated'}; "
                f"packages={list(DEFAULT_PACKAGES)}"
            )
        )
