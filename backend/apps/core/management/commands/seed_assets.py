from decimal import Decimal

from django.core.management.base import BaseCommand

from apps.core.models import Asset, StarsPackage


DEFAULT_PACKAGES = (50, 100, 250, 500, 1000, 1500, 2000, 2500, 3000)

STARS_DEFAULTS = {
    "name": "Stars",
    "chain": "telegram",
    "decimals": 0,
    "contract_address": "",
    "icon_url": "",
    "is_enabled": True,
    "is_native": False,
    "min_buy_amount": Decimal("50"),
    "max_buy_amount": Decimal("3000"),
    "metadata": {"product_type": "stars", "provider": "fragment"},
}

PREMIUM_DEFAULTS = {
    "name": "Premium",
    "chain": "telegram",
    "decimals": 0,
    "contract_address": "",
    "icon_url": "",
    "is_enabled": True,
    "is_native": False,
    "min_buy_amount": Decimal("3"),
    "max_buy_amount": Decimal("12"),
    "metadata": {"product_type": "premium", "provider": "fragment", "months": [3, 6, 12]},
}

GIFTS_DEFAULTS = {
    "name": "Gifts",
    "chain": "telegram",
    "decimals": 0,
    "contract_address": "",
    "icon_url": "",
    "is_enabled": True,
    "is_native": False,
    "min_buy_amount": Decimal("1"),
    "max_buy_amount": Decimal("100000"),
    "metadata": {"product_type": "gifts", "provider": "telethon+fragment"},
}

NFT_DEFAULTS = {
    "name": "NFT",
    "chain": "telegram",
    "decimals": 0,
    "contract_address": "",
    "icon_url": "",
    "is_enabled": True,
    "is_native": False,
    "min_buy_amount": Decimal("1"),
    "max_buy_amount": Decimal("1000000"),
    "metadata": {"product_type": "nft", "provider": "telethon+fragment"},
}

_LEGACY_ASSET_NAMES = {
    "Telegram Stars",
    "Telegram Premium",
    "Telegram Gifts",
    "Telegram Collectible NFT",
}


def ensure_asset(symbol: str, defaults: dict) -> tuple[Asset, bool]:
    """Create catalog asset only if missing. Never overwrite admin edits except legacy names."""
    existing = Asset.objects.filter(symbol=symbol).first()
    if existing:
        update_fields: list[str] = []
        # One-time hygiene: if metadata is empty, set product_type/provider only.
        if not existing.metadata:
            seed_meta = defaults.get("metadata") or {}
            if seed_meta:
                existing.metadata = dict(seed_meta)
                update_fields.extend(["metadata", "updated_at"])
        wanted_name = str(defaults.get("name") or "").strip()
        if wanted_name and (existing.name or "").strip() in _LEGACY_ASSET_NAMES:
            existing.name = wanted_name
            if "updated_at" not in update_fields:
                update_fields.append("updated_at")
            update_fields.append("name")
        if update_fields:
            existing.save(update_fields=list(dict.fromkeys(update_fields)))
        return existing, False
    return Asset.objects.create(symbol=symbol, **defaults), True


def ensure_stars_package(quantity: int, *, sort_order: int, is_default: bool) -> tuple[StarsPackage, bool]:
    existing = StarsPackage.objects.filter(quantity=quantity).first()
    if existing:
        return existing, False
    return (
        StarsPackage.objects.create(
            quantity=quantity,
            sort_order=sort_order,
            is_enabled=True,
            is_default=is_default,
        ),
        True,
    )


class Command(BaseCommand):
    help = "Ensure STARS/PREMIUM/GIFTS/NFT catalog + default packages exist (create-if-missing; never overwrite admin)."

    def handle(self, *args, **options):
        # Disable legacy crypto assets if they still exist on a reused DB.
        Asset.objects.filter(symbol__in=["GRAM", "TON", "USDT", "BTC", "ETH"]).update(is_enabled=False)

        _, stars_created = ensure_asset("STARS", STARS_DEFAULTS)
        _, premium_created = ensure_asset("PREMIUM", PREMIUM_DEFAULTS)
        _, gifts_created = ensure_asset("GIFTS", GIFTS_DEFAULTS)
        _, nft_created = ensure_asset("NFT", NFT_DEFAULTS)

        packages_created = 0
        for idx, qty in enumerate(DEFAULT_PACKAGES):
            _, was_created = ensure_stars_package(qty, sort_order=idx, is_default=qty == 50)
            if was_created:
                packages_created += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"STARS {'created' if stars_created else 'already present'}; "
                f"PREMIUM {'created' if premium_created else 'already present'}; "
                f"GIFTS {'created' if gifts_created else 'already present'}; "
                f"NFT {'created' if nft_created else 'already present'}; "
                f"packages created={packages_created}/{len(DEFAULT_PACKAGES)}"
            )
        )
