"""Pick which partner (if any) an order belongs to.

``None`` always means main StarPay. Nothing here may block or fail a checkout.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from decimal import Decimal

from django.core.cache import cache
from django.db.models import Sum

from . import ton_chain
from .models import BuyOrder, Partner

logger = logging.getLogger(__name__)

BALANCE_CACHE_SEC = 30
BALANCE_TIMEOUT_SEC = 2.0
# Upper bound for chain lookups during one checkout.
LOOKUP_BUDGET_SEC = 5.0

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


def _read_balance(address: str) -> Decimal | None:
    for read in (ton_chain.tonapi_usdt_balance, ton_chain.toncenter_usdt_balance):
        try:
            return read(address, timeout=BALANCE_TIMEOUT_SEC)
        except ton_chain.ChainUnavailable as exc:
            logger.warning("partner_balance_unavailable: %s", exc)
    return None


def wallet_balance(address: str) -> Decimal | None:
    """Cached USDT balance; ``None`` when the address is invalid or unreadable."""
    # Partner input goes into a URL path, so only the normalized form is used.
    raw = ton_chain.normalize_address(address)
    if not raw:
        return None
    key = f"partner-usdt:{raw}"
    cached = cache.get(key)
    if cached is None:
        balance = _read_balance(raw)
        cached = "" if balance is None else str(balance)
        cache.set(key, cached, BALANCE_CACHE_SEC)
    return Decimal(cached) if cached else None


def _reserved_usdt(partner: Partner, user) -> Decimal:
    # The buyer's own pending order is cancelled by the new one, so it holds nothing.
    rows = partner.orders.filter(status__in=OPEN_STATUSES).exclude(
        user=user, status=BuyOrder.STATUS_PENDING_PAYMENT
    )
    return rows.aggregate(total=Sum("amount_usdt_cost"))["total"] or Decimal("0")


def _pick(*, user, product: str, amount_uzs: Decimal, cost_usdt: Decimal) -> Assignment | None:
    deadline = time.monotonic() + LOOKUP_BUDGET_SEC
    partners = Partner.objects.filter(
        max_order_amount_uzs__gte=amount_uzs, is_blocked=False, is_frozen=False, deleted_at__isnull=True
    ).prefetch_related("wallets")
    for partner in partners.order_by("id"):
        needed = cost_usdt + _reserved_usdt(partner, user)
        for wallet in partner.wallets.all():
            if time.monotonic() >= deadline:
                return None
            balance = wallet_balance(wallet.address)
            if balance is not None and balance >= needed:
                return Assignment(partner, partner.commission_for(product))
    return None


def route_order(*, user, product: str, amount_fiat, fiat_currency: str, cost_usdt) -> Assignment | None:
    """First partner (by id) whose limit covers the order and whose wallet can pay for it."""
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
