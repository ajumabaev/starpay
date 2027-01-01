"""Pick which partner (if any) an order belongs to.

``None`` always means main StarPay. Nothing here may block or fail a checkout.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal

from django.core.cache import cache
from django.db.models import Sum

from . import ton_chain
from .models import BuyOrder, Partner

logger = logging.getLogger(__name__)

# Longer than the beat interval, so one missed refresh still serves the last good balance.
BALANCE_CACHE_SEC = 120
BALANCE_TIMEOUT_SEC = 3.0
REFRESH_LOCK = "partner-usdt:refresh"
REFRESH_CURSOR = "partner-usdt:cursor"

OPEN_STATUSES = (
    BuyOrder.STATUS_PENDING_PAYMENT,
    BuyOrder.STATUS_PAID,
    BuyOrder.STATUS_FULFILLING,
    BuyOrder.STATUS_SWAPPING,
    BuyOrder.STATUS_SENDING,
    BuyOrder.STATUS_FROZEN,
)


@dataclass(frozen=True)
class Assignment:
    partner: Partner
    commission_percent: Decimal


def _read_balance(address: str) -> tuple[Decimal | None, bool]:
    """Chain read for the background refresh. The second flag is a rate-limit stop."""
    limited = False
    for read in (ton_chain.tonapi_usdt_balance, ton_chain.toncenter_usdt_balance):
        try:
            return read(address, timeout=BALANCE_TIMEOUT_SEC), False
        except Exception as exc:  # noqa: BLE001 — one wallet must not abort the sweep
            limited = limited or "429" in str(exc)
            logger.warning("partner_balance_unavailable: %s", exc)
    return None, limited


def wallet_balance(address: str) -> Decimal | None:
    """Last USDT balance from the background refresh. A request never calls the chain."""
    raw = ton_chain.normalize_address(address)
    if not raw:
        return None
    cached = cache.get(f"partner-usdt:{raw}")
    if not cached:
        return None
    try:
        return Decimal(cached)
    except Exception:  # noqa: BLE001
        return None


def refresh_partner_balances() -> dict[str, int | bool | str]:
    """Refresh one partner wallet and return. Checkout only reads the cache."""
    from .models import PartnerWallet

    if not cache.add(REFRESH_LOCK, "1", timeout=15):
        return {"ok": True, "reason": "locked", "updated": 0}
    try:
        seen: list[str] = []
        rows = PartnerWallet.objects.filter(
            partner__is_blocked=False,
            partner__is_frozen=False,
            partner__deleted_at__isnull=True,
            partner__max_order_amount_uzs__isnull=False,
        ).values_list("address", flat=True)
        for address in rows:
            raw = ton_chain.normalize_address(address)
            if raw and raw not in seen:
                seen.append(raw)
        if not seen:
            return {"ok": True, "wallets": 0, "updated": 0}
        cursor = int(cache.get(REFRESH_CURSOR) or 0)
        raw = seen[cursor % len(seen)]
        cache.set(REFRESH_CURSOR, (cursor + 1) % len(seen), BALANCE_CACHE_SEC)
        balance, _limited = _read_balance(raw)
        if balance is None:
            return {"ok": True, "wallets": 1, "updated": 0}
        cache.set(f"partner-usdt:{raw}", str(balance), BALANCE_CACHE_SEC)
        return {"ok": True, "wallets": 1, "updated": 1}
    finally:
        cache.delete(REFRESH_LOCK)


def _reserved_usdt(partner: Partner, user) -> Decimal:
    # The buyer's own pending order is cancelled by the new one, so it holds nothing.
    rows = partner.orders.filter(status__in=OPEN_STATUSES).exclude(
        user=user, status=BuyOrder.STATUS_PENDING_PAYMENT
    )
    return rows.aggregate(total=Sum("amount_usdt_cost"))["total"] or Decimal("0")


def _covers(address: str, needed: Decimal) -> bool:
    balance = wallet_balance(address)
    return balance is not None and balance >= needed


def _pick(*, user, product: str, amount_uzs: Decimal, cost_usdt: Decimal) -> Assignment | None:
    """First suitable partner from cached balances. ``None`` means main StarPay."""
    partners = (
        Partner.objects.filter(
            max_order_amount_uzs__gte=amount_uzs,
            is_blocked=False,
            is_frozen=False,
            deleted_at__isnull=True,
        )
        .prefetch_related("wallets")
        .order_by("id")
    )
    for partner in partners:
        needed = cost_usdt + _reserved_usdt(partner, user)
        for wallet in partner.wallets.all():
            if _covers(wallet.address, needed):
                return Assignment(partner, partner.commission_for(product))
    return None


def route_order(*, user, product: str, amount_fiat, fiat_currency: str, cost_usdt) -> Assignment | None:
    """Suitable partner first (Stars/Premium, UZS, limit and wallet). Otherwise main StarPay."""
    try:
        amount = Decimal(str(amount_fiat))
        cost = Decimal(str(cost_usdt))
        # Gifts are sent from StarPay Telegram accounts, so they cannot debit a partner.
        if product not in ("stars", "premium") or (fiat_currency or "").upper() != "UZS":
            return None
        if amount <= 0 or cost <= 0:
            return None
        return _pick(user=user, product=product, amount_uzs=amount, cost_usdt=cost)
    except Exception:  # noqa: BLE001 — routing must never block checkout
        logger.exception("partner_routing_failed")
        return None
