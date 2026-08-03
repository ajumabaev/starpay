from decimal import Decimal

from django.core.management.base import BaseCommand

from apps.core.models import Asset, TON_NATIVE_ADDRESS


class Command(BaseCommand):
    help = "Seed buyable assets (GRAM enabled; others reserved for future)."

    def handle(self, *args, **options):
        # Toncoin was rebranded to GRAM — migrate a legacy TON row instead of
        # creating a second asset (old orders keep pointing at the same row).
        legacy = Asset.objects.filter(symbol="TON").first()
        if legacy and not Asset.objects.filter(symbol="GRAM").exists():
            legacy.symbol = "GRAM"
            legacy.save(update_fields=["symbol", "updated_at"])

        gram, created = Asset.objects.update_or_create(
            symbol="GRAM",
            defaults={
                "name": "Gram",
                "chain": "ton",
                "decimals": 9,
                "contract_address": TON_NATIVE_ADDRESS,
                "icon_url": "https://ton.org/download/ton_symbol.png",
                "is_enabled": True,
                "is_native": True,
                # Align with live MEXC GRAM withdrawMin (~1.5); effective_min_buy
                # still raises to the live withdraw floor per quote.
                "min_buy_amount": Decimal("1.5"),
                "max_buy_amount": Decimal("1000"),
            },
        )
        # Future assets — disabled until go-live.
        for symbol, name, decimals in (
            ("USDT", "Tether USD", 6),
            ("BTC", "Bitcoin", 8),
            ("ETH", "Ethereum", 18),
        ):
            Asset.objects.get_or_create(
                symbol=symbol,
                defaults={
                    "name": name,
                    "chain": "ton" if symbol == "USDT" else symbol.lower(),
                    "decimals": decimals,
                    "is_enabled": False,
                    "is_native": False,
                    "min_buy_amount": Decimal("1") if symbol == "USDT" else Decimal("0.0001"),
                    "max_buy_amount": Decimal("100000"),
                },
            )
        self.stdout.write(self.style.SUCCESS(f"GRAM asset {'created' if created else 'updated'}: {gram.symbol}"))
