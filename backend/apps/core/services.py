import logging
import re
import secrets
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from typing import Any

from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from .domain_events import ORDER_STATUS_CHANGED, WALLET_BALANCE_CHANGED
from .event_bus import publish_user_event
from .exceptions import ClientError
from .fx import get_usd_uzs_rate
from django.conf import settings

from .models import (
    Account,
    AppConfigSingleton,
    Asset,
    BuyOrder,
    OnChainTransfer,
    Payment,
    PaymentCard,
    PaymentEvent,
    ReferralLink,
    TreasuryLedgerEntry,
    User,
    Wallet,
    WalletLedgerEntry,
)
from . import mexc

logger = logging.getLogger(__name__)

FIAT_DECIMALS = Decimal("0.01")
USDT_DECIMALS = Decimal("0.000001")
GRAM_DECIMALS = Decimal("0.000000001")
TON_ADDRESS_RE = re.compile(r"^(EQ|UQ)[A-Za-z0-9_-]{46}$")
# 0 = use base fiat amount as-is; 1..99 only when that amount is already taken
# by another pending payment (must stay unique among active card payments).
PAYMENT_SUFFIX_MIN = 0
PAYMENT_SUFFIX_MAX = 99
PAYMENT_TTL_SECONDS = 3600
# Defaults when AppConfig fields are empty / invalid.
DEFAULT_PRICE_PAD = Decimal("0.01")
DEFAULT_QUOTE_TTL_SECONDS = 60


def normalize_buy_margin_percent(value: int | None) -> int:
    """Admin stores markup points: 3 = +3%. Legacy values ≥100 (103) are converted."""
    raw = int(value if value is not None else 3)
    if raw >= 100:
        raw = raw - 100
    return max(0, min(raw, 100))


def apply_buy_margin(usdt_cost: Decimal, margin_percent: int) -> Decimal:
    """Charge full exchange cost plus markup so the house does not sell at a loss."""
    margin = normalize_buy_margin_percent(margin_percent)
    cost = Decimal(usdt_cost).quantize(USDT_DECIMALS, rounding=ROUND_CEILING)
    if cost <= 0:
        return cost
    charged = (cost * Decimal(100 + margin) / Decimal(100)).quantize(USDT_DECIMALS, rounding=ROUND_CEILING)
    return charged


def usdt_budget_for_swap(usdt_charged: Decimal, margin_percent: int) -> Decimal:
    """Max USDT that can be spent on the exchange while keeping the configured markup."""
    margin = normalize_buy_margin_percent(margin_percent)
    budget = Decimal(usdt_charged)
    if budget <= 0:
        return budget
    return (budget * Decimal(100) / Decimal(100 + margin)).quantize(USDT_DECIMALS, rounding=ROUND_HALF_UP)


def resolve_price_pad(config: AppConfigSingleton | None = None) -> Decimal:
    """Slippage pad over the live ask so a small market move cannot make a fill lossy."""
    cfg = config or get_or_create_app_config()
    raw = getattr(cfg, "stonfi_slippage", None)
    try:
        value = Decimal(str(raw if raw is not None else DEFAULT_PRICE_PAD))
    except Exception:  # noqa: BLE001
        value = DEFAULT_PRICE_PAD
    if value <= 0 or value > Decimal("0.5"):
        return DEFAULT_PRICE_PAD
    return value


def resolve_quote_ttl_seconds(config: AppConfigSingleton | None = None) -> int:
    cfg = config or get_or_create_app_config()
    try:
        value = int(getattr(cfg, "quote_ttl_seconds", None) or DEFAULT_QUOTE_TTL_SECONDS)
    except (TypeError, ValueError):
        value = DEFAULT_QUOTE_TTL_SECONDS
    return max(15, min(value, 600))


class MexcMarket:
    """Live MEXC snapshot for quoting/fulfilling one GRAM buy."""

    def __init__(
        self,
        *,
        ask: Decimal,
        price_pad: Decimal,
        taker_fee: Decimal,
        withdraw: "mexc.WithdrawConfig",
        base_step: Decimal,
    ) -> None:
        self.ask = ask
        self.price_pad = price_pad
        self.taker_fee = taker_fee
        self.withdraw = withdraw
        self.base_step = base_step

    @property
    def usdt_per_ton(self) -> Decimal:
        """All-in USDT per GRAM: live ask + slippage pad + taker fee."""
        return self.ask * (Decimal(1) + self.price_pad) * (Decimal(1) + self.taker_fee)

    def cost_usdt(self, ton_amount: Decimal) -> Decimal:
        return (Decimal(ton_amount) * self.usdt_per_ton).quantize(USDT_DECIMALS, rounding=ROUND_CEILING)

    def gas_usdt(self) -> Decimal:
        """House-paid GRAM withdraw fee expressed in USDT (analog of on-chain gas)."""
        return (self.withdraw.fee * self.usdt_per_ton).quantize(USDT_DECIMALS, rounding=ROUND_CEILING)

    def snapshot(self) -> dict[str, Any]:
        return {
            "provider": "mexc",
            "symbol": mexc.GRAM_SYMBOL,
            "price_ask": str(self.ask),
            "price_pad": str(self.price_pad),
            "taker_fee": str(self.taker_fee),
            "withdraw_fee_ton": str(self.withdraw.fee),
            "withdraw_min_ton": str(self.withdraw.min_amount),
            "withdraw_network": self.withdraw.network,
            "base_step": str(self.base_step),
        }


def load_mexc_market(config: AppConfigSingleton | None = None) -> MexcMarket:
    withdraw_config = mexc.get_gram_withdraw_config()
    if not withdraw_config.enabled:
        raise ClientError("QUOTE_UNAVAILABLE", "GRAM withdrawals are temporarily unavailable", 503)
    _, ask = mexc.get_book_ticker(mexc.GRAM_SYMBOL)
    info = mexc.get_symbol_info(mexc.GRAM_SYMBOL)
    return MexcMarket(
        ask=ask,
        price_pad=resolve_price_pad(config),
        taker_fee=mexc.taker_fee_rate(),
        withdraw=withdraw_config,
        base_step=Decimal(str(info.get("base_step") or "0.000000001")),
    )


def effective_min_buy(asset: Asset, market: MexcMarket) -> Decimal:
    """Product min, but never below what MEXC allows to withdraw."""
    raw = max(Decimal(asset.min_buy_amount), market.withdraw.min_amount)
    # Snap to base step so quotes/UI never show float-looking dust.
    return mexc.quantize_up(raw, market.base_step)


def get_or_create_app_config() -> AppConfigSingleton:
    config, _ = AppConfigSingleton.objects.get_or_create(singleton_key="default")
    return config


def get_account() -> Account | None:
    return Account.objects.order_by("id").first()


def get_wallet() -> Wallet | None:
    return Wallet.objects.order_by("id").first()


def ensure_referral_code(user: User) -> ReferralLink:
    link, _ = ReferralLink.objects.get_or_create(owner=user, defaults={"code": secrets.token_urlsafe(8)})
    return link


def attach_referral_if_needed(user: User, referral_code: str | None) -> bool:
    code = (referral_code or "").strip()
    if not code or user.referred_by_id:
        return False
    referrer = User.objects.filter(referral_link__code=code).exclude(id=user.id).first()
    if not referrer:
        return False
    user.referred_by = referrer
    user.save(update_fields=["referred_by"])
    return True


def validate_ton_address(address: str) -> str:
    value = (address or "").strip()
    if not TON_ADDRESS_RE.match(value):
        raise ClientError("INVALID_ADDRESS", "Enter a valid GRAM wallet address", 400)
    return value


def fiat_to_usdt(amount_fiat: Decimal, fiat_currency: str, config: AppConfigSingleton) -> Decimal:
    currency = fiat_currency.upper()
    if currency == "UZS":
        rate = get_usd_uzs_rate(config.usd_uzs_rate)
    else:
        raise ClientError("UNSUPPORTED_CURRENCY", "Only UZS purchases are available", 400)
    if rate <= 0:
        raise ClientError("RATE_UNAVAILABLE", "Fiat rate is not configured", 503)
    return (amount_fiat / rate).quantize(USDT_DECIMALS, rounding=ROUND_HALF_UP)


def usdt_to_fiat(amount_usdt: Decimal, fiat_currency: str, config: AppConfigSingleton) -> Decimal:
    currency = fiat_currency.upper()
    if currency == "UZS":
        rate = get_usd_uzs_rate(config.usd_uzs_rate)
    else:
        raise ClientError("UNSUPPORTED_CURRENCY", "Only UZS purchases are available", 400)
    if rate <= 0:
        raise ClientError("RATE_UNAVAILABLE", "Fiat rate is not configured", 503)
    return (amount_usdt * rate).quantize(FIAT_DECIMALS, rounding=ROUND_CEILING)


def assert_fiat_enabled(currency: str, config: AppConfigSingleton | None = None) -> str:
    cur = currency.upper()
    if cur != "UZS":
        raise ClientError("CURRENCY_DISABLED", "Only UZS purchases are available", 400)
    return cur


def get_enabled_asset(symbol: str) -> Asset:
    asset = Asset.objects.filter(symbol__iexact=symbol.strip(), is_enabled=True).first()
    if not asset:
        raise ClientError("ASSET_UNAVAILABLE", "This asset is not available for purchase", 404)
    return asset


def treasury_balance(asset_symbol: str = "USDT") -> Decimal:
    credit = (
        TreasuryLedgerEntry.objects.filter(asset_symbol=asset_symbol, entry_type=TreasuryLedgerEntry.CREDIT).aggregate(
            v=Sum("amount")
        )["v"]
        or Decimal("0")
    )
    debit = (
        TreasuryLedgerEntry.objects.filter(asset_symbol=asset_symbol, entry_type=TreasuryLedgerEntry.DEBIT).aggregate(
            v=Sum("amount")
        )["v"]
        or Decimal("0")
    )
    return credit - debit


@transaction.atomic
def apply_treasury_entry(
    *,
    entry_type: str,
    amount: Decimal,
    reason: str,
    idempotency_key: str,
    asset_symbol: str = "USDT",
    order: BuyOrder | None = None,
    metadata: dict | None = None,
) -> TreasuryLedgerEntry:
    existing = TreasuryLedgerEntry.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        return existing
    amount = Decimal(amount)
    if amount <= 0:
        raise ClientError("INVALID_AMOUNT", "Amount must be positive", 400)

    # Serialize treasury writes.
    AppConfigSingleton.objects.select_for_update().get_or_create(singleton_key="default")
    bal = treasury_balance(asset_symbol)
    if entry_type == TreasuryLedgerEntry.DEBIT and bal < amount:
        raise ClientError("INSUFFICIENT_TREASURY", "Platform treasury balance is insufficient", 503)
    new_bal = bal + amount if entry_type == TreasuryLedgerEntry.CREDIT else bal - amount
    return TreasuryLedgerEntry.objects.create(
        entry_type=entry_type,
        asset_symbol=asset_symbol,
        amount=amount,
        reason=reason,
        idempotency_key=idempotency_key,
        order=order,
        metadata=metadata or {},
        balance_after=new_bal,
    )


@transaction.atomic
def apply_ledger_entry(
    user: User,
    entry_type: str,
    amount: Decimal,
    reason: str,
    idempotency_key: str,
    *,
    asset_symbol: str = "USDT",
    metadata: dict | None = None,
) -> WalletLedgerEntry:
    """Future user-wallet ledger (multi-asset). MVP buy-flow does not use user balances."""
    existing = WalletLedgerEntry.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        return existing
    locked_user = User.objects.select_for_update().get(id=user.id)
    amount = Decimal(amount)
    if amount <= 0:
        raise ClientError("INVALID_AMOUNT", "Amount must be positive", 400)
    balance_changed = False
    if asset_symbol.upper() == "USDT":
        if entry_type == WalletLedgerEntry.DEBIT and locked_user.balance_usdt < amount:
            raise ClientError("INSUFFICIENT_BALANCE", "Not enough balance", 400)
        delta = amount if entry_type == WalletLedgerEntry.CREDIT else -amount
        locked_user.balance_usdt = F("balance_usdt") + delta
        locked_user.save(update_fields=["balance_usdt"])
        locked_user.refresh_from_db(fields=["balance_usdt"])
        balance_changed = True
    entry = WalletLedgerEntry.objects.create(
        user=locked_user,
        entry_type=entry_type,
        asset_symbol=asset_symbol.upper(),
        amount=amount,
        reason=reason,
        idempotency_key=idempotency_key,
        metadata=metadata or {},
    )
    if balance_changed:
        publish_user_event(
            locked_user.id,
            WALLET_BALANCE_CHANGED,
            data={
                "asset_symbol": "USDT",
                "balance_usdt": str(locked_user.balance_usdt),
                "entry_type": entry_type,
            },
        )
    return entry


def admin_adjust_treasury(
    *,
    entry_type: str,
    amount: Decimal,
    note: str = "",
    admin_username: str = "",
    operation_id: str = "",
) -> TreasuryLedgerEntry:
    amount = Decimal(amount)
    if amount <= 0:
        raise ClientError("INVALID_AMOUNT", "Amount must be positive", 400)
    if entry_type not in {TreasuryLedgerEntry.CREDIT, TreasuryLedgerEntry.DEBIT}:
        raise ClientError("INVALID_AMOUNT", "Invalid adjustment type", 400)
    operation_token = operation_id or secrets.token_hex(16)
    key = f"admin_treasury:{operation_token}"
    entry = apply_treasury_entry(
        entry_type=entry_type,
        amount=amount,
        reason="admin_adjust",
        idempotency_key=key,
        metadata={"note": (note or "")[:200], "admin_username": (admin_username or "")[:64]},
    )
    return entry


def build_quote(
    *,
    asset_symbol: str,
    fiat_currency: str,
    amount_crypto: Decimal | None = None,
    amount_fiat: Decimal | None = None,
) -> dict[str, Any]:
    config = get_or_create_app_config()
    fiat = assert_fiat_enabled(fiat_currency, config)
    asset = get_enabled_asset(asset_symbol)
    if asset.symbol.upper() != "GRAM":
        raise ClientError("ASSET_UNAVAILABLE", "Only GRAM purchases are available right now", 400)

    margin = normalize_buy_margin_percent(config.buy_margin_percent)
    ttl = resolve_quote_ttl_seconds(config)
    market = load_mexc_market(config)
    min_buy = effective_min_buy(asset, market)
    max_buy = Decimal(asset.max_buy_amount)

    if amount_crypto is not None and amount_crypto > 0:
        crypto = Decimal(amount_crypto)
        if crypto < min_buy or crypto > max_buy:
            raise ClientError(
                "AMOUNT_OUT_OF_RANGE",
                f"Amount must be between {min_buy.normalize()} and {max_buy.normalize()} {asset.symbol}",
                400,
            )
        usdt_cost = market.cost_usdt(crypto)
        usdt_gas = market.gas_usdt()
        usdt_charged = apply_buy_margin(usdt_cost + usdt_gas, margin)
        fiat_amount = usdt_to_fiat(usdt_charged, fiat, config)
    elif amount_fiat is not None and amount_fiat > 0:
        fiat_amount = Decimal(amount_fiat).quantize(FIAT_DECIMALS, rounding=ROUND_HALF_UP)
        usdt_charged = fiat_to_usdt(fiat_amount, fiat, config)
        # Keep markup intact: residual after margin covers trade + withdraw fee.
        usdt_budget = usdt_budget_for_swap(usdt_charged, margin)
        if usdt_budget <= 0:
            raise ClientError("INVALID_AMOUNT", "Amount too small", 400)
        usdt_gas = market.gas_usdt()
        usdt_for_ton = (usdt_budget - usdt_gas).quantize(USDT_DECIMALS, rounding=ROUND_HALF_UP)
        if usdt_for_ton <= 0:
            raise ClientError("INVALID_AMOUNT", "Amount too small after fee reserve", 400)
        crypto = mexc.quantize_down(usdt_for_ton / market.usdt_per_ton, market.base_step)
        crypto = crypto.quantize(GRAM_DECIMALS, rounding=ROUND_HALF_UP)
        if crypto < min_buy or crypto > max_buy:
            raise ClientError(
                "AMOUNT_OUT_OF_RANGE",
                f"Amount must be between {min_buy.normalize()} and {max_buy.normalize()} {asset.symbol}",
                400,
            )
        usdt_cost = market.cost_usdt(crypto)
        if usdt_cost + usdt_gas > usdt_charged:
            raise ClientError("INVALID_AMOUNT", "Amount too small after fee reserve", 400)
    else:
        raise ClientError("INVALID_AMOUNT", "Provide amount_crypto or amount_fiat", 400)

    usdt_margin = (usdt_charged - usdt_cost - usdt_gas).quantize(USDT_DECIMALS, rounding=ROUND_HALF_UP)
    if usdt_margin < 0:
        usdt_margin = Decimal("0")

    # Fiat breakdown proportional to USDT components (ceil so house never under-quotes).
    fiat_cost = usdt_to_fiat(usdt_cost, fiat, config)
    fiat_gas = usdt_to_fiat(usdt_gas, fiat, config)
    fiat_margin = (fiat_amount - fiat_cost - fiat_gas).quantize(FIAT_DECIMALS, rounding=ROUND_HALF_UP)
    if fiat_margin < 0:
        fiat_margin = Decimal("0")

    expires_at = timezone.now() + timedelta(seconds=ttl)
    return {
        "asset": asset.symbol,
        "amount_crypto": str(crypto),
        "fiat_currency": fiat,
        "amount_fiat": str(fiat_amount),
        "amount_usdt_cost": str(usdt_cost),
        "amount_usdt_gas": str(usdt_gas),
        "amount_usdt_margin": str(usdt_margin),
        "amount_usdt_charged": str(usdt_charged),
        "amount_fiat_cost": str(fiat_cost),
        "amount_fiat_gas": str(fiat_gas),
        "amount_fiat_margin": str(fiat_margin),
        "margin_percent": margin,
        "expires_at": expires_at.isoformat(),
        "mexc": market.snapshot(),
    }


def serialize_quote_public(quote: dict[str, Any]) -> dict[str, Any]:
    """Frontend-facing quote: amounts + expiry only (no exchange / margin internals)."""
    return {
        "amount_crypto": quote["amount_crypto"],
        "amount_fiat": quote["amount_fiat"],
        "fiat_currency": quote["fiat_currency"],
        "expires_at": quote["expires_at"],
    }


def _cancel_pending_order_locked(order: BuyOrder) -> None:
    """Cancel a pending_payment order (row must already be select_for_update'd)."""
    if order.status != BuyOrder.STATUS_PENDING_PAYMENT:
        return
    payment = order.payments.select_for_update(of=("self",)).order_by("-created_at").first()
    if payment and payment.status == Payment.STATUS_PENDING:
        payment.status = Payment.STATUS_CANCELLED
        payment.archived_payment_id = payment.payment_id
        payment.payment_id = None
        payment.save(update_fields=["status", "archived_payment_id", "payment_id", "updated_at"])
    order.status = BuyOrder.STATUS_CANCELLED
    order.save(update_fields=["status", "updated_at"])
    publish_user_event(
        order.user_id, ORDER_STATUS_CHANGED, data={"order_id": str(order.id), "status": order.status}
    )


def cancel_user_pending_orders(*, user: User) -> int:
    """One active (pending_payment) order per user — cancel the rest."""
    pending = list(
        BuyOrder.objects.select_for_update(of=("self",))
        .filter(user=user, status=BuyOrder.STATUS_PENDING_PAYMENT)
        .order_by("created_at")
    )
    for order in pending:
        _cancel_pending_order_locked(order)
    return len(pending)


@transaction.atomic
def create_buy_order(
    *,
    user: User,
    asset_symbol: str,
    fiat_currency: str,
    destination_address: str,
    idempotency_key: str,
    amount_crypto: Decimal | None = None,
    amount_fiat: Decimal | None = None,
) -> BuyOrder:
    key = (idempotency_key or "").strip()
    if not key or len(key) > 128:
        raise ClientError("INVALID_IDEMPOTENCY_KEY", "Idempotency key is required", 400)

    existing = BuyOrder.objects.filter(idempotency_key=key).first()
    if existing:
        if existing.user_id != user.id:
            raise ClientError("IDEMPOTENCY_CONFLICT", "Idempotency key already used", 409)
        return existing

    dest = validate_ton_address(destination_address)
    quote = build_quote(
        asset_symbol=asset_symbol,
        fiat_currency=fiat_currency,
        amount_crypto=amount_crypto,
        amount_fiat=amount_fiat,
    )
    asset = get_enabled_asset(quote["asset"])
    config = get_or_create_app_config()
    # Quote TTL only gates creation freshness; payment window is longer.
    quote_expires_at = timezone.now() + timedelta(seconds=resolve_quote_ttl_seconds(config))

    # Only one unpaid order at a time — supersede any previous pending ones.
    cancel_user_pending_orders(user=user)

    order = BuyOrder.objects.create(
        user=user,
        asset=asset,
        number=next_order_number(),
        status=BuyOrder.STATUS_PENDING_PAYMENT,
        amount_crypto=Decimal(quote["amount_crypto"]),
        destination_address=dest,
        fiat_currency=quote["fiat_currency"],
        amount_fiat=Decimal(quote["amount_fiat"]),
        amount_usdt_cost=Decimal(quote["amount_usdt_cost"]),
        amount_usdt_charged=Decimal(quote["amount_usdt_charged"]),
        margin_percent=int(quote["margin_percent"]),
        stonfi_raw=quote.get("mexc") or {},
        quote_expires_at=quote_expires_at,
        idempotency_key=key,
    )
    _create_pending_payment(order=order, config=config, idempotency_key=f"pay:{key}")
    publish_user_event(user.id, ORDER_STATUS_CHANGED, data={"order_id": str(order.id), "status": order.status})
    return order


def _pick_active_card() -> PaymentCard:
    card = PaymentCard.objects.order_by("id").first()
    if not card:
        raise ClientError("PAYMENT_CARD_UNAVAILABLE", "No payment card configured", 503)
    return card


def _assign_unique_amount_to_pay(*, base_uzs: int) -> tuple[Decimal, int]:
    """Pick amount_to_pay unique among pending card payments.

    Prefer the plain base amount (suffix 0). Only bump +1..+99 when that exact
    sum is already used by another active (pending) payment.
    """
    # Serialize assignment even when the pending set is empty.
    AppConfigSingleton.objects.select_for_update().get_or_create(singleton_key="default")
    pending = list(
        Payment.objects.select_for_update(of=("self",))
        .filter(
            status=Payment.STATUS_PENDING,
            provider=Payment.PROVIDER_CARD_TG,
            fiat_currency="UZS",
        )
    )
    used_amounts = {Decimal(p.amount_to_pay).quantize(FIAT_DECIMALS) for p in pending}
    for suffix in range(PAYMENT_SUFFIX_MIN, PAYMENT_SUFFIX_MAX + 1):
        candidate = Decimal(base_uzs + suffix).quantize(FIAT_DECIMALS)
        if candidate not in used_amounts:
            return candidate, suffix
    raise ClientError("PAYMENT_CAPACITY", "Too many open payments — try again shortly", 503)


def next_order_number() -> int:
    """Allocate the next public order number (race-safe under the create transaction)."""
    last = (
        BuyOrder.objects.select_for_update()
        .order_by("-number")
        .values_list("number", flat=True)
        .first()
    )
    return int(last or 0) + 1


def _create_pending_payment(*, order: BuyOrder, config: AppConfigSingleton, idempotency_key: str) -> Payment:
    if order.fiat_currency.upper() != "UZS":
        raise ClientError("PAYMENT_UNAVAILABLE", "Card payments are only available for UZS right now", 400)

    card = _pick_active_card()
    base_uzs = int(Decimal(order.amount_fiat).to_integral_value(rounding=ROUND_CEILING))
    if base_uzs <= 0:
        raise ClientError("INVALID_AMOUNT", "Amount too small", 400)
    amount_to_pay, payment_id = _assign_unique_amount_to_pay(base_uzs=base_uzs)
    return Payment.objects.create(
        order=order,
        provider=Payment.PROVIDER_CARD_TG,
        status=Payment.STATUS_PENDING,
        fiat_currency=order.fiat_currency,
        amount_fiat=order.amount_fiat,
        amount_to_pay=amount_to_pay,
        payment_id=payment_id,
        card=card,
        expires_at=None,
        idempotency_key=idempotency_key,
    )


def serialize_payment(payment: Payment | None) -> dict[str, Any] | None:
    """Pay UI needs amount_to_pay + full card number for copy-to-clipboard."""
    if not payment:
        return None
    card = payment.card
    return {
        "amount_to_pay": str(payment.amount_to_pay),
        "fiat_currency": payment.fiat_currency,
        "card": (
            {
                "number": card.number,
                "holder_name": card.holder_name,
                "last4": card.last4,
            }
            if card
            else None
        ),
    }


def serialize_order(order: BuyOrder) -> dict[str, Any]:
    """Fields the Mini App actually renders — no treasury / chain / margin internals."""
    payment = order.payments.select_related("card").order_by("-created_at").first()
    return {
        "id": str(order.id),
        "number": order.number,
        "status": order.status,
        "asset": order.asset.symbol,
        "amount_crypto": str(order.amount_crypto),
        "destination_address": order.destination_address,
        "fiat_currency": order.fiat_currency,
        "amount_fiat": str(order.amount_fiat),
        "failure_reason": order.failure_reason,
        "failure_code": order.failure_code or "",
        "created_at": order.created_at.isoformat(),
        "can_pay": order.status == BuyOrder.STATUS_PENDING_PAYMENT
        and (payment is None or payment.status == Payment.STATUS_PENDING),
        "can_cancel": order.status == BuyOrder.STATUS_PENDING_PAYMENT
        and (payment is None or payment.status == Payment.STATUS_PENDING),
        "payment": serialize_payment(payment),
    }


@transaction.atomic
def cancel_buy_order(*, user: User, order_id: str) -> BuyOrder:
    order = (
        BuyOrder.objects.select_for_update()
        .select_related("asset")
        .filter(id=order_id, user=user)
        .first()
    )
    if not order:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
    if order.status != BuyOrder.STATUS_PENDING_PAYMENT:
        raise ClientError("ORDER_NOT_CANCELLABLE", "Order cannot be cancelled", 400)

    _cancel_pending_order_locked(order)
    return order


@transaction.atomic
def mock_pay_order(*, user: User, order_id: str, idempotency_key: str = "") -> BuyOrder:
    if not settings.DEBUG:
        raise ClientError("PAYMENT_UNAVAILABLE", "Mock payments are disabled", 410)

    order = BuyOrder.objects.select_for_update().select_related("asset").filter(id=order_id, user=user).first()
    if not order:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)

    if order.status == BuyOrder.STATUS_COMPLETED:
        return order
    if order.status in {BuyOrder.STATUS_PAID, BuyOrder.STATUS_SWAPPING, BuyOrder.STATUS_SENDING}:
        return order
    if order.status != BuyOrder.STATUS_PENDING_PAYMENT:
        raise ClientError("ORDER_NOT_PAYABLE", "Order cannot be paid in its current state", 400)

    payment = order.payments.select_for_update(of=("self",)).order_by("-created_at").first()
    if not payment:
        raise ClientError("PAYMENT_NOT_FOUND", "Payment not found", 404)

    _mark_order_paid(
        order=order,
        payment=payment,
        provider_ref=f"mock_{(idempotency_key or secrets.token_hex(8))[:32]}",
        metadata={"mock": True},
    )
    return order


def _mark_order_paid(
    *,
    order: BuyOrder,
    payment: Payment,
    provider_ref: str,
    metadata: dict | None = None,
) -> None:
    now = timezone.now()
    payment.status = Payment.STATUS_SUCCEEDED
    payment.provider_ref = provider_ref[:128]
    payment.succeeded_at = now
    payment.archived_payment_id = payment.payment_id
    payment.payment_id = None
    payment.metadata = {**(payment.metadata or {}), **(metadata or {})}
    payment.save(
        update_fields=[
            "status",
            "provider_ref",
            "succeeded_at",
            "archived_payment_id",
            "payment_id",
            "metadata",
            "updated_at",
        ]
    )
    order.status = BuyOrder.STATUS_PAID
    order.paid_at = now
    order.save(update_fields=["status", "paid_at", "updated_at"])

    # Fiat intake on platform ledger (idempotent) — linked to order + payment.
    apply_treasury_entry(
        entry_type=TreasuryLedgerEntry.CREDIT,
        amount=payment.amount_to_pay,
        reason="fiat_card_payment",
        idempotency_key=f"fiat_payment:{payment.id}",
        asset_symbol=payment.fiat_currency.upper(),
        order=order,
        metadata={
            "order_id": str(order.id),
            "payment_id": str(payment.id),
            "provider": payment.provider,
            "user_id": order.user_id,
        },
    )
    publish_user_event(
        order.user_id, ORDER_STATUS_CHANGED, data={"order_id": str(order.id), "status": order.status}
    )


@transaction.atomic
def confirm_card_payment_match(
    *,
    amount: Decimal,
    card_last4: str,
    raw_text: str = "",
    telegram_message_id: int | None = None,
    source: str = "humo_bot",
) -> Payment | None:
    """Match scraped HUMO notification to a pending payment (exact amount + last4)."""
    amount = Decimal(amount).quantize(FIAT_DECIMALS)
    last4 = (card_last4 or "").strip()
    if not last4 or len(last4) != 4:
        return None

    # Deduplicate Telegram message.
    if telegram_message_id is not None:
        existing_event = PaymentEvent.objects.filter(source=source, telegram_message_id=telegram_message_id).first()
        if existing_event:
            return existing_event.payment if existing_event.matched else None

    # Match any active pending payment with this exact amount (uniqueness is
    # enforced at create). No time window — scraper backfills from order create.
    candidates = (
        Payment.objects.select_for_update(of=("self",))
        .select_related("order", "card", "order__user", "order__asset")
        .filter(
            status=Payment.STATUS_PENDING,
            provider=Payment.PROVIDER_CARD_TG,
            fiat_currency="UZS",
            amount_to_pay=amount,
            order__status=BuyOrder.STATUS_PENDING_PAYMENT,
        )
        .order_by("created_at")
    )

    matched: Payment | None = None
    for payment in candidates:
        card_l4 = (payment.card.last4 if payment.card_id else "") or ""
        if card_l4 and card_l4 != last4:
            continue
        matched = payment
        break

    event = PaymentEvent.objects.create(
        payment=matched,
        order=matched.order if matched else None,
        source=source,
        telegram_message_id=telegram_message_id,
        raw_text=(raw_text or "")[:4000],
        parsed_amount=amount,
        parsed_card_last4=last4,
        matched=bool(matched),
        metadata={},
    )

    if not matched:
        logger.info("payment_unmatched amount=%s last4=%s event=%s", amount, last4, event.id)
        return None

    _mark_order_paid(
        order=matched.order,
        payment=matched,
        provider_ref=f"humo:{telegram_message_id or event.id}",
        metadata={"payment_event_id": str(event.id), "card_last4": last4},
    )
    return matched


def _transfer_with_hash(order: BuyOrder, *, kind: str) -> OnChainTransfer | None:
    """Return a transfer that must never be re-broadcast (has a non-empty tx_hash)."""
    return (
        OnChainTransfer.objects.filter(
            order=order,
            kind=kind,
            status__in=[
                OnChainTransfer.STATUS_SUBMITTED,
                OnChainTransfer.STATUS_CONFIRMED,
                OnChainTransfer.STATUS_DRY_RUN,
            ],
        )
        .exclude(tx_hash="")
        .order_by("-created_at")
        .first()
    )


def _payout_already_sent(order: BuyOrder) -> OnChainTransfer | None:
    return _transfer_with_hash(order, kind=OnChainTransfer.KIND_PAYOUT)


def _swap_already_sent(order: BuyOrder) -> OnChainTransfer | None:
    return _transfer_with_hash(order, kind=OnChainTransfer.KIND_SWAP)


def _record_broadcast_hash(
    *,
    order_id: str,
    kind: str,
    tx_hash: str,
    order_field: str,
) -> None:
    """Persist broadcast hash in its own commit so crash/retry cannot re-broadcast."""
    tx_hash = (tx_hash or "").strip()
    if not tx_hash:
        return
    with transaction.atomic():
        order = BuyOrder.objects.select_for_update().filter(id=order_id).first()
        if not order:
            return
        setattr(order, order_field, tx_hash)
        order.save(update_fields=[order_field, "updated_at"])
        key = f"{'swap' if kind == OnChainTransfer.KIND_SWAP else 'payout'}:{order.id}"
        OnChainTransfer.objects.filter(idempotency_key=key).update(
            tx_hash=tx_hash,
            status=OnChainTransfer.STATUS_SUBMITTED,
            updated_at=timezone.now(),
        )


def _mark_order_failed(order: BuyOrder, *, code: str, reason: str) -> None:
    order.status = BuyOrder.STATUS_FAILED
    order.failed_at = timezone.now()
    order.failure_code = (code or "FULFILLMENT_FAILED")[:64]
    order.failure_reason = (reason or "Fulfillment failed")[:255]
    order.save(update_fields=["status", "failed_at", "failure_reason", "failure_code", "updated_at"])
    publish_user_event(
        order.user_id,
        ORDER_STATUS_CHANGED,
        data={
            "order_id": str(order.id),
            "status": order.status,
            "failure_code": order.failure_code,
            "failure_reason": order.failure_reason,
        },
    )
    try:
        from .ops_alerts import enqueue_order_failed_alert

        enqueue_order_failed_alert(order)
    except Exception:  # noqa: BLE001
        logger.exception("Failed to enqueue ops alert for order %s", order.id)


def _complete_order_from_transfers(
    order: BuyOrder,
    *,
    dry_run: bool,
    swap_tx: str,
    payout_tx: str,
) -> dict[str, Any]:
    order.status = BuyOrder.STATUS_COMPLETED
    order.completed_at = timezone.now()
    order.swap_tx_hash = swap_tx or order.swap_tx_hash
    order.payout_tx_hash = payout_tx or order.payout_tx_hash
    order.failure_reason = ""
    order.failure_code = ""
    order.dry_run = dry_run
    order.save(
        update_fields=[
            "status",
            "swap_tx_hash",
            "payout_tx_hash",
            "completed_at",
            "failure_reason",
            "failure_code",
            "dry_run",
            "updated_at",
        ]
    )
    publish_user_event(
        order.user_id,
        ORDER_STATUS_CHANGED,
        data={"order_id": str(order.id), "status": order.status, "dry_run": order.dry_run},
    )
    return {
        "ok": True,
        "status": order.status,
        "dry_run": order.dry_run,
        "swap_tx_hash": order.swap_tx_hash,
        "payout_tx_hash": order.payout_tx_hash,
    }


@transaction.atomic
def admin_process_order(*, order_id: str) -> dict[str, Any]:
    """Admin: mark pending order paid (no card scrape) and enqueue fulfill."""
    order = (
        BuyOrder.objects.select_for_update()
        .select_related("asset", "user")
        .filter(id=order_id)
        .first()
    )
    if not order:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
    if order.status == BuyOrder.STATUS_COMPLETED:
        return {"ok": True, "status": order.status, "queued": False, "already_done": True}
    sent = _payout_already_sent(order)
    if sent:
        # Never re-broadcast — just reconcile completed if needed.
        return _complete_order_from_transfers(
            order,
            dry_run=sent.status == OnChainTransfer.STATUS_DRY_RUN,
            swap_tx=order.swap_tx_hash,
            payout_tx=sent.tx_hash,
        )

    if order.status == BuyOrder.STATUS_PENDING_PAYMENT:
        payment = order.payments.select_for_update(of=("self",)).order_by("-created_at").first()
        if not payment:
            raise ClientError("PAYMENT_NOT_FOUND", "Payment not found", 404)
        _mark_order_paid(
            order=order,
            payment=payment,
            provider_ref=f"admin:process:{order.id.hex[:12]}",
            metadata={"admin_process": True},
        )
    elif order.status == BuyOrder.STATUS_FAILED:
        # Allow admin retry only when chain payout was never claimed.
        order.status = BuyOrder.STATUS_PAID
        order.failed_at = None
        order.failure_reason = ""
        order.failure_code = ""
        order.save(
            update_fields=["status", "failed_at", "failure_reason", "failure_code", "updated_at"]
        )
        publish_user_event(
            order.user_id, ORDER_STATUS_CHANGED, data={"order_id": str(order.id), "status": order.status}
        )
    elif order.status not in {
        BuyOrder.STATUS_PAID,
        BuyOrder.STATUS_SWAPPING,
        BuyOrder.STATUS_SENDING,
    }:
        raise ClientError("ORDER_NOT_PAYABLE", "Order cannot be processed in its current state", 400)

    from .tasks import fulfill_buy_order

    fulfill_buy_order.delay(str(order.id))
    return {"ok": True, "status": order.status, "queued": True}


def fulfill_order(order_id: str) -> dict[str, Any]:
    """JIT via MEXC: market buy GRAMUSDT, withdraw GRAM to the user.

    Money-safety:
    - prepare phase commits trade/withdraw claims before anything hits MEXC
    - each MEXC id (trade order id / withdraw id) is committed immediately
      (own transaction) so retries never re-buy or re-withdraw
    - dry-run is not allowed to mark paid orders COMPLETED
    - COMPLETED only after MEXC withdraw history reports SUCCESS
    """
    prepared = _fulfill_prepare(order_id)
    if prepared.get("done"):
        return prepared["result"]
    if not prepared.get("ok"):
        return {"ok": False, "error": prepared.get("error", "prepare_failed")}

    from . import mexc_executor

    order_id_str = str(prepared["order_id"])
    try:
        result = mexc_executor.execute_buy_and_withdraw(
            order=prepared["order"],
            plan=prepared["plan"],
            need_usdt=prepared["need_usdt"],
            existing_trade_id=prepared.get("existing_trade_id") or "",
            existing_withdraw_id=prepared.get("existing_withdraw_id") or "",
            on_trade_submitted=lambda h: _record_broadcast_hash(
                order_id=order_id_str,
                kind=OnChainTransfer.KIND_SWAP,
                tx_hash=h,
                order_field="swap_tx_hash",
            ),
            on_withdraw_submitted=lambda h: _record_broadcast_hash(
                order_id=order_id_str,
                kind=OnChainTransfer.KIND_PAYOUT,
                tx_hash=h,
                order_field="payout_tx_hash",
            ),
        )
    except ClientError as exc:
        with transaction.atomic():
            order = BuyOrder.objects.select_for_update().filter(id=order_id_str).first()
            if order and order.status != BuyOrder.STATUS_COMPLETED:
                # Keep recoverable if a broadcast hash was already persisted.
                if _swap_already_sent(order) or _payout_already_sent(order):
                    logger.warning(
                        "fulfill_partial order=%s code=%s — hash saved, not marking failed",
                        order.id,
                        exc.code,
                    )
                    return {"ok": False, "error": exc.code, "partial": True}
                _mark_order_failed(order, code=exc.code, reason=exc.client_message)
        logger.warning("fulfill_failed order=%s code=%s", order_id_str, exc.code)
        return {"ok": False, "error": exc.code}
    except Exception:  # noqa: BLE001
        with transaction.atomic():
            order = BuyOrder.objects.select_for_update().filter(id=order_id_str).first()
            if order and order.status != BuyOrder.STATUS_COMPLETED:
                if _swap_already_sent(order) or _payout_already_sent(order):
                    logger.exception("fulfill_partial_crash order=%s", order.id)
                    return {"ok": False, "error": "internal", "partial": True}
                _mark_order_failed(order, code="FULFILLMENT_FAILED", reason="Fulfillment failed")
        logger.exception("fulfill_crashed order=%s", order_id_str)
        return {"ok": False, "error": "internal"}

    with transaction.atomic():
        order = (
            BuyOrder.objects.select_for_update()
            .select_related("asset", "user")
            .filter(id=order_id_str)
            .first()
        )
        if not order:
            return {"ok": False, "error": "not_found"}
        if order.status == BuyOrder.STATUS_COMPLETED:
            return {"ok": True, "status": order.status, "dry_run": order.dry_run}

        swap_tx = (result.get("swap_tx_hash") or order.swap_tx_hash or "").strip()
        payout_tx = (result.get("payout_tx_hash") or order.payout_tx_hash or "").strip()
        OnChainTransfer.objects.filter(idempotency_key=f"swap:{order.id}").update(
            tx_hash=swap_tx,
            status=OnChainTransfer.STATUS_CONFIRMED,
            metadata=result,
            updated_at=timezone.now(),
        )
        OnChainTransfer.objects.filter(idempotency_key=f"payout:{order.id}").update(
            tx_hash=payout_tx,
            status=OnChainTransfer.STATUS_CONFIRMED,
            metadata=result,
            updated_at=timezone.now(),
        )
        return _complete_order_from_transfers(
            order,
            dry_run=False,
            swap_tx=swap_tx,
            payout_tx=payout_tx,
        )


def execution_enabled() -> bool:
    """Kill-switch: admin can block live fulfillment via the wallet toggle."""
    wallet = get_wallet()
    if wallet is None:
        return True
    return bool(wallet.swap_execution_enabled)


def _mexc_plan_for_order(order: BuyOrder) -> dict[str, Any]:
    """Deterministic execution plan (buy qty / withdraw amount) for one order.

    Uses the persisted quote snapshot when present so a resumed order keeps the
    exact same amounts; falls back to live MEXC config for legacy orders.
    """
    snapshot = order.stonfi_raw if isinstance(order.stonfi_raw, dict) else {}
    if snapshot.get("provider") == "mexc":
        fee = Decimal(str(snapshot.get("withdraw_fee_ton") or "0"))
        network = str(snapshot.get("withdraw_network") or "")
        step = Decimal(str(snapshot.get("base_step") or "0.000000001"))
    else:
        withdraw_config = mexc.get_gram_withdraw_config()
        info = mexc.get_symbol_info(mexc.GRAM_SYMBOL)
        fee = withdraw_config.fee
        network = withdraw_config.network
        step = Decimal(str(info.get("base_step") or "0.000000001"))
    # User receives exactly amount_crypto: MEXC deducts the fee from the
    # withdrawal amount, so we withdraw (and buy) amount + fee.
    withdraw_amount = (Decimal(order.amount_crypto) + fee).quantize(GRAM_DECIMALS, rounding=ROUND_CEILING)
    buy_qty = mexc.quantize_up(withdraw_amount, step)
    return {
        "symbol": mexc.GRAM_SYMBOL,
        "coin": mexc.GRAM_COIN,
        "network": network,
        "withdraw_fee_ton": str(fee),
        "withdraw_amount": str(withdraw_amount),
        "buy_qty": str(buy_qty),
    }


def _fulfill_prepare(order_id: str) -> dict[str, Any]:
    """Commit cost, treasury debit, and empty trade/withdraw claims before touching MEXC."""
    with transaction.atomic():
        order = (
            BuyOrder.objects.select_for_update()
            .select_related("asset", "user")
            .filter(id=order_id)
            .first()
        )
        if not order:
            return {"ok": False, "error": "not_found"}
        if order.status == BuyOrder.STATUS_COMPLETED:
            return {
                "ok": True,
                "done": True,
                "result": {"ok": True, "status": order.status, "dry_run": order.dry_run},
            }

        already_payout = _payout_already_sent(order)
        if already_payout:
            result = _complete_order_from_transfers(
                order,
                dry_run=False,
                swap_tx=order.swap_tx_hash,
                payout_tx=already_payout.tx_hash,
            )
            return {"ok": True, "done": True, "result": result}

        if order.status not in {
            BuyOrder.STATUS_PAID,
            BuyOrder.STATUS_SWAPPING,
            BuyOrder.STATUS_SENDING,
        }:
            return {"ok": False, "error": f"bad_status:{order.status}"}

        if not mexc.is_configured() or not execution_enabled():
            _mark_order_failed(
                order,
                code="LIVE_EXECUTION_REQUIRED",
                reason="Live execution is disabled or MEXC API keys are not configured",
            )
            return {"ok": False, "error": "LIVE_EXECUTION_REQUIRED"}

        order.dry_run = False
        order.status = BuyOrder.STATUS_SWAPPING
        order.save(update_fields=["status", "dry_run", "updated_at"])
        publish_user_event(
            order.user_id, ORDER_STATUS_CHANGED, data={"order_id": str(order.id), "status": order.status}
        )

        try:
            # Resume path: trade already submitted — keep stored cost, never re-price.
            existing_trade = _swap_already_sent(order)
            existing_withdraw = _payout_already_sent(order)
            if existing_trade:
                need_usdt = Decimal(order.amount_usdt_cost or 0)
            else:
                market = load_mexc_market()
                # Full exchange spend: user's GRAM + house-paid withdraw fee.
                need_usdt = market.cost_usdt(order.amount_crypto) + market.gas_usdt()
                if need_usdt > Decimal(order.amount_usdt_charged):
                    raise ClientError(
                        "COST_EXCEEDED",
                        "Market moved — order cannot be filled without a loss",
                        409,
                    )
                order.stonfi_raw = market.snapshot()
                order.amount_usdt_cost = need_usdt
                order.save(update_fields=["stonfi_raw", "amount_usdt_cost", "updated_at"])

            if need_usdt <= 0:
                raise ClientError("INVALID_AMOUNT", "Missing exchange cost for fulfillment", 400)

            plan = _mexc_plan_for_order(order)

            treasury_row = apply_treasury_entry(
                entry_type=TreasuryLedgerEntry.DEBIT,
                amount=need_usdt,
                reason="mexc_jit_buy",
                idempotency_key=f"mexc_swap:{order.id}",
                order=order,
                metadata={
                    "asset": order.asset.symbol,
                    "amount_crypto": str(order.amount_crypto),
                    "buy_qty": plan["buy_qty"],
                    "withdraw_amount": plan["withdraw_amount"],
                },
            )

            order.status = BuyOrder.STATUS_SENDING
            order.save(update_fields=["status", "updated_at"])
            publish_user_event(
                order.user_id, ORDER_STATUS_CHANGED, data={"order_id": str(order.id), "status": order.status}
            )

            swap_claim, _ = OnChainTransfer.objects.get_or_create(
                idempotency_key=f"swap:{order.id}",
                defaults={
                    "order": order,
                    "kind": OnChainTransfer.KIND_SWAP,
                    "status": OnChainTransfer.STATUS_SUBMITTED,
                    "asset_symbol": "USDT",
                    "amount": need_usdt,
                    "from_address": "mexc:spot",
                    "to_address": f"mexc:{plan['symbol']}",
                    "tx_hash": (order.swap_tx_hash or ""),
                    "treasury_entry": treasury_row,
                    "metadata": {"claim": True, "provider": "mexc"},
                },
            )
            payout_claim, _ = OnChainTransfer.objects.get_or_create(
                idempotency_key=f"payout:{order.id}",
                defaults={
                    "order": order,
                    "kind": OnChainTransfer.KIND_PAYOUT,
                    "status": OnChainTransfer.STATUS_SUBMITTED,
                    "asset_symbol": order.asset.symbol,
                    "amount": order.amount_crypto,
                    "from_address": "mexc:spot",
                    "to_address": order.destination_address,
                    "tx_hash": "",
                    "treasury_entry": treasury_row,
                    "metadata": {"claim": True, "provider": "mexc"},
                },
            )
            if payout_claim.tx_hash:
                result = _complete_order_from_transfers(
                    order,
                    dry_run=False,
                    swap_tx=order.swap_tx_hash or swap_claim.tx_hash,
                    payout_tx=payout_claim.tx_hash,
                )
                return {"ok": True, "done": True, "result": result}

            # Detach model instances for use after this atomic block commits.
            return {
                "ok": True,
                "done": False,
                "order_id": order.id,
                "order": order,
                "plan": plan,
                "need_usdt": need_usdt,
                "existing_trade_id": (swap_claim.tx_hash or order.swap_tx_hash or ""),
                "existing_withdraw_id": (payout_claim.tx_hash or order.payout_tx_hash or ""),
            }
        except ClientError as exc:
            _mark_order_failed(order, code=exc.code, reason=exc.client_message)
            logger.warning("fulfill_prepare_failed order=%s code=%s", order.id, exc.code)
            return {"ok": False, "error": exc.code}
        except Exception:  # noqa: BLE001
            _mark_order_failed(order, code="FULFILLMENT_FAILED", reason="Fulfillment failed")
            logger.exception("fulfill_prepare_crashed order=%s", order.id)
            return {"ok": False, "error": "internal"}
