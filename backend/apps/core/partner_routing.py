"""Pick which partner (if any) an order belongs to.

``None`` always means main StarPay. Nothing here may block or fail a checkout.
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from decimal import Decimal

from django.core.cache import cache
from django.db.models import Count, Sum

from . import ton_chain
from .models import BuyOrder, Partner

logger = logging.getLogger(__name__)

# Longer than the beat interval, so one missed refresh still serves the last good balance.
BALANCE_CACHE_SEC = 120
BALANCE_TIMEOUT_SEC = 3.0
REFRESH_LOCK = "partner-usdt:refresh"
REFRESH_CURSOR = "partner-usdt:cursor"
READY_KEY = "partner-ready"
READY_TTL_SEC = 120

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
        updated = 0
        if balance is not None:
            cache.set(f"partner-usdt:{raw}", str(balance), BALANCE_CACHE_SEC)
            updated = 1
        rebuild_ready_partners()
        return {"ok": True, "wallets": 1, "updated": updated}
    finally:
        cache.delete(REFRESH_LOCK)


def _occupancy(partner_ids: list[int], user) -> dict[int, dict]:
    """Open orders and the USDT they already reserve. One query."""
    if not partner_ids:
        return {}
    rows = BuyOrder.objects.filter(assigned_partner_id__in=partner_ids, status__in=OPEN_STATUSES)
    if getattr(user, "pk", None):
        # This buyer's own pending payment is cancelled by the new order.
        rows = rows.exclude(user_id=user.pk, status=BuyOrder.STATUS_PENDING_PAYMENT)
    counted = rows.values("assigned_partner_id").annotate(n=Count("id"), reserved=Sum("amount_usdt_cost"))
    return {row["assigned_partner_id"]: row for row in counted}


def rebuild_ready_partners() -> int:
    """Partners that can take an order right now. Checkout only reads this list."""
    partners = list(
        Partner.objects.filter(
            is_blocked=False,
            is_frozen=False,
            deleted_at__isnull=True,
            max_order_amount_uzs__isnull=False,
            max_open_orders__gte=1,
        ).prefetch_related("wallets")
    )
    busy = _occupancy([partner.id for partner in partners], user=None)
    ready: list[dict[str, str | int]] = []
    for partner in partners:
        balances = [amount for wallet in partner.wallets.all() if (amount := wallet_balance(wallet.address)) is not None]
        if not balances:
            continue
        slots = partner.max_open_orders - int(busy.get(partner.id, {}).get("n") or 0)
        if slots <= 0:
            continue
        ready.append(
            {
                "id": partner.id,
                "limit": str(partner.max_order_amount_uzs),
                "free_usdt": str(max(balances)),
                "stars": str(partner.commission_for("stars")),
                "premium": str(partner.commission_for("premium")),
            }
        )
    cache.set(READY_KEY, ready, READY_TTL_SEC)
    return len(ready)


def _pick(*, user, product: str, amount_uzs: Decimal, cost_usdt: Decimal) -> Assignment | None:
    """Random partner from the prepared list. ``None`` means main StarPay."""
    rows = cache.get(READY_KEY) or []
    rough = []
    for row in rows:
        try:
            if Decimal(row["limit"]) < amount_uzs or Decimal(row["free_usdt"]) < cost_usdt:
                continue
        except (KeyError, TypeError, ArithmeticError):
            continue
        rough.append(row)
    if not rough:
        return None
    ids = [int(row["id"]) for row in rough]
    partners = {
        partner.id: partner
        for partner in Partner.objects.filter(
            id__in=ids, is_blocked=False, is_frozen=False, deleted_at__isnull=True
        )
    }
    busy = _occupancy(ids, user)
    ready: list[Partner] = []
    by_id = {int(row["id"]): row for row in rough}
    for partner_id, partner in partners.items():
        row = by_id.get(partner_id)
        if row is None or partner.max_order_amount_uzs is None:
            continue
        reserved = Decimal(busy.get(partner_id, {}).get("reserved") or 0)
        open_orders = int(busy.get(partner_id, {}).get("n") or 0)
        if open_orders >= partner.max_open_orders:
            continue
        if Decimal(row["free_usdt"]) - reserved < cost_usdt:
            continue
        if partner.max_order_amount_uzs < amount_uzs:
            continue
        ready.append(partner)
    if not ready:
        return None
    partner = random.choice(ready)
    return Assignment(partner, partner.commission_for(product))


def confirm_assignment(assignment: Assignment, user) -> Assignment | None:
    """Lock the partner and refuse when another order already filled their slots."""
    partner = (
        Partner.objects.select_for_update()
        .filter(
            pk=assignment.partner.pk,
            is_blocked=False,
            is_frozen=False,
            deleted_at__isnull=True,
        )
        .first()
    )
    if partner is None or partner.max_order_amount_uzs is None:
        return None
    open_orders = int(_occupancy([partner.id], user).get(partner.id, {}).get("n") or 0)
    if open_orders >= partner.max_open_orders:
        return None
    return Assignment(partner, assignment.commission_percent)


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
