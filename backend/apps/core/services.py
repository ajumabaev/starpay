import logging
import re
import secrets
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from typing import Any

from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from .domain_events import ORDER_STATUS_CHANGED, WALLET_BALANCE_CHANGED
from .event_bus import publish_user_event, schedule_ops_order_changed
from .exceptions import ClientError
from .fx import get_usd_uzs_rate
from django.conf import settings

from .models import (
    Account,
    AppConfigSingleton,
    Asset,
    BuyOrder,
    OnChainTransfer,
    PartnerCard,
    Payment,
    PaymentCard,
    PaymentEvent,
    ReferralLink,
    StarsPackage,
    TreasuryLedgerEntry,
    User,
    Wallet,
    WalletLedgerEntry,
)
from . import fragment_broadcast, fragment_client

logger = logging.getLogger(__name__)

FIAT_DECIMALS = Decimal("0.01")
USDT_DECIMALS = Decimal("0.000001")
# 0 = use base fiat amount as-is; 1..99 only when that amount is already taken
# by another pending payment (must stay unique among active card payments).
PAYMENT_SUFFIX_MIN = 0
PAYMENT_SUFFIX_MAX = 99
PAYMENT_TTL_SECONDS = 3600
DEFAULT_QUOTE_TTL_SECONDS = 60
DEFAULT_STARS_ASSET = "STARS"
DEFAULT_PREMIUM_ASSET = "PREMIUM"
DEFAULT_GIFTS_ASSET = "GIFTS"
DEFAULT_NFT_ASSET = "NFT"
PRODUCT_STARS = "stars"
PRODUCT_PREMIUM = "premium"
PRODUCT_GIFTS = "gifts"
PRODUCT_NFT = "nft"
FRAGMENT_PREMIUM_MONTHS = frozenset({3, 6, 12})
SHOP_PREMIUM_MONTHS = frozenset({1, 3, 6, 12})
MANUAL_PREMIUM_MONTHS = 1
PREMIUM_USD_FIELDS = {
    1: "premium_usd_price_1",
    3: "premium_usd_price_3",
    6: "premium_usd_price_6",
    12: "premium_usd_price_12",
}
PREMIUM_UZS_FIELDS = {
    1: "premium_uzs_price_1",
    3: "premium_uzs_price_3",
    6: "premium_uzs_price_6",
    12: "premium_uzs_price_12",
}


def normalize_buy_margin_percent(value: int | None) -> int:
    """Admin stores markup points: 3 = +3%. Legacy values ≥100 (103) are converted."""
    raw = int(value if value is not None else 3)
    if raw >= 100:
        raw = raw - 100
    return max(0, min(raw, 100))


def buy_margin_for_product(config: AppConfigSingleton | None, product: str) -> int:
    """Per-product markup from App Config (Stars / Premium / Gifts / NFT)."""
    cfg = config or get_or_create_app_config()
    if product == PRODUCT_PREMIUM:
        return normalize_buy_margin_percent(getattr(cfg, "buy_margin_percent_premium", None))
    if product == PRODUCT_GIFTS:
        return normalize_buy_margin_percent(getattr(cfg, "buy_margin_percent_gifts", None))
    if product == PRODUCT_NFT:
        return normalize_buy_margin_percent(getattr(cfg, "buy_margin_percent_nft", None))
    return normalize_buy_margin_percent(getattr(cfg, "buy_margin_percent", None))


def apply_buy_margin(usdt_cost: Decimal, margin_percent: int) -> Decimal:
    """Charge full exchange cost plus markup so the house does not sell at a loss."""
    margin = normalize_buy_margin_percent(margin_percent)
    cost = Decimal(usdt_cost).quantize(USDT_DECIMALS, rounding=ROUND_CEILING)
    if cost <= 0:
        return cost
    charged = (cost * Decimal(100 + margin) / Decimal(100)).quantize(USDT_DECIMALS, rounding=ROUND_CEILING)
    return charged


def parse_volume_discount_tiers(raw) -> list[tuple[int, Decimal]]:
    """Normalize admin JSON tiers to sorted (min_qty, percent) pairs."""
    if not raw:
        return []
    if isinstance(raw, str):
        import json

        try:
            raw = json.loads(raw.strip() or "[]")
        except (TypeError, ValueError, json.JSONDecodeError):
            return []
    if not isinstance(raw, list):
        return []
    out: list[tuple[int, Decimal]] = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        try:
            min_qty = int(row.get("min_qty") if "min_qty" in row else row.get("min"))
            percent = Decimal(str(row.get("percent") if "percent" in row else row.get("discount") or "0"))
        except (TypeError, ValueError, ArithmeticError):
            continue
        if min_qty <= 0:
            continue
        percent = max(Decimal("0"), min(percent, Decimal("50")))
        out.append((min_qty, percent))
    out.sort(key=lambda item: item[0])
    return out


def nice_volume_percent_step(max_percent: Decimal) -> Decimal:
    """Pick a clean step (prefer 0.5) for spreading 0 → max across packages."""
    max_pct = max(Decimal("0"), min(Decimal(max_percent), Decimal("50")))
    if max_pct <= 0:
        return Decimal("0.5")
    for step in (Decimal("0.5"), Decimal("1"), Decimal("0.25"), Decimal("0.1")):
        # Step fits the max exactly or leaves a short remainder that still looks clean.
        if (max_pct % step) == 0:
            return step
    return Decimal("0.5")


def build_auto_stars_volume_tiers(
    max_percent: Decimal | int | str | None,
    quantities: list[int] | None = None,
) -> list[tuple[int, Decimal]]:
    """Spread a positive floor %% → max% across Stars package quantities.

    Every package gets a discount: smallest gets ``step`` (or ``max`` when they
    coincide); largest gets ``max_percent``. Intermediate packages are linearly
    interpolated then snapped to the step (default preference: 0.5).
    """
    try:
        max_pct = Decimal(str(max_percent if max_percent is not None else "0"))
    except (ArithmeticError, ValueError, TypeError):
        max_pct = Decimal("0")
    max_pct = max(Decimal("0"), min(max_pct, Decimal("50")))
    if max_pct <= 0:
        return []

    if quantities is None:
        quantities = [int(item["quantity"]) for item in list_stars_packages()]
    qtys = sorted({int(q) for q in quantities if int(q) > 0})
    if not qtys:
        return []

    step = nice_volume_percent_step(max_pct)
    # Floor is the step so no package sits at 0%; if max is tiny, everyone gets max.
    min_pct = min(step, max_pct)
    n = len(qtys)
    out: list[tuple[int, Decimal]] = []
    for i, qty in enumerate(qtys):
        if n == 1:
            pct = max_pct
        elif i == n - 1:
            pct = max_pct
        elif i == 0:
            pct = min_pct
        else:
            raw = min_pct + (Decimal(i) / Decimal(n - 1)) * (max_pct - min_pct)
            units = (raw / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            pct = (units * step).quantize(Decimal("0.01"))
            pct = max(min_pct, min(pct, max_pct))
        out.append((qty, pct))
    # Guarantee monotonic non-decreasing percents (rounding can dip).
    best = Decimal("0")
    fixed: list[tuple[int, Decimal]] = []
    for qty, pct in out:
        if pct < best:
            pct = best
        best = pct
        fixed.append((qty, pct))
    if fixed:
        q_last, _ = fixed[-1]
        fixed[-1] = (q_last, max_pct)
        # After monotonic fix, re-assert every package stays > 0 when max > 0.
        q0, p0 = fixed[0]
        if p0 <= 0:
            fixed[0] = (q0, min_pct)
    return fixed


def stars_volume_tiers_for_config(cfg: AppConfigSingleton | None) -> list[tuple[int, Decimal]]:
    """Auto tiers from max %% when set; otherwise legacy JSON list."""
    config = cfg or get_or_create_app_config()
    try:
        max_pct = Decimal(str(getattr(config, "stars_volume_max_percent", None) or "0"))
    except (ArithmeticError, ValueError, TypeError):
        max_pct = Decimal("0")
    if max_pct > 0:
        return build_auto_stars_volume_tiers(max_pct)
    return parse_volume_discount_tiers(getattr(config, "stars_volume_discounts", None))


def volume_discount_percent(
    config: AppConfigSingleton | None,
    product: str,
    quantity: int,
) -> Decimal:
    """Highest tier with min_qty <= quantity. Stars/Premium only."""
    cfg = config or get_or_create_app_config()
    qty = int(quantity or 0)
    if qty <= 0:
        return Decimal("0")
    if product == PRODUCT_STARS:
        tiers = stars_volume_tiers_for_config(cfg)
    elif product == PRODUCT_PREMIUM:
        tiers = parse_volume_discount_tiers(getattr(cfg, "premium_volume_discounts", None))
    else:
        return Decimal("0")
    best = Decimal("0")
    for min_qty, percent in tiers:
        if min_qty <= qty:
            best = percent
        else:
            break
    return best


def apply_volume_discount(usdt_charged: Decimal, percent: Decimal | int | str | None) -> Decimal:
    """Reduce charged USDT by volume percent (0–50)."""
    try:
        pct = Decimal(str(percent if percent is not None else "0"))
    except (ArithmeticError, ValueError, TypeError):
        pct = Decimal("0")
    pct = max(Decimal("0"), min(pct, Decimal("50")))
    charged = Decimal(usdt_charged).quantize(USDT_DECIMALS, rounding=ROUND_CEILING)
    if charged <= 0 or pct <= 0:
        return charged
    factor = (Decimal("100") - pct) / Decimal("100")
    return (charged * factor).quantize(USDT_DECIMALS, rounding=ROUND_CEILING)


def order_pending_ttl_minutes(config: AppConfigSingleton | None = None) -> int:
    cfg = config or get_or_create_app_config()
    try:
        value = int(getattr(cfg, "order_pending_ttl_minutes", None) or 30)
    except (TypeError, ValueError):
        value = 30
    return max(5, min(value, 24 * 60))


def _fixed_usd_per_star(config: AppConfigSingleton, product: str) -> Decimal | None:
    """Return fixed USD/star when that product's fixed mode is on; else None."""
    if product == PRODUCT_STARS and getattr(config, "buy_price_fixed_stars", False):
        return Decimal(getattr(config, "stars_usd_per_star", 0) or 0)
    if product == PRODUCT_GIFTS and getattr(config, "buy_price_fixed_gifts", False):
        return Decimal(getattr(config, "gifts_usd_per_star", 0) or 0)
    if product == PRODUCT_NFT and getattr(config, "buy_price_fixed_nft", False):
        return Decimal(getattr(config, "nft_usd_per_star", 0) or 0)
    return None


def validate_shop_premium_months(months: int) -> int:
    value = int(months)
    if value not in SHOP_PREMIUM_MONTHS:
        raise ClientError(
            "AMOUNT_OUT_OF_RANGE",
            "Premium duration must be 1, 3, 6, or 12 months",
            400,
        )
    return value


def is_manual_premium_months(months: int) -> bool:
    return int(months or 0) == MANUAL_PREMIUM_MONTHS


def is_manual_premium_order(order: BuyOrder) -> bool:
    meta = order.metadata if isinstance(order.metadata, dict) else {}
    product = str(meta.get("product_type") or "").strip().lower()
    if product and product != PRODUCT_PREMIUM:
        return False
    try:
        qty = int(meta.get("quantity") or order.quantity or 0)
    except (TypeError, ValueError):
        qty = 0
    if not product:
        try:
            product = asset_product_type(order.asset)
        except Exception:  # noqa: BLE001
            product = ""
    return product == PRODUCT_PREMIUM and is_manual_premium_months(qty)


def premium_one_month_priced(config: AppConfigSingleton | None = None) -> bool:
    cfg = config or get_or_create_app_config()
    uzs = Decimal(getattr(cfg, "premium_uzs_price_1", 0) or 0)
    usd = Decimal(getattr(cfg, "premium_usd_price_1", 0) or 0)
    return uzs > 0 or usd > 0


def shop_premium_months(config: AppConfigSingleton | None = None) -> list[int]:
    months = [3, 6, 12]
    if premium_one_month_priced(config):
        months.insert(0, 1)
    return months


def _manual_premium_usd(config: AppConfigSingleton) -> Decimal | None:
    usd = Decimal(getattr(config, "premium_usd_price_1", 0) or 0)
    if usd > 0:
        return usd
    uzs = Decimal(getattr(config, "premium_uzs_price_1", 0) or 0)
    if uzs <= 0:
        return None
    rate = get_usd_uzs_rate(config.usd_uzs_rate)
    if rate <= 0:
        return None
    return (uzs / rate).quantize(USDT_DECIMALS, rounding=ROUND_CEILING)


def _fixed_premium_usd(config: AppConfigSingleton, months: int) -> Decimal | None:
    """Fixed USD for a Premium term when mode is on and that term is priced (> 0).

    A zero term is treated as unset so quote falls back to margin on Fragment cost
    instead of raising QUOTE_UNAVAILABLE for only that duration (e.g. empty 12 mo).
    1 month is always admin-priced and never uses Fragment.
    """
    months_n = int(months)
    if is_manual_premium_months(months_n):
        return _manual_premium_usd(config)
    if not getattr(config, "buy_price_fixed_premium", False):
        return None
    field = PREMIUM_USD_FIELDS.get(months_n)
    if not field:
        return None
    value = Decimal(getattr(config, field, 0) or 0)
    return value if value > 0 else None


def _fixed_uzs_per_star(config: AppConfigSingleton, product: str) -> Decimal | None:
    """Return fixed UZS/star when that product's fixed mode is on and UZS > 0; else None."""
    if product == PRODUCT_STARS and getattr(config, "buy_price_fixed_stars", False):
        value = Decimal(getattr(config, "stars_uzs_per_star", 0) or 0)
        return value if value > 0 else None
    if product == PRODUCT_GIFTS and getattr(config, "buy_price_fixed_gifts", False):
        value = Decimal(getattr(config, "gifts_uzs_per_star", 0) or 0)
        return value if value > 0 else None
    if product == PRODUCT_NFT and getattr(config, "buy_price_fixed_nft", False):
        value = Decimal(getattr(config, "nft_uzs_per_star", 0) or 0)
        return value if value > 0 else None
    return None


def _fixed_premium_uzs(config: AppConfigSingleton, months: int) -> Decimal | None:
    months_n = int(months)
    if is_manual_premium_months(months_n):
        value = Decimal(getattr(config, "premium_uzs_price_1", 0) or 0)
        if value > 0:
            return value
        usd = _manual_premium_usd(config)
        if usd is None:
            return None
        rate = get_usd_uzs_rate(config.usd_uzs_rate)
        if rate <= 0:
            return None
        return (usd * rate).quantize(FIAT_DECIMALS, rounding=ROUND_HALF_UP)
    if not getattr(config, "buy_price_fixed_premium", False):
        return None
    field = PREMIUM_UZS_FIELDS.get(months_n)
    if not field:
        return None
    value = Decimal(getattr(config, field, 0) or 0)
    return value if value > 0 else None


def charge_uzs_for_product(
    config: AppConfigSingleton | None,
    product: str,
    *,
    quantity: int,
) -> Decimal | None:
    """Exact UZS retail (before discounts) when fixed UZS is configured; else None.

    Used so fiat quotes match admin UZS instead of USD × live FX drift.
    USDT charging still uses ``charge_usdt_for_product``.
    """
    cfg = config or get_or_create_app_config()
    if product == PRODUCT_PREMIUM:
        fixed = _fixed_premium_uzs(cfg, quantity)
        if fixed is None:
            return None
        return fixed.quantize(FIAT_DECIMALS, rounding=ROUND_HALF_UP)
    per_star = _fixed_uzs_per_star(cfg, product)
    if per_star is None:
        return None
    qty = max(int(quantity), 0)
    return (per_star * Decimal(qty)).quantize(FIAT_DECIMALS, rounding=ROUND_HALF_UP)


def apply_volume_discount_fiat(amount_fiat: Decimal, percent: Decimal | int | str | None) -> Decimal:
    """Same volume %% as USDT path, quantized to fiat decimals."""
    try:
        pct = Decimal(str(percent if percent is not None else "0"))
    except (ArithmeticError, ValueError, TypeError):
        pct = Decimal("0")
    pct = max(Decimal("0"), min(pct, Decimal("50")))
    return apply_fiat_percent_discount(amount_fiat, pct)


def apply_fiat_percent_discount(amount_fiat: Decimal, percent: Decimal | int | str | None) -> Decimal:
    """Reduce fiat by percent (subscription / generic). Half-up to 0.01."""
    try:
        pct = Decimal(str(percent if percent is not None else "0"))
    except (ArithmeticError, ValueError, TypeError):
        pct = Decimal("0")
    if pct < 0:
        pct = Decimal("0")
    charged = Decimal(amount_fiat).quantize(FIAT_DECIMALS, rounding=ROUND_HALF_UP)
    if charged <= 0 or pct <= 0:
        return charged
    return (charged * (Decimal("100") - pct) / Decimal("100")).quantize(
        FIAT_DECIMALS, rounding=ROUND_HALF_UP
    )


def charge_usdt_for_product(
    config: AppConfigSingleton | None,
    product: str,
    *,
    usdt_cost: Decimal,
    quantity: int,
) -> Decimal:
    """Retail USDT charged: fixed USD when enabled, otherwise margin on Fragment cost.

    ``quantity`` is Stars count for stars/gifts/nft, or Premium months (3/6/12).
    ``usdt_cost`` is always the Fragment/linear cost we pay (unchanged).
    """
    cfg = config or get_or_create_app_config()
    if product == PRODUCT_PREMIUM:
        if is_manual_premium_months(quantity):
            manual = _manual_premium_usd(cfg)
            if manual is None or manual <= 0:
                raise ClientError(
                    "QUOTE_UNAVAILABLE",
                    "1 month Premium price is not configured",
                    503,
                )
            return manual.quantize(USDT_DECIMALS, rounding=ROUND_CEILING)
        fixed = _fixed_premium_usd(cfg, quantity)
        if fixed is not None:
            if fixed <= 0:
                raise ClientError(
                    "QUOTE_UNAVAILABLE",
                    "Fixed Premium USD price is not configured",
                    503,
                )
            return fixed.quantize(USDT_DECIMALS, rounding=ROUND_CEILING)
    else:
        per_star = _fixed_usd_per_star(cfg, product)
        if per_star is not None:
            if per_star <= 0:
                raise ClientError(
                    "QUOTE_UNAVAILABLE",
                    "Fixed USD price per star is not configured",
                    503,
                )
            qty = max(int(quantity), 0)
            return (per_star * Decimal(qty)).quantize(USDT_DECIMALS, rounding=ROUND_CEILING)
    return apply_buy_margin(usdt_cost, buy_margin_for_product(cfg, product))


def usdt_budget_for_swap(usdt_charged: Decimal, margin_percent: int) -> Decimal:
    """Max USDT that can be spent on the exchange while keeping the configured markup."""
    margin = normalize_buy_margin_percent(margin_percent)
    budget = Decimal(usdt_charged)
    if budget <= 0:
        return budget
    return (budget * Decimal(100) / Decimal(100 + margin)).quantize(USDT_DECIMALS, rounding=ROUND_HALF_UP)


def resolve_quote_ttl_seconds(config: AppConfigSingleton | None = None) -> int:
    cfg = config or get_or_create_app_config()
    try:
        value = int(getattr(cfg, "quote_ttl_seconds", None) or DEFAULT_QUOTE_TTL_SECONDS)
    except (TypeError, ValueError):
        value = DEFAULT_QUOTE_TTL_SECONDS
    return max(15, min(value, 600))


def stars_bounds(asset: Asset | None = None) -> tuple[int, int]:
    row = asset or get_enabled_asset(DEFAULT_STARS_ASSET)
    lo = max(fragment_client.STARS_MIN, int(Decimal(row.min_buy_amount)))
    hi = min(fragment_client.STARS_MAX, int(Decimal(row.max_buy_amount)))
    if hi < lo:
        hi = lo
    return lo, hi


def list_stars_packages() -> list[dict[str, Any]]:
    lo, hi = stars_bounds()
    rows = StarsPackage.objects.filter(is_enabled=True).order_by("sort_order", "quantity")
    items = [
        {
            "quantity": int(row.quantity),
            "is_default": bool(row.is_default),
            "sort_order": int(row.sort_order),
        }
        for row in rows
        if lo <= int(row.quantity) <= hi
    ]
    if not items:
        # Fallback if admin cleared packages — still show a usable default chip.
        items = [{"quantity": lo, "is_default": True, "sort_order": 0}]
    if not any(item["is_default"] for item in items):
        items[0]["is_default"] = True
    return items


def get_or_create_app_config() -> AppConfigSingleton:
    config, _ = AppConfigSingleton.objects.get_or_create(singleton_key="default")
    return config


def get_account() -> Account | None:
    """Prefer the HUMO monitor account; fall back to any account."""
    row = Account.objects.filter(monitor_enabled=True).order_by("id").first()
    if row:
        return row
    return Account.objects.order_by("id").first()


def get_monitor_account() -> Account | None:
    """Account used for the HUMO payment listener.

    Never treats a dedicated gift-ops phone as the monitor role.
    """
    row = Account.objects.filter(monitor_enabled=True).order_by("id").first()
    if row:
        return row
    # Prefer a non-gift-only row when monitor has not been started yet.
    return Account.objects.filter(gift_ops=False).order_by("id").first()


def get_dedicated_gift_account() -> Account | None:
    """Separate gift-ops phone (not used when gifts_use_monitor_account is on)."""
    return (
        Account.objects.filter(gift_ops=True)
        .exclude(monitor_enabled=True)
        .order_by("id")
        .first()
    )


def get_gift_ops_account() -> Account | None:
    """Authorized Telethon account for gift catalog/send.

    When App Config ``gifts_use_monitor_account`` is True (default), use the
    monitor/HUMO session only — never a dedicated gift phone. Otherwise require
    a dedicated ``gift_ops`` account — no silent fallback to the monitor phone.
    """
    cfg = get_or_create_app_config()
    if bool(getattr(cfg, "gifts_use_monitor_account", True)):
        monitor = get_monitor_account()
        if monitor and monitor.is_authorized:
            return monitor
        # Monitor role exists but not authorized (or missing) — do not use gift phone.
        return (
            Account.objects.filter(is_authorized=True, gift_ops=False)
            .order_by("id")
            .first()
        )

    return (
        Account.objects.filter(gift_ops=True, is_authorized=True)
        .order_by("id")
        .first()
    )


def get_nft_parse_accounts() -> list[Account]:
    """Authorized NFT parse-pool accounts (may be empty)."""
    return list(
        Account.objects.filter(nft_parse=True, is_authorized=True).order_by("id")
    )


def get_nft_parse_account() -> Account | None:
    """Round-robin pick from NFT parse pool; fallback to gift-ops session.

    Skips accounts currently marked FloodWait-busy in Redis.
    """
    from django.core.cache import cache

    accounts = get_nft_parse_accounts()
    if not accounts:
        return get_gift_ops_account()

    cursor_key = "nft_parse_rr_cursor_v1"
    try:
        start = int(cache.get(cursor_key) or 0)
    except (TypeError, ValueError):
        start = 0
    n = len(accounts)
    for i in range(n):
        idx = (start + i) % n
        acc = accounts[idx]
        busy_key = f"nft_parse_busy_v1:{acc.pk}"
        if cache.get(busy_key):
            continue
        cache.set(cursor_key, (idx + 1) % n, timeout=86400)
        return acc
    # All busy — still return next in rotation (caller handles FloodWait).
    acc = accounts[start % n]
    cache.set(cursor_key, (start + 1) % n, timeout=86400)
    return acc


def mark_nft_parse_account_busy(account: Account | None, *, seconds: int = 30) -> None:
    if not account:
        return
    from django.core.cache import cache

    cache.set(f"nft_parse_busy_v1:{account.pk}", "1", timeout=max(5, min(int(seconds), 300)))


def get_dedicated_nft_custody_account() -> Account | None:
    """Dedicated nft_custody phone (not used when custody reuses gift-ops)."""
    return Account.objects.filter(nft_custody=True).order_by("id").first()


def get_nft_custody_account() -> Account | None:
    """Authorized Telethon account that holds deposited user NFTs.

    When App Config ``nft_custody_use_gift_ops_account`` is True (default), reuse
    the gift-ops session (which may itself be the monitor). Otherwise require a
    dedicated ``nft_custody`` account.
    """
    cfg = get_or_create_app_config()
    if bool(getattr(cfg, "nft_custody_use_gift_ops_account", True)):
        return get_gift_ops_account()
    row = (
        Account.objects.filter(nft_custody=True, is_authorized=True)
        .order_by("id")
        .first()
    )
    return row


def nft_inventory_enabled(*, config: AppConfigSingleton | None = None) -> bool:
    cfg = config or get_or_create_app_config()
    return bool(getattr(cfg, "nft_inventory_enabled", False))


def get_wallet() -> Wallet | None:
    return Wallet.objects.order_by("id").first()


def ensure_referral_code(user: User) -> ReferralLink:
    link, _ = ReferralLink.objects.get_or_create(owner=user, defaults={"code": secrets.token_urlsafe(8)})
    return link


def _referral_would_cycle(*, invitee: User, referrer: User) -> bool:
    """True if attaching invitee→referrer would create a referred_by loop."""
    seen: set[int] = {int(invitee.id)}
    current_id = referrer.referred_by_id
    depth = 0
    while current_id and depth < 32:
        if int(current_id) in seen:
            return True
        if int(current_id) == int(invitee.id):
            return True
        seen.add(int(current_id))
        current_id = (
            User.objects.filter(id=current_id).values_list("referred_by_id", flat=True).first()
        )
        depth += 1
    return False


_ACQUISITION_SOURCE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def normalize_acquisition_source(raw: str | None) -> str:
    """Normalize a non-referral /start payload (e.g. instagram → instagram)."""
    value = (raw or "").strip().lower()[:64]
    if not value or not _ACQUISITION_SOURCE_RE.fullmatch(value):
        return ""
    return value


def set_acquisition_source_if_needed(
    user: User,
    source: str,
    *,
    is_new_user: bool,
) -> bool:
    """Write-once, create-only (same immutability model as referred_by).

    - Only on first account create (`is_new_user`).
    - Only when field is still empty.
    - Never overwrite an existing source; never fill empty later for returning users.
    """
    clean = normalize_acquisition_source(source)
    if not clean or not is_new_user:
        return False
    with transaction.atomic():
        locked = User.objects.select_for_update().filter(id=user.id).first()
        # Already set (or concurrent writer won) → permanent, no change.
        if not locked or (locked.acquisition_source or "").strip():
            return False
        from django.utils import timezone as dj_timezone

        now = dj_timezone.now()
        locked.acquisition_source = clean
        locked.acquisition_source_at = now
        locked.save(update_fields=["acquisition_source", "acquisition_source_at"])
        user.acquisition_source = clean
        user.acquisition_source_at = now
        logger.info(
            "acquisition_source_set user=%s source=%s",
            locked.id,
            clean,
        )
        return True


def apply_telegram_start_payload(
    user: User,
    start_payload: str | None,
    *,
    is_new_user: bool,
) -> dict[str, Any]:
    """Classify Telegram /start (or Mini App start_param) as referral XOR acquisition source.

    - Matching ReferralLink.code → attach_referral_if_needed (unchanged rules).
    - Otherwise → write-once acquisition_source on create only (instagram, ads, …).
    - Empty after create stays empty forever (organic); set source never changes.
    Never both from one payload. Returning users: hard no-op.
    """
    raw = (start_payload or "").strip()
    # Returning visit (or empty payload): never write / never "late-fill" empty source.
    if not raw or not is_new_user:
        return {"referral_attached": False, "acquisition_source": ""}

    attached = attach_referral_if_needed(user, raw, is_new_user=is_new_user)
    if attached:
        return {"referral_attached": True, "acquisition_source": ""}

    # Valid referral code that failed attach (self/cycle/newer) must not become a source.
    # iexact: mistyped case of a real code must not fall through to acquisition_source.
    if ReferralLink.objects.filter(code__iexact=raw).exists():
        return {"referral_attached": False, "acquisition_source": ""}

    source = normalize_acquisition_source(raw)
    if not source:
        return {"referral_attached": False, "acquisition_source": ""}
    set_acquisition_source_if_needed(user, source, is_new_user=is_new_user)
    return {
        "referral_attached": False,
        "acquisition_source": (user.acquisition_source or "").strip(),
    }


def attach_referral_if_needed(
    user: User,
    referral_code: str | None,
    *,
    is_new_user: bool,
) -> bool:
    """Bind referred_by only on the invitee's first create (bot /start or Mini App auth).

    Intended product rule:
    - not invited yet + first account creation + valid code → invited
    - already existed / already started → never late-bind (prevents A↔B and
      old users claiming a newer friend's code)

    Extra guards: referrer must be older (or same-second with lower id), no cycles.
    """
    code = (referral_code or "").strip()
    if not code or not is_new_user:
        return False
    with transaction.atomic():
        locked = User.objects.select_for_update().filter(id=user.id).first()
        if not locked or locked.referred_by_id:
            return False
        referrer = (
            User.objects.select_related("referral_link")
            .filter(referral_link__code=code)
            .exclude(id=locked.id)
            .first()
        )
        if not referrer:
            return False
        # Referrer must already exist before this invitee account.
        if referrer.date_joined > locked.date_joined or (
            referrer.date_joined == locked.date_joined and referrer.id > locked.id
        ):
            logger.info(
                "referral_attach_rejected_newer_referrer invitee=%s referrer=%s",
                locked.id,
                referrer.id,
            )
            return False
        if _referral_would_cycle(invitee=locked, referrer=referrer):
            logger.info(
                "referral_attach_rejected_cycle invitee=%s referrer=%s",
                locked.id,
                referrer.id,
            )
            return False
        locked.referred_by = referrer
        locked.save(update_fields=["referred_by"])
        user.referred_by_id = referrer.id
        try:
            from .task_progress import on_referral_attached

            on_referral_attached(referrer)
        except Exception:  # noqa: BLE001
            logger.exception("task_progress_invite_failed referrer=%s", referrer.id)
        logger.info(
            "referral_attached invitee=%s referrer=%s code=%s",
            locked.id,
            referrer.id,
            code[:32],
        )
        return True


def validate_recipient_username(username: str, *, live: bool = False) -> str:
    handle = fragment_client.normalize_username(username)
    if live:
        fragment_client.validate_stars_recipient(handle)
    return handle


def lookup_stars_recipient(username: str) -> dict:
    """Live Fragment lookup — returns username / name / recipient fields."""
    handle = fragment_client.normalize_username(username)
    return fragment_client.validate_stars_recipient(handle)


def lookup_premium_recipient(username: str, *, months: int = 3) -> dict:
    """Live Fragment Premium-gift lookup — same shape as Stars recipient info."""
    handle = fragment_client.normalize_username(username)
    return fragment_client.validate_premium_recipient(handle, months=months)


def validate_stars_quantity(quantity: int, asset: Asset | None = None) -> int:
    qty = int(quantity)
    lo, hi = stars_bounds(asset)
    if qty < lo or qty > hi:
        raise ClientError(
            "AMOUNT_OUT_OF_RANGE",
            f"Stars amount must be between {lo} and {hi}",
            400,
        )
    return qty


def asset_product_type(asset: Asset) -> str:
    meta_type = str((asset.metadata or {}).get("product_type") or asset.product_type or "").strip().lower()
    if meta_type in {PRODUCT_STARS, PRODUCT_PREMIUM, PRODUCT_GIFTS, PRODUCT_NFT}:
        return meta_type
    symbol = asset.symbol.upper()
    if symbol == DEFAULT_PREMIUM_ASSET:
        return PRODUCT_PREMIUM
    if symbol == DEFAULT_GIFTS_ASSET:
        return PRODUCT_GIFTS
    if symbol == DEFAULT_NFT_ASSET:
        return PRODUCT_NFT
    return PRODUCT_STARS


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


def stars_usdt_cost_linear(quantity: int) -> Decimal:
    """Estimate Stars USDT cost from Fragment's min package (linear per-star)."""
    qty = max(int(quantity), 0)
    sample = fragment_client.get_stars_usd_price(fragment_client.STARS_MIN)
    return (sample / Decimal(fragment_client.STARS_MIN) * Decimal(qty)).quantize(
        USDT_DECIMALS, rounding=ROUND_HALF_UP
    )


def stars_usdt_cost_for_quote(
    config: AppConfigSingleton | None,
    product: str,
    quantity: int,
) -> Decimal:
    """Fragment USDT cost for quote — skip live Fragment when fixed USD retail is on.

    Prefer Redis live/last-good (no network). Fall back to fixed USD × qty as a
    cost proxy so checkout pricing stays up during Fragment outages. Fulfill still
    re-fetches live Fragment cost before paying.
    """
    cfg = config or get_or_create_app_config()
    qty = max(int(quantity), 0)
    fixed = _fixed_usd_per_star(cfg, product)
    if fixed is not None and fixed > 0:
        peeked = fragment_client.peek_stars_usd_price(qty) if qty > 0 else None
        if peeked is not None and peeked > 0:
            return peeked.quantize(USDT_DECIMALS, rounding=ROUND_CEILING)
        return (fixed * Decimal(qty)).quantize(USDT_DECIMALS, rounding=ROUND_CEILING)
    if qty <= 0:
        return Decimal("0")
    if qty == fragment_client.STARS_MIN:
        return fragment_client.get_stars_usd_price(qty)
    return stars_usdt_cost_linear(qty)


def premium_usdt_cost_for_quote(config: AppConfigSingleton | None, months: int) -> Decimal:
    """Premium Fragment USD cost for quote — fixed mode avoids live Fragment."""
    cfg = config or get_or_create_app_config()
    months_n = int(months)
    if is_manual_premium_months(months_n):
        manual = _manual_premium_usd(cfg)
        if manual is None or manual <= 0:
            raise ClientError(
                "QUOTE_UNAVAILABLE",
                "1 month Premium price is not configured",
                503,
            )
        return manual.quantize(USDT_DECIMALS, rounding=ROUND_CEILING)
    fixed = _fixed_premium_usd(cfg, months_n)
    if fixed is not None and fixed > 0:
        peeked = fragment_client.peek_premium_usd_price(months_n)
        if peeked is not None and peeked > 0:
            return peeked.quantize(USDT_DECIMALS, rounding=ROUND_CEILING)
        return fixed.quantize(USDT_DECIMALS, rounding=ROUND_CEILING)
    return fragment_client.get_premium_usd_price(months_n)


def fiat_amounts_for_gift_stars(
    star_count: int,
    *,
    user: User | None = None,
    fiat_currency: str = "UZS",
    unit_usdt: Decimal | None = None,
    config: AppConfigSingleton | None = None,
) -> dict[str, str]:
    """Public fiat price for a gift star_count (fixed USD / margin + subscription discount)."""
    from .subscriptions import apply_subscription_discount, subscription_discount_for_user

    cfg = config or get_or_create_app_config()
    fiat = assert_fiat_enabled(fiat_currency, cfg)
    sub_pct, _ = subscription_discount_for_user(user)
    if unit_usdt is not None:
        usdt_cost = (unit_usdt * Decimal(int(star_count))).quantize(
            USDT_DECIMALS, rounding=ROUND_HALF_UP
        )
    else:
        usdt_cost = stars_usdt_cost_for_quote(cfg, PRODUCT_GIFTS, int(star_count))
    usdt_charged_full = charge_usdt_for_product(
        cfg,
        PRODUCT_GIFTS,
        usdt_cost=usdt_cost,
        quantity=int(star_count),
    )
    usdt_charged = apply_subscription_discount(
        usdt_charged=usdt_charged_full,
        usdt_cost_floor=usdt_cost,
        discount_percent=sub_pct,
    )
    fixed_uzs = charge_uzs_for_product(cfg, PRODUCT_GIFTS, quantity=int(star_count))
    if fixed_uzs is not None and fiat == "UZS":
        fiat_before = fixed_uzs
        fiat_amount = apply_fiat_percent_discount(fixed_uzs, sub_pct)
    else:
        fiat_before = usdt_to_fiat(usdt_charged_full, fiat, cfg)
        fiat_amount = usdt_to_fiat(usdt_charged, fiat, cfg)
    out = {
        "amount_fiat": str(fiat_amount),
        "fiat_currency": fiat,
    }
    if sub_pct > 0:
        out["amount_fiat_before_discount"] = str(fiat_before)
        out["subscription_discount_percent"] = str(sub_pct)
    return out


def nft_purchase_available(*, config: AppConfigSingleton | None = None) -> bool:
    cfg = config or get_or_create_app_config()
    if nft_inventory_enabled(config=cfg):
        return get_nft_custody_account() is not None
    from .nft_catalog import is_nft_catalog_enabled

    if not is_nft_catalog_enabled(cfg):
        return False
    return get_gift_ops_account() is not None


def build_quote(
    *,
    asset_symbol: str,
    fiat_currency: str,
    amount_crypto: Decimal | None = None,
    amount_fiat: Decimal | None = None,
    quantity: int | None = None,
    user: User | None = None,
    gift_id: str | None = None,
    nft_slug: str | None = None,
) -> dict[str, Any]:
    config = get_or_create_app_config()
    fiat = assert_fiat_enabled(fiat_currency, config)
    asset = get_enabled_asset(asset_symbol or DEFAULT_STARS_ASSET)
    product = asset_product_type(asset)
    if product not in {PRODUCT_STARS, PRODUCT_PREMIUM, PRODUCT_GIFTS, PRODUCT_NFT}:
        raise ClientError("ASSET_UNAVAILABLE", "This product is not available for purchase", 400)

    margin = buy_margin_for_product(config, product)
    ttl = resolve_quote_ttl_seconds(config)

    from .subscriptions import apply_subscription_discount, subscription_discount_for_user

    sub_pct, sub_plan = subscription_discount_for_user(user)

    qty: int | None = None
    gift_snapshot: dict[str, Any] | None = None
    nft_snapshot: dict[str, Any] | None = None
    if product == PRODUCT_NFT:
        from .models import CollectibleGiftListing
        from .nft_catalog import soft_delist_listing
        from .nft_persist import persist_collectible_catalog
        from .telethon_nft import fetch_live_nft_by_slug, fragment_nft_media

        slug = (nft_slug or "").strip()
        if not slug:
            raise ClientError("INVALID_AMOUNT", "Provide nft_slug", 400)

        if nft_inventory_enabled(config=config):
            from .nft_inventory import build_inventory_nft_quote_snapshot

            if not nft_purchase_available(config=config):
                raise ClientError("NFT_UNAVAILABLE", "NFT marketplace is unavailable", 503)
            nft_snapshot = build_inventory_nft_quote_snapshot(slug)
            qty = int(nft_snapshot["list_price_stars"])
            # Stars-balance settlement — no Fragment USDT pricing.
            usdt_cost = Decimal("0")
        else:
            from .nft_catalog import is_nft_catalog_enabled

            if not is_nft_catalog_enabled(config):
                raise ClientError("NFT_UNAVAILABLE", "NFT catalog is disabled", 404)

            db_listing = CollectibleGiftListing.objects.filter(slug=slug).first()
            if db_listing and not db_listing.is_listed:
                raise ClientError("NFT_NOT_FOR_SALE", "This NFT is no longer for sale", 409)

            # Purchase path: one live Telethon peek (browse never does this).
            try:
                listing = fetch_live_nft_by_slug(slug, allow_refresh=True)
            except ClientError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.exception("nft_live_verify_failed slug=%s", slug)
                raise ClientError("NFT_UNAVAILABLE", "Could not verify NFT listing", 503) from exc

            live_price = int((listing or {}).get("stars_price") or 0) if listing else 0
            if not listing or live_price <= 0:
                if db_listing and db_listing.is_listed:
                    soft_delist_listing(db_listing)
                raise ClientError("NFT_NOT_FOR_SALE", "This NFT is no longer for sale", 409)

            # Persist fresh price/attrs for this slug only — never full-sync delist.
            try:
                persist_collectible_catalog([listing], deactivate_missing=False)
            except Exception:  # noqa: BLE001
                logger.exception("nft_quote_persist_failed slug=%s", slug)

            qty = live_price
            usdt_cost = stars_usdt_cost_for_quote(config, PRODUCT_NFT, qty)
            media = fragment_nft_media(slug)
            nft_snapshot = {
                "slug": listing.get("slug") or slug,
                "num": int(listing.get("num") or 0),
                "title": listing.get("title") or "",
                "collection_name": listing.get("collection_name") or "",
                "name": listing.get("name") or slug,
                "model": listing.get("model") or "",
                "backdrop": listing.get("backdrop") or "",
                "symbol": listing.get("symbol") or "",
                "stars_price": qty,
                "telegram_url": listing.get("telegram_url") or f"https://t.me/nft/{slug}",
                "preview_url": listing.get("preview_url") or media["preview_url"],
                "thumb_url": listing.get("thumb_url") or media["thumb_url"],
                "animated_url": listing.get("animated_url") or media["animated_url"],
                "is_animated": True,
            }
            if db_listing and int(db_listing.stars_price or 0) != qty:
                nft_snapshot["price_changed"] = True
    elif product == PRODUCT_GIFTS:
        from .models import TelegramGift

        gid = (gift_id or "").strip()
        if not gid:
            raise ClientError("INVALID_AMOUNT", "Provide gift_id", 400)
        gift_row = (
            TelegramGift.objects.select_related(
                "media_revision",
                "media_revision__preview",
                "media_revision__thumb",
                "media_revision__animated",
            )
            .filter(gift_id=gid, is_available=True, telegram_present=True)
            .first()
        )
        if not gift_row or not gift_row.titles_complete():
            raise ClientError("GIFT_UNAVAILABLE", "This gift is not available", 404)
        qty = int(gift_row.star_count)
        usdt_cost = stars_usdt_cost_for_quote(config, PRODUCT_GIFTS, qty)
        from .gift_media_proxy import resolve_gift_snapshot_media_urls

        rev = gift_row.media_revision
        media = resolve_gift_snapshot_media_urls(
            telegram_gift_id=gift_row.gift_id,
            media_revision_id=str(rev.id) if rev else None,
        )
        gift_snapshot = {
            "telegram_gift_id": gift_row.gift_id,
            "star_count": int(gift_row.star_count),
            "title_en": gift_row.title_en,
            "title_ru": gift_row.title_ru,
            "title_uz": gift_row.title_uz,
            "is_animated": bool(gift_row.is_animated),
            "media_revision_id": str(rev.id) if rev else None,
            "preview_url": media["preview_url"],
            "thumb_url": media["thumb_url"],
            "animated_url": media["animated_url"],
        }
    elif product == PRODUCT_PREMIUM:
        if quantity is not None:
            qty = validate_shop_premium_months(quantity)
        elif amount_crypto is not None and amount_crypto > 0:
            if amount_crypto != amount_crypto.to_integral_value():
                raise ClientError("INVALID_AMOUNT", "Premium months must be a whole number", 400)
            qty = validate_shop_premium_months(int(amount_crypto))
        else:
            raise ClientError("INVALID_AMOUNT", "Provide quantity (Premium months: 1, 3, 6, or 12)", 400)
        usdt_cost = premium_usdt_cost_for_quote(config, qty)
    else:
        lo, hi = stars_bounds(asset)
        if quantity is not None:
            qty = validate_stars_quantity(quantity, asset)
        elif amount_crypto is not None and amount_crypto > 0:
            if amount_crypto != amount_crypto.to_integral_value():
                raise ClientError("INVALID_AMOUNT", "Stars amount must be a whole number", 400)
            qty = validate_stars_quantity(int(amount_crypto), asset)
        elif amount_fiat is not None and amount_fiat > 0:
            # Reverse quote: estimate qty from fiat using charged price-per-star.
            fixed_per = _fixed_uzs_per_star(config, PRODUCT_STARS)
            if fixed_per is not None and fiat == "UZS":
                per_star = fixed_per
            else:
                sample_usd = stars_usdt_cost_for_quote(config, PRODUCT_STARS, lo)
                sample_charged_full = charge_usdt_for_product(
                    config,
                    PRODUCT_STARS,
                    usdt_cost=sample_usd,
                    quantity=lo,
                )
                sample_after_volume = apply_volume_discount(
                    sample_charged_full,
                    volume_discount_percent(config, PRODUCT_STARS, lo),
                )
                sample_charged = apply_subscription_discount(
                    usdt_charged=sample_after_volume,
                    usdt_cost_floor=sample_usd,
                    discount_percent=sub_pct,
                )
                sample_fiat = usdt_to_fiat(sample_charged, fiat, config)
                per_star = (sample_fiat / Decimal(lo)) if sample_fiat > 0 else Decimal("0")
            if per_star <= 0:
                raise ClientError("QUOTE_UNAVAILABLE", "Unable to price Stars right now", 503)
            fiat_input = Decimal(amount_fiat).quantize(FIAT_DECIMALS, rounding=ROUND_HALF_UP)
            qty = int((fiat_input / per_star).to_integral_value(rounding=ROUND_HALF_UP))
            qty = max(lo, min(hi, qty))
        else:
            raise ClientError("INVALID_AMOUNT", "Provide quantity (Stars)", 400)
        usdt_cost = stars_usdt_cost_for_quote(config, PRODUCT_STARS, qty)

    usdt_gas = Decimal("0")
    usdt_charged_full = charge_usdt_for_product(
        config,
        product,
        usdt_cost=usdt_cost,
        quantity=int(qty or 0),
    )
    volume_pct = volume_discount_percent(config, product, int(qty or 0))
    usdt_after_volume = apply_volume_discount(usdt_charged_full, volume_pct)
    usdt_charged = apply_subscription_discount(
        usdt_charged=usdt_after_volume,
        usdt_cost_floor=usdt_cost + usdt_gas,
        discount_percent=sub_pct,
    )
    any_discount = volume_pct > 0 or sub_pct > 0
    fixed_uzs = charge_uzs_for_product(config, product, quantity=int(qty or 0))
    if fixed_uzs is not None and fiat == "UZS":
        # Admin UZS is source of truth for card/display; USD still drives amount_usdt_*.
        fiat_before = fixed_uzs
        fiat_amount = apply_fiat_percent_discount(
            apply_volume_discount_fiat(fixed_uzs, volume_pct),
            sub_pct,
        )
    else:
        fiat_before = usdt_to_fiat(usdt_charged_full, fiat, config)
        fiat_amount = usdt_to_fiat(usdt_charged, fiat, config)
    # Margin may be negative when subscription discount pushes pay below cost — clamp display only.
    usdt_margin = (usdt_charged - usdt_cost).quantize(USDT_DECIMALS, rounding=ROUND_HALF_UP)
    if usdt_margin < 0:
        usdt_margin = Decimal("0")
    fiat_cost = usdt_to_fiat(usdt_cost, fiat, config)
    fiat_gas = Decimal("0.00")
    fiat_margin = (fiat_amount - fiat_cost).quantize(FIAT_DECIMALS, rounding=ROUND_HALF_UP)
    if fiat_margin < 0:
        fiat_margin = Decimal("0")

    expires_at = timezone.now() + timedelta(seconds=ttl)
    out: dict[str, Any] = {
        "asset": asset.symbol,
        "product_type": product,
        "quantity": qty,
        "amount_crypto": str(qty),
        "fiat_currency": fiat,
        "amount_fiat": str(fiat_amount),
        "amount_fiat_before_discount": str(fiat_before) if any_discount else None,
        "amount_usdt_cost": str(usdt_cost),
        "amount_usdt_gas": str(usdt_gas),
        "amount_usdt_margin": str(usdt_margin),
        "amount_usdt_charged": str(usdt_charged),
        "amount_usdt_charged_full": str(usdt_charged_full),
        "amount_fiat_cost": str(fiat_cost),
        "amount_fiat_gas": str(fiat_gas),
        "amount_fiat_margin": str(fiat_margin),
        "margin_percent": margin,
        "volume_discount_percent": str(volume_pct),
        "subscription_discount_percent": str(sub_pct),
        "subscription_plan_id": sub_plan.id if sub_plan else None,
        "subscription_plan_code": sub_plan.code if sub_plan else None,
        "expires_at": expires_at.isoformat(),
        "fragment": {
            "provider": (
                "custody"
                if product == PRODUCT_NFT and bool((nft_snapshot or {}).get("inventory"))
                else (
                    "telethon+fragment"
                    if product in {PRODUCT_GIFTS, PRODUCT_NFT}
                    else "fragment"
                )
            ),
            "product_type": product,
            "payment_method": (
                "inventory"
                if product == PRODUCT_NFT and bool((nft_snapshot or {}).get("inventory"))
                else "auto"
            ),
            "payment_methods": (
                []
                if product == PRODUCT_NFT and bool((nft_snapshot or {}).get("inventory"))
                else [
                    fragment_client.FRAGMENT_PAYMENT_USDT,
                    fragment_client.FRAGMENT_PAYMENT_TON,
                ]
            ),
            "quantity": qty,
            "usd_price": str(usdt_cost),
        },
    }
    if gift_snapshot is not None:
        out["gift_id"] = gift_snapshot["telegram_gift_id"]
        out["gift"] = gift_snapshot
        out["fragment"]["gift"] = gift_snapshot
    if nft_snapshot is not None:
        out["nft_slug"] = nft_snapshot["slug"]
        out["nft"] = nft_snapshot
        out["fragment"]["nft"] = nft_snapshot
    return out


def serialize_quote_public(quote: dict[str, Any]) -> dict[str, Any]:
    """Frontend-facing quote: amounts + expiry only (no provider / margin internals)."""
    out = {
        "quantity": int(quote.get("quantity") or quote["amount_crypto"]),
        "amount_crypto": quote["amount_crypto"],
        "amount_fiat": quote["amount_fiat"],
        "fiat_currency": quote["fiat_currency"],
        "expires_at": quote["expires_at"],
    }
    if quote.get("gift_id"):
        out["gift_id"] = quote["gift_id"]
    if quote.get("gift"):
        out["gift"] = quote["gift"]
    if quote.get("nft_slug"):
        out["nft_slug"] = quote["nft_slug"]
    if quote.get("nft"):
        out["nft"] = quote["nft"]
    if quote.get("product_type"):
        out["product_type"] = quote["product_type"]
    vol = Decimal(str(quote.get("volume_discount_percent") or "0"))
    disc = Decimal(str(quote.get("subscription_discount_percent") or "0"))
    if vol > 0:
        out["volume_discount_percent"] = str(vol)
    if disc > 0:
        out["subscription_discount_percent"] = str(disc)
        if quote.get("subscription_plan_code"):
            out["subscription_plan_code"] = quote["subscription_plan_code"]
    if (vol > 0 or disc > 0) and quote.get("amount_fiat_before_discount"):
        out["amount_fiat_before_discount"] = quote["amount_fiat_before_discount"]
    return out


def _cancel_pending_order_locked(order: BuyOrder) -> None:
    """Cancel a pending_payment order (row must already be select_for_update'd)."""
    if order.status != BuyOrder.STATUS_PENDING_PAYMENT:
        return
    from .checkout import cancel_pending_payments_for_target

    # Cancel every pending method (P2P + Click/Payme), stamp inPAY for late-webhook ops.
    cancel_pending_payments_for_target(order=order, skip_in_flight_guard=True)
    live_inpay = (
        Payment.objects.filter(
            order=order,
            provider__in=[Payment.PROVIDER_INPAY_CLICK, Payment.PROVIDER_INPAY_PAYME],
            status=Payment.STATUS_CANCELLED,
        )
        .exclude(checkout_url="")
        .exists()
    )
    order.status = BuyOrder.STATUS_CANCELLED
    order.save(update_fields=["status", "updated_at"])
    from .nft_inventory import release_nft_reservation

    try:
        release_nft_reservation(order=order, restore=True)
    except Exception:
        logger.exception("nft_reservation_release_failed order=%s", order.id)
        try:
            from .ops_alerts import enqueue_ops_alert

            enqueue_ops_alert(f"NFT reservation release failed on cancel: order={order.id}")
        except Exception:  # noqa: BLE001
            logger.exception("nft_release_ops_alert_failed order=%s", order.id)
        raise
    reason = ""
    if isinstance(order.metadata, dict):
        reason = str(order.metadata.get("cancel_reason") or "")
    data: dict[str, Any] = {"order_id": str(order.id), "status": order.status}
    if reason:
        data["reason"] = reason
    publish_user_event(order.user_id, ORDER_STATUS_CHANGED, data=data)
    schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)
    if live_inpay:
        order_id = str(order.id)
        order_number = order.number

        def _alert() -> None:
            try:
                from .ops_alerts import enqueue_ops_loss_alert

                enqueue_ops_loss_alert(
                    kind=f"admin_or_system_cancel_live_inpay:{order_id}",
                    text=(
                        "⚠️ Order cancelled while Click/Payme URL may still be payable\n"
                        f"Order: {order_id} (№{order_number})\n"
                        "Local payments cancelled — late provider pay will NOT auto-credit "
                        "(order no longer pending). Reconcile manually if charged (no auto-refund)."
                    ),
                    ttl_sec=30 * 60,
                )
            except Exception:  # noqa: BLE001
                logger.exception("cancel_live_inpay_alert_failed order=%s", order_id)

        transaction.on_commit(_alert)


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


def create_buy_order(
    *,
    user: User,
    asset_symbol: str,
    fiat_currency: str,
    recipient: str,
    idempotency_key: str,
    quantity: int | None = None,
    amount_crypto: Decimal | None = None,
    amount_fiat: Decimal | None = None,
    validate_recipient_live: bool = True,
    gift_id: str | None = None,
    gift_anonymous: bool = False,
    gift_message: str = "",
    nft_slug: str | None = None,
    client_fingerprint: dict | None = None,
) -> BuyOrder:
    """Create a buy order.

    Network (Fragment quote / recipient) runs *outside* the DB transaction so we
    do not hold row locks across HTTP. Number allocation + insert are short and
    retry on UniqueViolation.
    """
    key = (idempotency_key or "").strip()
    if not key or len(key) > 128:
        raise ClientError("INVALID_IDEMPOTENCY_KEY", "Idempotency key is required", 400)

    existing = BuyOrder.objects.filter(idempotency_key=key).first()
    if existing:
        if existing.user_id != user.id:
            raise ClientError("IDEMPOTENCY_CONFLICT", "Idempotency key already used", 409)
        return existing

    inventory_nft = False
    pre_quote_asset = get_enabled_asset(asset_symbol or DEFAULT_STARS_ASSET)
    if asset_product_type(pre_quote_asset) == PRODUCT_NFT and nft_inventory_enabled():
        inventory_nft = True

    handle = ""
    if inventory_nft:
        handle = (user.telegram_username or f"user{user.telegram_id}" or "buyer").lstrip("@")
    else:
        handle = fragment_client.normalize_username(recipient)
    quote = build_quote(
        asset_symbol=asset_symbol or DEFAULT_STARS_ASSET,
        fiat_currency=fiat_currency,
        amount_crypto=amount_crypto if quantity is None else Decimal(int(quantity)),
        amount_fiat=amount_fiat,
        quantity=quantity,
        user=user,
        gift_id=gift_id,
        nft_slug=nft_slug,
    )
    asset = get_enabled_asset(quote["asset"])
    product = str(quote.get("product_type") or asset_product_type(asset))
    if product == PRODUCT_NFT and not nft_purchase_available():
        raise ClientError("NFT_UNAVAILABLE", "NFT purchases are temporarily unavailable", 503)
    if product == PRODUCT_NFT and bool((quote.get("nft") or {}).get("inventory")):
        inventory_nft = True
    qty = int(quote["quantity"])
    recipient_telegram_id = 0
    if validate_recipient_live and not inventory_nft:
        if product == PRODUCT_PREMIUM:
            # Fragment only accepts 3/6/12 months, so use 3 to run the same
            # Premium eligibility check (incl. already-subscribed) for 1-month orders.
            check_months = 3 if is_manual_premium_months(qty) else qty
            fragment_client.validate_premium_recipient(handle, months=check_months)
        elif product in {PRODUCT_GIFTS, PRODUCT_NFT}:
            from .telethon_gifts import resolve_gift_recipient

            gift_kind = "unique" if product == PRODUCT_NFT else "unlimited"
            info = resolve_gift_recipient(
                handle,
                gift_id=gift_id if product == PRODUCT_GIFTS else None,
                gift_kind=gift_kind,
            )
            recipient_telegram_id = int(info.get("telegram_id") or 0)
            handle = fragment_client.normalize_username(str(info.get("username") or handle))
        else:
            fragment_client.validate_stars_recipient(handle)
    config = get_or_create_app_config()
    quote_expires_at = timezone.now() + timedelta(seconds=resolve_quote_ttl_seconds(config))

    from .risk.gates import enforce_create_buy_order

    decision = enforce_create_buy_order(
        user=user,
        amount_fiat=Decimal(str(quote["amount_fiat"])),
        fiat_currency=str(quote.get("fiat_currency") or fiat_currency or "UZS"),
        fingerprint=client_fingerprint,
    )

    before = quote.get("amount_fiat_before_discount")
    usd_rate = get_usd_uzs_rate(config.usd_uzs_rate)
    fragment_snap = dict(quote.get("fragment") or {})
    fragment_snap["pricing"] = {
        "amount_usdt_cost": quote.get("amount_usdt_cost"),
        "amount_usdt_gas": quote.get("amount_usdt_gas"),
        "amount_usdt_margin": quote.get("amount_usdt_margin"),
        "amount_usdt_charged": quote.get("amount_usdt_charged"),
        "amount_usdt_charged_full": quote.get("amount_usdt_charged_full"),
        "amount_fiat_cost": quote.get("amount_fiat_cost"),
        "amount_fiat_gas": quote.get("amount_fiat_gas"),
        "amount_fiat_margin": quote.get("amount_fiat_margin"),
        "amount_fiat_before_discount": before,
        "subscription_discount_percent": str(quote.get("subscription_discount_percent") or "0"),
        "volume_discount_percent": str(quote.get("volume_discount_percent") or "0"),
        "subscription_plan_code": quote.get("subscription_plan_code"),
        "usd_uzs_rate": str(usd_rate),
        "margin_percent": int(quote["margin_percent"]),
    }
    meta: dict[str, Any] = {"product_type": product, "recipient": handle, "quantity": qty}
    if product == PRODUCT_GIFTS:
        gift_snap = dict(quote.get("gift") or {})
        gift_snap["anonymous"] = bool(gift_anonymous)
        gift_snap["message"] = (gift_message or "")[:200]
        gift_snap["recipient_telegram_id"] = recipient_telegram_id
        fragment_snap["gift"] = gift_snap
        meta.update(
            {
                "telegram_gift_id": gift_snap.get("telegram_gift_id") or gift_id,
                "star_count": gift_snap.get("star_count") or qty,
                "gift_anonymous": bool(gift_anonymous),
                "gift_message": (gift_message or "")[:200],
                "recipient_telegram_id": recipient_telegram_id,
                "media_revision_id": gift_snap.get("media_revision_id"),
                "gift_titles": {
                    "en": gift_snap.get("title_en") or "",
                    "ru": gift_snap.get("title_ru") or "",
                    "uz": gift_snap.get("title_uz") or "",
                },
                "preview_url": gift_snap.get("preview_url"),
                "thumb_url": gift_snap.get("thumb_url"),
                "animated_url": gift_snap.get("animated_url"),
            }
        )
    if product == PRODUCT_NFT:
        nft_snap = dict(quote.get("nft") or {})
        nft_snap["recipient_telegram_id"] = recipient_telegram_id
        if inventory_nft:
            nft_snap["inventory"] = True
        fragment_snap["nft"] = nft_snap
        meta.update(
            {
                "nft_slug": nft_snap.get("slug") or nft_slug or "",
                "num": nft_snap.get("num") or 0,
                "stars_price": nft_snap.get("stars_price") or qty,
                "recipient_telegram_id": recipient_telegram_id,
                "media_revision_id": nft_snap.get("media_revision_id"),
                "title": nft_snap.get("title") or "",
                "collection_name": nft_snap.get("collection_name") or "",
                "name": nft_snap.get("name") or "",
                "model": nft_snap.get("model") or "",
                "backdrop": nft_snap.get("backdrop") or "",
                "symbol": nft_snap.get("symbol") or "",
                "preview_url": nft_snap.get("preview_url"),
                "thumb_url": nft_snap.get("thumb_url"),
                "animated_url": nft_snap.get("animated_url"),
                "telegram_url": nft_snap.get("telegram_url"),
                "inventory": bool(inventory_nft),
                "pay_with_stars": bool(inventory_nft),
            }
        )

    from .numbering import LOCK_BUY_ORDER, create_with_unique_number, next_number_for
    from .partner_routing import route_order

    # The ready list is already in cache, so this does not call the chain.
    assignment = None
    # Inventory NFTs and hand-fulfilled Premium are StarPay work.
    manual = product == PRODUCT_PREMIUM and is_manual_premium_months(qty)
    if not inventory_nft and not manual:
        assignment = route_order(
            user=user,
            product=product,
            amount_fiat=quote["amount_fiat"],
            fiat_currency=quote["fiat_currency"],
            cost_usdt=quote["amount_usdt_cost"],
        )
    if assignment:
        meta["partner_commission_percent"] = str(assignment.commission_percent)

    with transaction.atomic():
        cancel_user_pending_orders(user=user)
        if assignment is not None:
            from .partner_routing import confirm_assignment

            assignment = confirm_assignment(assignment, user)
            if assignment is None:
                meta.pop("partner_commission_percent", None)

        def _allocate() -> int:
            return next_number_for(BuyOrder, lock_key=LOCK_BUY_ORDER)

        def _create(number: int) -> BuyOrder:
            return BuyOrder.objects.create(
                user=user,
                asset=asset,
                number=number,
                status=BuyOrder.STATUS_PENDING_PAYMENT,
                amount_crypto=Decimal(qty),
                recipient=handle,
                destination_address=handle,
                fiat_currency=quote["fiat_currency"],
                amount_fiat=Decimal("0") if inventory_nft else Decimal(quote["amount_fiat"]),
                amount_fiat_before_discount=(
                    None if inventory_nft else (Decimal(before) if before else None)
                ),
                amount_usdt_cost=Decimal("0") if inventory_nft else Decimal(quote["amount_usdt_cost"]),
                amount_usdt_charged=(
                    Decimal("0") if inventory_nft else Decimal(quote["amount_usdt_charged"])
                ),
                margin_percent=0 if inventory_nft else int(quote["margin_percent"]),
                subscription_discount_percent=Decimal(
                    str(quote.get("subscription_discount_percent") or "0")
                ),
                subscription_plan_id=quote.get("subscription_plan_id"),
                stonfi_raw=fragment_snap,
                quote_expires_at=quote_expires_at,
                idempotency_key=key,
                metadata=meta,
                assigned_partner=assignment.partner if assignment else None,
                manual_fulfill_only=product == PRODUCT_PREMIUM and is_manual_premium_months(qty),
            )

        order = create_with_unique_number(
            lock_key=LOCK_BUY_ORDER,
            allocate=_allocate,
            create=_create,
            label="buy_order",
        )

        from .risk.constants import DECISION_HOLD
        from .risk.fingerprint import (
            KIND_CREATE_ORDER,
            attach_to_metadata,
            persist_action_snapshot,
        )
        from .risk.gates import mark_risk_hold_inherited

        if client_fingerprint:
            attach_to_metadata(order, client_fingerprint)
            persist_action_snapshot(
                user=user,
                kind=KIND_CREATE_ORDER,
                snapshot=client_fingerprint,
                subject=order,
            )
        if decision.decision == DECISION_HOLD:
            mark_risk_hold_inherited(order)
        if inventory_nft:
            from .nft_inventory_admin import assert_user_nft_ops_allowed
            from .risk.constants import FREEZE_CODE_RISK_HOLD
            from .risk.freeze import FREEZE_SOURCE_RISK, mark_order_frozen, user_money_ops_frozen

            assert_user_nft_ops_allowed(user)
            if user_money_ops_frozen(user) or decision.decision == DECISION_HOLD:
                order.status = BuyOrder.STATUS_PAID
                order.paid_at = timezone.now()
                order.save(update_fields=["status", "paid_at", "updated_at"])
                admin_frozen = bool(getattr(user, "money_ops_frozen", False))
                mark_order_frozen(
                    order,
                    code="ACCOUNT_FROZEN" if admin_frozen else FREEZE_CODE_RISK_HOLD,
                    reason=(
                        "Account money operations frozen — NFT inventory settle held"
                        if admin_frozen
                        else "Account under review — NFT inventory settle held"
                    ),
                    source=FREEZE_SOURCE_RISK,
                    arm_account_hold=False if admin_frozen else None,
                )
                order.refresh_from_db()
                schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)
                return order

            from .nft_inventory import settle_inventory_nft_stars_purchase

            settle_inventory_nft_stars_purchase(order=order)
            tx_id = f"nft_stars:{order.id}"
            order.payout_tx_hash = tx_id
            order.swap_tx_hash = tx_id
            order.save(update_fields=["payout_tx_hash", "swap_tx_hash", "updated_at"])
            _complete_order_from_transfers(
                order,
                dry_run=False,
                swap_tx=tx_id,
                payout_tx=tx_id,
            )
            order.refresh_from_db()
            schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)
        else:
            _create_pending_payment(order=order, config=config, idempotency_key=f"pay:{key}")
            publish_user_event(
                user.id,
                ORDER_STATUS_CHANGED,
                data={"order_id": str(order.id), "status": order.status},
            )
            schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)
        return order



def _pick_active_card() -> PaymentCard:
    card = PaymentCard.objects.order_by("id").first()
    if not card:
        raise ClientError("PAYMENT_CARD_UNAVAILABLE", "No payment card configured", 503)
    return card


def _order_receiving_card(order: BuyOrder) -> PaymentCard | PartnerCard:
    """Partner orders are paid to that partner's card. Everyone else pays the main card."""
    if order.assigned_partner_id:
        row = order.assigned_partner.cards.order_by("id").first()
        if row is not None and row.number:
            return row
    return _pick_active_card()


def _receiver_filter(receiving: PaymentCard | PartnerCard):
    if isinstance(receiving, PartnerCard):
        return {"partner_card": receiving}
    return {"card": receiving}


def _receiver_fields(receiving: PaymentCard | PartnerCard) -> dict:
    if isinstance(receiving, PartnerCard):
        return {"card": None, "partner_card": receiving}
    return {"card": receiving, "partner_card": None}


def _pending_on_card(receiving: PaymentCard | PartnerCard):
    return Payment.objects.filter(
        status=Payment.STATUS_PENDING,
        provider=Payment.PROVIDER_CARD_TG,
        fiat_currency="UZS",
        **_receiver_filter(receiving),
    )


def _assign_unique_amount_to_pay(
    *,
    base_uzs: int,
    card: PaymentCard | PartnerCard,
    used_amounts: set[Decimal] | None = None,
) -> tuple[Decimal, int]:
    """Pick amount_to_pay unique among pending payments on this receiving card.

    The same sum may be open on another card. Prefer the plain base amount
    (suffix 0). Only bump +1..+99 when this card already has that exact sum.
    """
    if used_amounts is None:
        # Serialize assignment even when the pending set is empty.
        AppConfigSingleton.objects.select_for_update().get_or_create(singleton_key="default")
        from .partner_debt import release_expired_invoices

        release_expired_invoices()
        pending = list(_pending_on_card(card).select_for_update(of=("self",)))
        used_amounts = {Decimal(p.amount_to_pay).quantize(FIAT_DECIMALS) for p in pending}
    for suffix in range(PAYMENT_SUFFIX_MIN, PAYMENT_SUFFIX_MAX + 1):
        candidate = Decimal(base_uzs + suffix).quantize(FIAT_DECIMALS)
        if candidate not in used_amounts:
            return candidate, suffix
    raise ClientError("PAYMENT_CAPACITY", "Too many open payments — try again shortly", 503)


def next_order_number() -> int:
    """Allocate the next public order number (advisory lock + select_for_update)."""
    from .numbering import LOCK_BUY_ORDER, next_number_for

    return next_number_for(BuyOrder, lock_key=LOCK_BUY_ORDER)


def _create_pending_payment(*, order: BuyOrder, config: AppConfigSingleton, idempotency_key: str) -> Payment:
    from django.db import IntegrityError

    if order.fiat_currency.upper() != "UZS":
        raise ClientError("PAYMENT_UNAVAILABLE", "Card payments are only available for UZS right now", 400)

    card = _order_receiving_card(order)
    base_uzs = int(Decimal(order.amount_fiat).to_integral_value(rounding=ROUND_CEILING))
    if base_uzs <= 0:
        raise ClientError("INVALID_AMOUNT", "Amount too small", 400)

    ttl_min = order_pending_ttl_minutes(config)
    expires_at = timezone.now() + timedelta(minutes=ttl_min)

    # Serialize + retry on unique constraint race.
    AppConfigSingleton.objects.select_for_update().get_or_create(singleton_key="default")
    from .partner_debt import release_expired_invoices

    release_expired_invoices()
    pending = list(_pending_on_card(card).select_for_update(of=("self",)))
    used_amounts = {Decimal(p.amount_to_pay).quantize(FIAT_DECIMALS) for p in pending}

    last_error: Exception | None = None
    for _attempt in range(PAYMENT_SUFFIX_MAX + 1):
        amount_to_pay, payment_id = _assign_unique_amount_to_pay(
            base_uzs=base_uzs,
            card=card,
            used_amounts=used_amounts,
        )
        try:
            # Nested atomic so IntegrityError does not abort the outer create_buy_order tx.
            with transaction.atomic():
                payment = Payment.objects.create(
                    order=order,
                    subscription_order=None,
                    provider=Payment.PROVIDER_CARD_TG,
                    status=Payment.STATUS_PENDING,
                    fiat_currency=order.fiat_currency,
                    amount_fiat=order.amount_fiat,
                    amount_to_pay=amount_to_pay,
                    payment_id=payment_id,
                    expires_at=expires_at,
                    idempotency_key=idempotency_key,
                    **_receiver_fields(card),
                )
            logger.info(
                "payment_amount_assigned order=%s amount_to_pay=%s suffix=%s",
                order.id,
                amount_to_pay,
                payment_id,
            )
            return payment
        except IntegrityError as exc:
            last_error = exc
            used_amounts.add(amount_to_pay.quantize(FIAT_DECIMALS))
            logger.warning(
                "payment_amount_collision retry order=%s amount=%s",
                order.id,
                amount_to_pay,
            )
            continue
    raise ClientError(
        "PAYMENT_CAPACITY",
        "Too many open payments — try again shortly",
        503,
    ) from last_error


def serialize_payment(payment: Payment | None) -> dict[str, Any] | None:
    """Pay UI needs amount_to_pay + full card number for copy-to-clipboard.

    Security: PAN is intentional for Mini App copy only — never log this payload,
    never put it on SSE/analytics, and never include it in exception JSON.
    """
    if not payment:
        return None
    card = payment.card or payment.partner_card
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
    """Fields the Mini App actually renders — no treasury / provider / margin internals."""
    from .risk.freeze import client_order_status

    payment = order.payments.select_related("card").order_by("-created_at").first()
    recipient = (order.recipient or order.destination_address or "").lstrip("@")
    meta = order.metadata if isinstance(order.metadata, dict) else {}
    product = str(meta.get("product_type") or asset_product_type(order.asset)).strip().lower()
    client_status = client_order_status(order)
    # Never leak freeze / internal failure codes to the Mini App for held orders.
    failure_reason = ""
    failure_code = ""
    if order.status not in {BuyOrder.STATUS_FROZEN} and client_status == BuyOrder.STATUS_FAILED:
        failure_reason = order.failure_reason
        failure_code = order.failure_code or ""
    out: dict[str, Any] = {
        "id": str(order.id),
        "number": order.number,
        "status": client_status,
        "asset": order.asset.symbol,
        "product_type": product,
        "quantity": order.quantity,
        "amount_crypto": str(order.amount_crypto),
        "recipient": recipient,
        "destination_address": recipient,
        "fiat_currency": order.fiat_currency,
        "amount_fiat": str(order.amount_fiat),
        "failure_reason": failure_reason,
        "failure_code": failure_code,
        "created_at": order.created_at.isoformat(),
        "can_pay": order.status == BuyOrder.STATUS_PENDING_PAYMENT
        and (payment is None or payment.status == Payment.STATUS_PENDING),
        "can_cancel": order.status == BuyOrder.STATUS_PENDING_PAYMENT
        and (payment is None or payment.status == Payment.STATUS_PENDING),
        "payment": serialize_payment(payment),
    }
    if product == PRODUCT_GIFTS:
        snap = order.stonfi_raw if isinstance(order.stonfi_raw, dict) else {}
        gift = dict(snap.get("gift") or {})
        titles = meta.get("gift_titles") if isinstance(meta.get("gift_titles"), dict) else {}
        revision_id = str(gift.get("media_revision_id") or meta.get("media_revision_id") or "")
        frozen_preview = str(gift.get("preview_url") or meta.get("preview_url") or "")
        frozen_thumb = str(gift.get("thumb_url") or meta.get("thumb_url") or "")
        frozen_animated = str(gift.get("animated_url") or meta.get("animated_url") or "")
        from .gift_media_proxy import resolve_gift_snapshot_media_urls

        media = resolve_gift_snapshot_media_urls(
            telegram_gift_id=str(gift.get("telegram_gift_id") or meta.get("telegram_gift_id") or ""),
            media_revision_id=revision_id or None,
            preview_url=frozen_preview,
            thumb_url=frozen_thumb,
            animated_url=frozen_animated,
        )
        out["gift"] = {
            "telegram_gift_id": gift.get("telegram_gift_id") or meta.get("telegram_gift_id") or "",
            "star_count": int(gift.get("star_count") or meta.get("star_count") or order.quantity or 0),
            "title_en": gift.get("title_en") or titles.get("en") or "",
            "title_ru": gift.get("title_ru") or titles.get("ru") or "",
            "title_uz": gift.get("title_uz") or titles.get("uz") or "",
            "anonymous": bool(gift.get("anonymous") if "anonymous" in gift else meta.get("gift_anonymous")),
            "message": str(gift.get("message") or meta.get("gift_message") or "")[:200],
            "media_revision_id": revision_id,
            "preview_url": media["preview_url"],
            "animated_url": media["animated_url"],
            "thumb_url": media["thumb_url"],
        }
    if product == PRODUCT_NFT:
        snap = order.stonfi_raw if isinstance(order.stonfi_raw, dict) else {}
        nft = dict(snap.get("nft") or {})
        out["nft"] = {
            "slug": nft.get("slug") or meta.get("nft_slug") or "",
            "num": int(nft.get("num") or meta.get("num") or 0),
            "title": nft.get("title") or meta.get("title") or "",
            "collection_name": nft.get("collection_name") or meta.get("collection_name") or "",
            "name": nft.get("name") or meta.get("name") or "",
            "model": nft.get("model") or meta.get("model") or "",
            "backdrop": nft.get("backdrop") or meta.get("backdrop") or "",
            "symbol": nft.get("symbol") or meta.get("symbol") or "",
            "stars_price": int(nft.get("stars_price") or meta.get("stars_price") or order.quantity or 0),
            "telegram_url": nft.get("telegram_url") or meta.get("telegram_url") or "",
            "media_revision_id": str(
                nft.get("media_revision_id") or meta.get("media_revision_id") or ""
            ),
            "preview_url": nft.get("preview_url") or meta.get("preview_url") or "",
            "animated_url": nft.get("animated_url") or meta.get("animated_url") or "",
            "thumb_url": nft.get("thumb_url") or meta.get("thumb_url") or "",
            "is_animated": bool(
                nft.get("is_animated")
                if "is_animated" in nft
                else (nft.get("animated_url") or meta.get("animated_url"))
            ),
            "inventory": bool(nft.get("inventory") or meta.get("inventory")),
            "pay_with_stars": bool(
                nft.get("pay_with_stars")
                or meta.get("pay_with_stars")
                or nft.get("inventory")
                or meta.get("inventory")
            ),
        }
    from .risk.gates import user_risk_review_payload

    review = user_risk_review_payload(order.user)
    if review.get("risk_review"):
        out["risk_review"] = True
        out["meta_safe"] = {"risk_review": True}
    return out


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

    meta = dict(order.metadata or {})
    meta["cancel_reason"] = "user_cancelled"
    order.metadata = meta
    order.save(update_fields=["metadata", "updated_at"])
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
    if order.status in set(BuyOrder.ACTIVE_FULFILL_STATUSES):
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
    """Succeed payment + mark order paid. Refuses if order already left pending_payment.

    Caller should hold locks on order + payment. Prevents HUMO/provider races from
    succeeding a second payment after another method already paid the order.
    """
    if order.status != BuyOrder.STATUS_PENDING_PAYMENT:
        if payment.status == Payment.STATUS_SUCCEEDED:
            return
        raise ClientError(
            "ORDER_NOT_PAYABLE",
            "Order is no longer awaiting payment",
            400,
        )
    if payment.status not in {Payment.STATUS_PENDING, Payment.STATUS_SUCCEEDED}:
        raise ClientError("PAYMENT_NOT_PAYABLE", "Payment cannot be confirmed", 400)

    now = timezone.now()
    if payment.status == Payment.STATUS_PENDING:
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

    # Drop sibling pending invoices so a second method cannot settle the same order.
    from .checkout import cancel_pending_payments_for_target

    cancel_pending_payments_for_target(
        order=order, exclude_id=payment.id, skip_in_flight_guard=True
    )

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
    # USD-cost cover so fulfill can debit USDT treasury (Fragment spend is separate).
    usdt_cover = Decimal(order.amount_usdt_charged or 0)
    if usdt_cover > 0:
        apply_treasury_entry(
            entry_type=TreasuryLedgerEntry.CREDIT,
            amount=usdt_cover,
            reason="order_usdt_cover",
            idempotency_key=f"order_usdt_cover:{order.id}",
            asset_symbol="USDT",
            order=order,
            metadata={
                "order_id": str(order.id),
                "payment_id": str(payment.id),
                "from_fiat": payment.fiat_currency.upper(),
            },
        )
    publish_user_event(
        order.user_id, ORDER_STATUS_CHANGED, data={"order_id": str(order.id), "status": order.status}
    )
    schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)
    try:
        from .binance_topup import enqueue_binance_usdt_topup

        enqueue_binance_usdt_topup()
    except Exception:  # noqa: BLE001
        logger.exception("Failed to enqueue Binance USDT top-up after payment for order %s", order.id)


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
    from .models import CryptoOperation, SubscriptionOrder
    from .subscriptions import _mark_subscription_paid

    amount = Decimal(amount).quantize(FIAT_DECIMALS)
    last4 = (card_last4 or "").strip()
    if not last4 or len(last4) != 4:
        return None

    # Deduplicate Telegram message. Matched events are final; unmatched events
    # must be re-tried so a credit that arrived before the pending payment row
    # still settles once the order exists (backfill / edit / reprocess).
    existing_event: PaymentEvent | None = None
    if telegram_message_id is not None:
        existing_event = (
            PaymentEvent.objects.select_for_update()
            .filter(source=source, telegram_message_id=telegram_message_id)
            .first()
        )
        if existing_event and existing_event.matched:
            return existing_event.payment

    candidates = list(
        Payment.objects.select_for_update(of=("self",))
        .select_related(
            "order",
            "subscription_order",
            "crypto_operation",
            "card",
            "partner_card",
            "order__user",
            "order__asset",
            "subscription_order__plan",
            "crypto_operation__user",
        )
        .filter(
            status=Payment.STATUS_PENDING,
            provider=Payment.PROVIDER_CARD_TG,
            fiat_currency="UZS",
            amount_to_pay=amount,
        )
        .order_by("created_at")
    )
    if len(candidates) > 1:
        logger.warning(
            "payment_duplicate_amount_pending amount=%s count=%s ids=%s",
            amount,
            len(candidates),
            [str(p.id) for p in candidates[:5]],
        )

    matched: Payment | None = None
    for payment in candidates:
        # Re-check after lock — another worker may have settled it.
        if payment.status != Payment.STATUS_PENDING:
            continue
        receiving = payment.card if payment.card_id else payment.partner_card
        card_l4 = (receiving.last4 if receiving is not None else "") or ""
        # The bank notice only names last4. A row without one must not take the credit.
        if card_l4 != last4:
            continue
        if payment.partner_id:
            matched = payment
            break
        if payment.order_id and payment.order and payment.order.status == BuyOrder.STATUS_PENDING_PAYMENT:
            matched = payment
            break
        if (
            payment.subscription_order_id
            and payment.subscription_order
            and payment.subscription_order.status == SubscriptionOrder.STATUS_PENDING_PAYMENT
        ):
            matched = payment
            break
        if (
            payment.crypto_operation_id
            and payment.crypto_operation
            and payment.crypto_operation.op_type == CryptoOperation.OP_BALANCE_TOPUP
            and payment.crypto_operation.status == CryptoOperation.STATUS_PENDING
        ):
            matched = payment
            break

    if existing_event is not None:
        if not matched:
            logger.info(
                "payment_unmatched_retry amount=%s last4=%s event=%s",
                amount,
                last4,
                existing_event.id,
            )
            return None
        existing_event.payment = matched
        existing_event.order = matched.order if matched.order_id else None
        existing_event.raw_text = (raw_text or existing_event.raw_text or "")[:4000]
        existing_event.parsed_amount = amount
        existing_event.parsed_card_last4 = last4
        existing_event.matched = True
        existing_event.save(
            update_fields=[
                "payment",
                "order",
                "raw_text",
                "parsed_amount",
                "parsed_card_last4",
                "matched",
            ]
        )
        event = existing_event
    else:
        event = PaymentEvent.objects.create(
            payment=matched,
            order=matched.order if matched and matched.order_id else None,
            source=source,
            telegram_message_id=telegram_message_id,
            raw_text=(raw_text or "")[:4000],
            parsed_amount=amount,
            parsed_card_last4=last4,
            matched=bool(matched),
            metadata={},
        )

    if not matched:
        # No pending order/top-up/sub for this amount+last4 — log only.
        # Do not ops-alert or message users (HUMO sees every bank SMS / transfer).
        logger.info("payment_unmatched amount=%s last4=%s event=%s", amount, last4, event.id)
        return None

    if matched.partner_id:
        from .partner_debt import mark_settled

        mark_settled(payment=matched, provider_ref=f"humo:{telegram_message_id or event.id}")
    elif matched.subscription_order_id:
        sub = (
            SubscriptionOrder.objects.select_for_update()
            .filter(id=matched.subscription_order_id)
            .first()
        )
        if not sub or sub.status != SubscriptionOrder.STATUS_PENDING_PAYMENT:
            logger.info(
                "humo_skip_sub_not_pending payment=%s sub=%s status=%s",
                matched.id,
                matched.subscription_order_id,
                getattr(sub, "status", None),
            )
            return None
        if getattr(sub.user, "is_blocked", False):
            logger.info("humo_skip_sub_user_blocked payment=%s sub=%s", matched.id, sub.id)
            try:
                from .ops_alerts import enqueue_ops_alert

                enqueue_ops_alert(
                    f"🧊 HUMO subscription held — user blocked\nPayment: {matched.id}\nUser: #{sub.user_id}"
                )
            except Exception:  # noqa: BLE001
                logger.exception("humo_sub_blocked_alert_failed")
            return None
        matched.subscription_order = sub
        _mark_subscription_paid(
            order=sub,
            payment=matched,
            provider_ref=f"humo:{telegram_message_id or event.id}",
            metadata={"payment_event_id": str(event.id), "card_last4": last4},
        )
    elif matched.crypto_operation_id:
        from .balance_topup import complete_balance_topup_from_payment

        op = (
            CryptoOperation.objects.select_for_update(of=("self",))
            .filter(id=matched.crypto_operation_id)
            .first()
        )
        if not op or op.status != CryptoOperation.STATUS_PENDING:
            if (
                op
                and op.status == CryptoOperation.STATUS_COMPLETED
                and matched.status == Payment.STATUS_SUCCEEDED
            ):
                return matched
            if (
                op
                and op.status == CryptoOperation.STATUS_FROZEN
                and matched.status == Payment.STATUS_SUCCEEDED
            ):
                return matched
            logger.info(
                "humo_skip_topup_not_pending payment=%s op=%s status=%s",
                matched.id,
                matched.crypto_operation_id,
                getattr(op, "status", None),
            )
            return None
        matched.crypto_operation = op
        complete_balance_topup_from_payment(
            op=op,
            payment=matched,
            provider_ref=f"humo:{telegram_message_id or event.id}",
            metadata={"payment_event_id": str(event.id), "card_last4": last4},
        )
    else:
        order = BuyOrder.objects.select_for_update().filter(id=matched.order_id).first()
        if not order or order.status != BuyOrder.STATUS_PENDING_PAYMENT:
            logger.info(
                "humo_skip_order_not_pending payment=%s order=%s status=%s",
                matched.id,
                matched.order_id,
                getattr(order, "status", None),
            )
            try:
                from .ops_alerts import enqueue_ops_loss_alert

                enqueue_ops_loss_alert(
                    kind=f"humo_race_order_already_paid:{matched.id}",
                    text=(
                        "⚠️ HUMO match skipped — order already paid by another method\n"
                        f"Payment: {matched.id}\n"
                        f"Order: {matched.order_id}\n"
                        f"Order status: {getattr(order, 'status', None)}\n"
                        f"Amount: {amount} UZS ****{last4}\n"
                        "Card transfer may still have landed — reconcile manually (no auto-refund)."
                    ),
                    ttl_sec=30 * 60,
                )
            except Exception:  # noqa: BLE001
                logger.exception("humo_race_alert_failed")
            return None
        matched.order = order
        try:
            _mark_order_paid(
                order=order,
                payment=matched,
                provider_ref=f"humo:{telegram_message_id or event.id}",
                metadata={"payment_event_id": str(event.id), "card_last4": last4},
            )
        except ClientError as exc:
            if exc.code in {"ORDER_NOT_PAYABLE", "PAYMENT_NOT_PAYABLE"}:
                logger.info("humo_mark_paid_rejected payment=%s code=%s", matched.id, exc.code)
                return None
            raise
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


def _empty_submitted_payout_claim(order: BuyOrder) -> OnChainTransfer | None:
    return (
        OnChainTransfer.objects.filter(
            order=order,
            kind=OnChainTransfer.KIND_PAYOUT,
            status=OnChainTransfer.STATUS_SUBMITTED,
            tx_hash="",
        )
        .order_by("-created_at")
        .first()
    )


def _payout_claim_fragment_invoked(claim: OnChainTransfer | None) -> bool:
    """True when money/product may already have left for this claim.

    Journal-tracked claims (Stars/Premium) know exactly whether a broadcast happened;
    legacy/Telethon claims only know that the call started.
    """
    if claim is None:
        return False
    return payout_meta_invoked(claim.metadata)


def payout_meta_invoked(meta: Any) -> bool:
    meta = meta if isinstance(meta, dict) else {}
    if meta.get("fragment_tx_tracking"):
        from .fragment_broadcast import may_have_sent

        return may_have_sent(meta)
    return bool(meta.get("fragment_invoke_started") or meta.get("fragment_invoke_started_at"))


def _claim_safe_to_release_for_fragment_retry(claim: OnChainTransfer | None) -> bool:
    """True only when a Fragment Stars/Premium payment cannot have left the wallet yet."""
    if claim is None:
        return True
    meta = claim.metadata if isinstance(claim.metadata, dict) else {}
    from .fragment_broadcast import STATE_NOT_SENT, journal_state, may_have_sent

    if may_have_sent(meta):
        return False
    if meta.get("fragment_tx_tracking"):
        state = journal_state(meta)
        if state and state != STATE_NOT_SENT:
            return False
        return True
    return not payout_meta_invoked(meta)


def _enqueue_payout_verify(order_id: str, *, countdown: int = 180) -> None:
    try:
        from .tasks import verify_ambiguous_payout_task

        transaction.on_commit(
            lambda: verify_ambiguous_payout_task.apply_async(args=[str(order_id)], countdown=countdown)
        )
    except Exception:  # noqa: BLE001
        logger.exception("payout_verify_enqueue_failed order=%s", order_id)


def _stamp_payout_claim_invoke_started(order_id: str, *, tracked: bool = False) -> None:
    """Mark empty payout claim immediately before Fragment/Telethon send.

    Claims without this stamp are safe to retry (worker died before any send).
    ``tracked`` claims additionally get a pre-broadcast journal (Stars/Premium), so
    "invoked" for them means "a broadcast may have happened", not "the call started".
    """
    with transaction.atomic():
        claim = (
            OnChainTransfer.objects.select_for_update()
            .filter(
                order_id=order_id,
                kind=OnChainTransfer.KIND_PAYOUT,
                status=OnChainTransfer.STATUS_SUBMITTED,
                tx_hash="",
            )
            .first()
        )
        if claim is None:
            return
        meta = dict(claim.metadata or {})
        if meta.get("fragment_invoke_started") and (meta.get("fragment_tx_tracking") or not tracked):
            return
        if tracked:
            meta["fragment_tx_tracking"] = True
        meta["fragment_invoke_started"] = True
        meta["fragment_invoke_started_at"] = meta.get("fragment_invoke_started_at") or timezone.now().isoformat()
        claim.metadata = meta
        claim.save(update_fields=["metadata", "updated_at"])


def _release_empty_payout_claim_for_retry(order: BuyOrder, *, reason: str = "") -> bool:
    """Fail empty SUBMITTED payout claim so prepare/Process can retry safely."""
    claim = _empty_submitted_payout_claim(order)
    if claim is None:
        return False
    if not _claim_safe_to_release_for_fragment_retry(claim):
        from .fragment_broadcast import journal_state

        logger.warning(
            "release_empty_payout_claim_refused order=%s reason=%s journal_state=%s",
            order.id,
            (reason or "")[:80],
            journal_state(claim.metadata),
        )
        return False
    meta = dict(claim.metadata or {})
    meta["released_for_retry"] = True
    meta["released_for_retry_at"] = timezone.now().isoformat()
    if reason:
        meta["released_for_retry_reason"] = (reason or "")[:200]
    meta.pop("fragment_invoke_started", None)
    meta.pop("fragment_invoke_started_at", None)
    claim.status = OnChainTransfer.STATUS_FAILED
    claim.metadata = meta
    claim.save(update_fields=["status", "metadata", "updated_at"])
    # Mirror swap claim if it is also an empty SUBMITTED placeholder.
    OnChainTransfer.objects.filter(
        order=order,
        kind=OnChainTransfer.KIND_SWAP,
        status=OnChainTransfer.STATUS_SUBMITTED,
        tx_hash="",
    ).update(status=OnChainTransfer.STATUS_FAILED, updated_at=timezone.now())
    return True


def _block_on_ambiguous_claim(order: BuyOrder) -> dict[str, Any]:
    """Payout may already be on chain — never re-buy; let the chain verifier decide."""
    _enqueue_payout_verify(str(order.id), countdown=5)
    try:
        from .ops_alerts import enqueue_ops_loss_alert

        enqueue_ops_loss_alert(
            kind=f"fulfill_claim_no_hash:{order.id}",
            text=(
                "⚠️ Fulfill paused — payout claim exists without tx_hash\n"
                f"Order №{order.number or order.id}\n"
                "A Fragment payment may already be on chain. Checking the wallet history: "
                "found → order completes, not found → claim released and retried. "
                "Manual: admin «Check payout on chain»."
            ),
            ttl_sec=60 * 60,
        )
    except Exception:  # noqa: BLE001
        logger.exception("fulfill_claim_alert_failed order=%s", order.id)
    return {"ok": False, "error": "fulfill_claim_no_hash", "partial": True}


BALANCE_UNKNOWN_DEFER_SEC = 60
BALANCE_UNKNOWN_MAX_DEFERS = 15

# Transient Fragment errors before a payout broadcast — auto-retry (no ops freeze).
# Never defer FRAGMENT_TX_UNCONFIRMED / post-broadcast codes (double-send risk).
_FRAGMENT_SAFE_DEFER_CODES = frozenset({"FRAGMENT_ERROR", "FRAGMENT_BLOCKED"})
FRAGMENT_FULFILL_DEFER_SEC = 45
# One automatic retry after the first failed attempt, then freeze for admin.
FRAGMENT_FULFILL_MAX_DEFERS = 1

_FRAGMENT_AUTO_RETRY_BLOCK_STATUSES = frozenset(
    {
        BuyOrder.STATUS_COMPLETED,
        BuyOrder.STATUS_CANCELLED,
        BuyOrder.STATUS_EXPIRED,
        BuyOrder.STATUS_FROZEN,
    }
)


def _fragment_fulfill_defer_cache_key(order_id: str) -> str:
    return f"fulfill:fragment_defer:{order_id}"


def abort_fragment_fulfill_retries(order_or_id: BuyOrder | str, *, reason: str = "") -> None:
    """Invalidate pending auto-retries (admin freeze / manual / complete / cancel)."""
    from django.core.cache import cache

    if isinstance(order_or_id, BuyOrder):
        order = order_or_id
        order_id = str(order.id)
    else:
        order_id = str(order_or_id)
        order = BuyOrder.objects.filter(id=order_id).only("metadata").first()
        if order is None:
            cache.delete(_fragment_fulfill_defer_cache_key(order_id))
            return

    cache.delete(_fragment_fulfill_defer_cache_key(order_id))
    meta = dict(order.metadata or {})
    if not meta.get("fragment_fulfill_abort"):
        meta["fragment_fulfill_abort"] = True
        if reason:
            meta["fragment_fulfill_abort_reason"] = (reason or "")[:200]
        meta["fragment_fulfill_abort_at"] = timezone.now().isoformat()
        order.metadata = meta
        order.save(update_fields=["metadata", "updated_at"])


def _clear_fragment_fulfill_abort(meta: dict) -> dict:
    meta = dict(meta or {})
    for key in (
        "fragment_fulfill_abort",
        "fragment_fulfill_abort_reason",
        "fragment_fulfill_abort_at",
    ):
        meta.pop(key, None)
    return meta


def _fragment_auto_retry_allowed(order: BuyOrder) -> bool:
    if getattr(order, "manual_fulfill_only", False):
        return False
    meta = order.metadata if isinstance(order.metadata, dict) else {}
    if meta.get("admin_manual_complete") or meta.get("fragment_fulfill_abort"):
        return False
    if order.status in _FRAGMENT_AUTO_RETRY_BLOCK_STATUSES:
        return False
    return True


def _defer_safe_fragment_fulfill(order: BuyOrder, *, exc: ClientError) -> dict[str, Any] | None:
    """Retry fulfill later when Fragment failed before any broadcast (claim empty).

    Returns None when the defer budget is spent; caller then freezes for manual review.
    """
    if not _fragment_auto_retry_allowed(order):
        logger.info(
            "fulfill_defer_fragment_skipped order=%s code=%s status=%s",
            order.id,
            exc.code,
            order.status,
        )
        return None

    claim = _empty_submitted_payout_claim(order)
    if not _claim_safe_to_release_for_fragment_retry(claim):
        from .fragment_broadcast import journal_state

        logger.warning(
            "fulfill_defer_fragment_refused_unsafe_claim order=%s code=%s journal_state=%s",
            order.id,
            exc.code,
            journal_state(claim.metadata if claim else None),
        )
        return None

    meta = dict(order.metadata or {})
    defers = int(meta.get("fragment_fulfill_defers") or 0)
    if defers >= FRAGMENT_FULFILL_MAX_DEFERS:
        return None
    meta["fragment_fulfill_defers"] = defers + 1
    meta["fragment_fulfill_last_code"] = (exc.code or "")[:64]
    meta["fragment_fulfill_last_reason"] = (exc.client_message or "")[:240]
    meta["fragment_fulfill_last_at"] = timezone.now().isoformat()
    order.metadata = meta
    update_fields = ["metadata", "updated_at"]
    became_fulfilling = False
    if order.status not in {
        BuyOrder.STATUS_PAID,
        BuyOrder.STATUS_FULFILLING,
        BuyOrder.STATUS_SWAPPING,
        BuyOrder.STATUS_SENDING,
    }:
        order.status = BuyOrder.STATUS_FULFILLING
        update_fields.append("status")
        became_fulfilling = True
    order.save(update_fields=update_fields)
    if became_fulfilling:
        schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)

    if claim is not None:
        _release_empty_payout_claim_for_retry(order, reason=f"client_error:{exc.code}")

    order_id = str(order.id)
    dedupe_key = _fragment_fulfill_defer_cache_key(order_id)
    dedupe_ttl = max(30, FRAGMENT_FULFILL_DEFER_SEC - 10)

    def _schedule_retry(oid: str = order_id) -> None:
        from django.core.cache import cache as defer_cache

        from .tasks import schedule_fulfill_buy_order

        if not defer_cache.add(dedupe_key, 1, timeout=dedupe_ttl):
            logger.info("fulfill_defer_fragment_deduped order=%s", oid)
            return
        schedule_fulfill_buy_order(oid, countdown=FRAGMENT_FULFILL_DEFER_SEC)

    transaction.on_commit(_schedule_retry)
    logger.warning(
        "fulfill_deferred_fragment order=%s code=%s defer=%s/%s reason=%s",
        order_id,
        exc.code,
        defers + 1,
        FRAGMENT_FULFILL_MAX_DEFERS,
        (exc.client_message or "")[:300],
    )
    return {"ok": False, "error": exc.code, "deferred": True}


def _defer_on_unknown_balance(order: BuyOrder, *, exc: ClientError) -> dict[str, Any] | None:
    """Fragment balance unreadable (TonAPI/toncenter down) → retry later, don't freeze.

    Returns None once the defer budget is spent; the caller then freezes as usual.
    """
    from .tasks import schedule_fulfill_buy_order

    meta = dict(order.metadata or {})
    defers = int(meta.get("balance_unknown_defers") or 0)
    if defers >= BALANCE_UNKNOWN_MAX_DEFERS:
        return None
    meta["balance_unknown_defers"] = defers + 1
    meta["balance_unknown_last_at"] = timezone.now().isoformat()
    order.metadata = meta
    order.save(update_fields=["metadata", "updated_at"])
    claim = _empty_submitted_payout_claim(order)
    if claim is not None and not _payout_claim_fragment_invoked(claim):
        _release_empty_payout_claim_for_retry(order, reason=f"client_error:{exc.code}")
    order_id = str(order.id)
    transaction.on_commit(
        lambda oid=order_id: schedule_fulfill_buy_order(
            oid, countdown=BALANCE_UNKNOWN_DEFER_SEC
        )
    )
    logger.warning(
        "fulfill_deferred_balance_unknown order=%s defer=%s/%s",
        order_id,
        defers + 1,
        BALANCE_UNKNOWN_MAX_DEFERS,
    )
    return {"ok": False, "error": exc.code, "deferred": True}


# Errors where Fragment/Telethon almost certainly did not deliver product.
_FULFILL_SAFE_RETRY_CODES = frozenset(
    {
        "TREASURY_NOT_FUNDED",
        "LIVE_EXECUTION_REQUIRED",
        "FRAGMENT_NOT_CONFIGURED",
        "FRAGMENT_CONFIG",
        "FRAGMENT_AUTH_REQUIRED",
        "FRAGMENT_AUTH_FAILED",
        "QUOTE_UNAVAILABLE",
        "AMOUNT_OUT_OF_RANGE",
        "INVALID_RECIPIENT",
        "COST_EXCEEDED",
    }
)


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
    """Operational / Fragment errors → frozen (manual review), not client-visible failed."""
    from .nft_inventory import inventory_nft_sale_settled, release_nft_reservation
    from .risk.freeze import FREEZE_SOURCE_SYSTEM, mark_order_frozen

    meta = order.metadata if isinstance(order.metadata, dict) else {}
    inventory_nft = bool(meta.get("inventory")) or bool(
        ((order.stonfi_raw or {}).get("nft") or {}).get("inventory")
    )
    # Inventory transfer already committed — never mark FAILED / re-list the NFT.
    if inventory_nft and inventory_nft_sale_settled(order=order):
        logger.warning(
            "fulfill_recover_settled_inventory order=%s code=%s — completing instead of fail",
            order.id,
            code,
        )
        tx_id = (order.payout_tx_hash or f"nft:{order.id}:recovered").strip()
        _complete_order_from_transfers(
            order,
            dry_run=False,
            swap_tx=tx_id,
            payout_tx=tx_id,
        )
        return

    mark_order_frozen(
        order,
        code=(code or "FULFILLMENT_FAILED"),
        reason=(reason or "Fulfillment held for review"),
        source=FREEZE_SOURCE_SYSTEM,
    )
    # Allow a later Process retry to call Fragment again — empty SUBMITTED claims mean
    # "may have sent" only when we leave them SUBMITTED after a crash mid-call.
    # Journal says a broadcast may have landed → keep SUBMITTED until verified on chain.
    from .fragment_broadcast import may_have_sent

    payout_claim = _empty_submitted_payout_claim(order)
    payout_meta = payout_claim.metadata if payout_claim is not None else None
    if payout_claim is not None and isinstance(payout_meta, dict) and (
        payout_meta.get("fragment_tx_tracking") and may_have_sent(payout_meta)
    ):
        _enqueue_payout_verify(str(order.id))
    else:
        OnChainTransfer.objects.filter(
            order=order,
            tx_hash="",
            status=OnChainTransfer.STATUS_SUBMITTED,
        ).update(status=OnChainTransfer.STATUS_FAILED, updated_at=timezone.now())
    try:
        release_nft_reservation(order=order, restore=True)
    except Exception:
        logger.exception("nft_reservation_release_on_fail order=%s", order.id)
        try:
            from .ops_alerts import enqueue_ops_alert

            enqueue_ops_alert(f"NFT reservation release failed on freeze: order={order.id}")
        except Exception:  # noqa: BLE001
            logger.exception("nft_release_ops_alert_failed order=%s", order.id)
        raise
    if (code or "").strip() in {"TREASURY_NOT_FUNDED", "INSUFFICIENT_TREASURY"}:
        balance_order_id = str(order.id)

        def _notify_low_balance(oid: str = balance_order_id) -> None:
            try:
                from .order_notify import send_order_balance_notify

                send_order_balance_notify(oid)
            except Exception:  # noqa: BLE001
                logger.exception("balance_notify_failed order=%s", oid)

        transaction.on_commit(_notify_low_balance)
    if (code or "").strip() == "TREASURY_NOT_FUNDED":
        try:
            from .binance_topup import enqueue_binance_usdt_topup

            cost = Decimal(order.amount_usdt_cost or 0)
            # Pass raw order cost — maybe_topup sizes shortfall + buffer headroom.
            enqueue_binance_usdt_topup(
                urgent=True,
                need_usdt=cost if cost > 0 else None,
            )
        except Exception:  # noqa: BLE001
            logger.exception("Failed to enqueue Binance USDT top-up for order %s", order.id)
    else:
        try:
            from .binance_topup import enqueue_binance_usdt_topup

            enqueue_binance_usdt_topup()
        except Exception:  # noqa: BLE001
            logger.exception("Failed to enqueue Binance USDT top-up after freeze for order %s", order.id)


def retry_safe_treasury_frozen_orders(*, limit: int = 25) -> dict[str, Any]:
    """Re-queue frozen TREASURY_NOT_FUNDED orders that have no ambiguous payout claim.

    Safe after Binance credit: empty FAILED claims are fine; empty SUBMITTED claims
    without fragment_invoke are released for retry; invoked empty claims stay manual.
    """
    from .models import OnChainTransfer
    from .risk.freeze import FREEZE_SOURCE_SYSTEM

    ambiguous_ids = set()
    for oid, meta in OnChainTransfer.objects.filter(
        kind=OnChainTransfer.KIND_PAYOUT,
        status=OnChainTransfer.STATUS_SUBMITTED,
        tx_hash="",
    ).values_list("order_id", "metadata"):
        if payout_meta_invoked(meta):
            ambiguous_ids.add(oid)

    qs = (
        BuyOrder.objects.filter(
            status=BuyOrder.STATUS_FROZEN,
            freeze_code="TREASURY_NOT_FUNDED",
            freeze_source=FREEZE_SOURCE_SYSTEM,
            manual_fulfill_only=False,
        )
        .exclude(id__in=ambiguous_ids)
        .exclude(user__is_blocked=True)
        .exclude(user__money_ops_frozen=True)
        .order_by("updated_at")[:limit]
    )
    queued = 0
    for order in qs:
        # Legacy uninvoked empty claim → release so prepare can recreate.
        claim = _empty_submitted_payout_claim(order)
        if claim is not None and not _payout_claim_fragment_invoked(claim):
            _release_empty_payout_claim_for_retry(order, reason="treasury_auto_retry")
        order.status = BuyOrder.STATUS_PAID
        order.frozen_at = None
        order.freeze_code = ""
        order.freeze_reason = ""
        order.freeze_source = ""
        order.failure_code = ""
        order.failure_reason = ""
        order.failed_at = None
        meta = dict(order.metadata or {})
        meta["auto_retry_after_treasury_fund"] = timezone.now().isoformat()
        order.metadata = meta
        order.save(
            update_fields=[
                "status",
                "frozen_at",
                "freeze_code",
                "freeze_reason",
                "freeze_source",
                "failure_code",
                "failure_reason",
                "failed_at",
                "metadata",
                "updated_at",
            ]
        )
        from .tasks import schedule_fulfill_buy_order

        schedule_fulfill_buy_order(str(order.id))
        schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)
        queued += 1
        logger.info("retry_safe_treasury_frozen order=%s number=%s", order.id, order.number)
    return {"ok": True, "queued": queued}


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
    order.frozen_at = None
    order.freeze_code = ""
    order.freeze_reason = ""
    order.freeze_source = ""
    order.dry_run = dry_run
    meta = dict(order.metadata or {})
    meta_changed = False
    for key in (
        "fragment_fulfill_defers",
        "fragment_fulfill_last_code",
        "fragment_fulfill_last_reason",
        "fragment_fulfill_last_at",
        "fragment_fulfill_abort",
        "fragment_fulfill_abort_reason",
        "fragment_fulfill_abort_at",
    ):
        if key in meta:
            meta.pop(key, None)
            meta_changed = True
    if meta_changed:
        order.metadata = meta
    update_fields = [
        "status",
        "swap_tx_hash",
        "payout_tx_hash",
        "completed_at",
        "failure_reason",
        "failure_code",
        "frozen_at",
        "freeze_code",
        "freeze_reason",
        "freeze_source",
        "dry_run",
        "updated_at",
    ]
    if meta_changed:
        update_fields.append("metadata")
    order.save(update_fields=update_fields)
    publish_user_event(
        order.user_id,
        ORDER_STATUS_CHANGED,
        data={"order_id": str(order.id), "status": order.status, "dry_run": order.dry_run},
    )
    schedule_ops_order_changed(
        order.id,
        order.status,
        customer_id=None if dry_run else order.user_id,
    )
    from .rewards import schedule_referral_accrual

    schedule_referral_accrual(str(order.id), dry_run=dry_run)
    if not dry_run:
        try:
            from .risk.features import record_successful_money_settle

            record_successful_money_settle(
                user=order.user,
                kind="order",
                amount_uzs=Decimal(order.amount_fiat or 0),
            )
        except Exception:  # noqa: BLE001
            logger.exception("risk_settle_record_failed order=%s", order.id)
        try:
            from .task_progress import on_buy_completed

            on_buy_completed(order.user)
        except Exception:  # noqa: BLE001
            logger.exception("task_progress_buy_failed order=%s", order.id)
        try:
            from .spend_gift_rewards import grant_unlocked_spend_gifts_to_inventory

            grant_unlocked_spend_gifts_to_inventory(order.user)
        except Exception:  # noqa: BLE001
            logger.exception("spend_gift_inventory_grant_failed order=%s", order.id)
        try:
            from .giveaway_tickets import credit_tickets_for_order

            credit_tickets_for_order(order)
        except Exception:  # noqa: BLE001
            logger.exception("giveaway_tickets_credit_failed order=%s", order.id)
        if order.assigned_partner_id:
            try:
                from .partner_debt import sync_debt_freeze

                sync_debt_freeze(order.assigned_partner)
            except Exception:  # noqa: BLE001
                logger.exception("debt_freeze_sync_failed order=%s", order.id)
        try:
            from .event_bus import publish_leaderboard_updated
            from .leaderboards import invalidate_leaderboards_cache
            from .user_profile_photo import nudge_profile_photo_sync

            invalidate_leaderboards_cache()
            publish_leaderboard_updated(order_id=str(order.id))
            if order.user_id:
                user = User.objects.filter(pk=int(order.user_id)).first()
                if user:
                    nudge_profile_photo_sync(user)
        except Exception:  # noqa: BLE001
            logger.exception("leaderboard_cache_invalidate_failed order=%s", order.id)
        try:
            from .order_notify import enqueue_order_completed_notify

            enqueue_order_completed_notify(str(order.id))
        except Exception:  # noqa: BLE001
            logger.exception("order_notify_enqueue_failed order=%s", order.id)
    return {
        "ok": True,
        "status": order.status,
        "dry_run": order.dry_run,
        "swap_tx_hash": order.swap_tx_hash,
        "payout_tx_hash": order.payout_tx_hash,
    }


def _pick_pending_payment_for_admin(order: BuyOrder) -> Payment:
    """Prefer a live pending payment; never force-succeed a cancelled Click/Payme row."""
    payment = (
        order.payments.select_for_update(of=("self",))
        .filter(status=Payment.STATUS_PENDING)
        .order_by("-created_at")
        .first()
    )
    if not payment:
        raise ClientError(
            "PAYMENT_NOT_FOUND",
            "No pending payment to mark paid — open checkout or wait for webhook",
            404,
        )
    return payment


def _alert_if_live_inpay_after_admin_force(order: BuyOrder, *, kind: str) -> None:
    """Ops note when admin force-pay left cancelled Click/Payme URLs that may still charge."""
    live = (
        Payment.objects.filter(
            order=order,
            provider__in=[Payment.PROVIDER_INPAY_CLICK, Payment.PROVIDER_INPAY_PAYME],
            status=Payment.STATUS_CANCELLED,
        )
        .exclude(checkout_url="")
        .exists()
    )
    if not live:
        return
    order_id = str(order.id)
    order_number = order.number

    def _alert() -> None:
        try:
            from .ops_alerts import enqueue_ops_loss_alert

            enqueue_ops_loss_alert(
                kind=f"{kind}:{order_id}",
                text=(
                    "⚠️ Admin force-paid order while Click/Payme URL may still be open\n"
                    f"Order: {order_id} (№{order_number})\n"
                    "Sibling invoices cancelled locally. Late provider charge will not "
                    "auto-credit (order already paid). Reconcile manually if charged "
                    "(no auto-refund)."
                ),
                ttl_sec=30 * 60,
            )
        except Exception:  # noqa: BLE001
            logger.exception("admin_force_live_inpay_alert_failed order=%s", order_id)

    transaction.on_commit(_alert)


def admin_process_order(*, order_id: str) -> dict[str, Any]:
    """Admin: mark pending order paid (no card scrape) and enqueue fulfill."""
    from . import partner_signer
    from .partner_lifecycle import safe_handoff

    safe_handoff(order_id)
    with partner_signer.for_order(order_id), transaction.atomic():
        return _admin_process_order_locked(order_id)


def _admin_process_order_locked(order_id: str) -> dict[str, Any]:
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

    # Hard stop before any status mutation / enqueue — manual mode = no system send.
    if getattr(order, "manual_fulfill_only", False) or is_manual_premium_order(order):
        raise ClientError(
            "ORDER_MANUAL_FULFILL_ONLY",
            "Manual fulfill only is ON — all system fulfill is blocked. "
            "Send Stars yourself, then use Mark as complete.",
            400,
        )

    meta = dict(order.metadata or {})
    if meta.get("admin_manual_complete"):
        raise ClientError(
            "ORDER_ALREADY_MANUAL",
            "Order was marked for manual complete — do not Process (would double-send).",
            400,
        )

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
        payment = _pick_pending_payment_for_admin(order)
        _mark_order_paid(
            order=order,
            payment=payment,
            provider_ref=f"admin:process:{order.id.hex[:12]}",
            metadata={"admin_process": True},
        )
        # Drop sibling Click/Payme/P2P pendings so late URLs don't double-settle attempts.
        from .checkout import cancel_pending_payments_for_target

        cancel_pending_payments_for_target(order=order, skip_in_flight_guard=True)
        _alert_if_live_inpay_after_admin_force(order, kind="admin_process_live_inpay")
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
        schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)
        try:
            from .binance_topup import enqueue_binance_usdt_topup

            enqueue_binance_usdt_topup()
        except Exception:  # noqa: BLE001
            logger.exception("Failed to enqueue Binance USDT top-up after admin retry for order %s", order.id)
    elif order.status == BuyOrder.STATUS_FROZEN:
        raise ClientError(
            "ORDER_FROZEN",
            "Order is frozen — Unfreeze first, then Process (or use Mark complete if Stars already sent).",
            400,
        )
    elif order.status not in set(BuyOrder.ACTIVE_FULFILL_STATUSES):
        raise ClientError("ORDER_NOT_PAYABLE", "Order cannot be processed in its current state", 400)

    meta = dict(order.metadata or {})

    # Ambiguous: Fragment invoke may have already run without a recorded tx_hash.
    empty_claim = _empty_submitted_payout_claim(order)
    if empty_claim is not None and _payout_claim_fragment_invoked(empty_claim):
        from .payout_verify import VERDICT_NOT_SENT, VERDICT_SENT, resolve_ambiguous_payout

        check = resolve_ambiguous_payout(
            str(order.id), apply=True, source="admin_process", requeue=False
        )
        if check.get("verdict") == VERDICT_SENT and check.get("applied"):
            order.refresh_from_db()
            return {
                "ok": True,
                "status": order.status,
                "queued": False,
                "chain_check": check,
            }
        if not (check.get("verdict") == VERDICT_NOT_SENT and check.get("applied")):
            raise ClientError(
                "ORDER_PAYOUT_AMBIGUOUS",
                f"Payout may already have been sent — chain check: {check.get('verdict')} "
                f"({(check.get('reason') or '')[:160]}). Not retrying; "
                "use «Check payout on chain» later or Mark as complete after verifying.",
                409,
            )
        order.refresh_from_db()

    meta = _clear_fragment_fulfill_abort(meta)
    meta["admin_fulfill_requested"] = True
    meta["admin_fulfill_requested_at"] = timezone.now().isoformat()
    order.metadata = meta
    order.save(update_fields=["metadata", "updated_at"])

    # Avoid Unfreeze→Process→re-freeze loop when Fragment is still empty.
    _admin_preflight_treasury(order)

    from .tasks import schedule_fulfill_buy_order

    schedule_fulfill_buy_order(str(order.id))
    return {"ok": True, "status": order.status, "queued": True}


def _admin_preflight_treasury(order: BuyOrder) -> None:
    """If Fragment cannot pay yet, enqueue Binance top-up and refuse Process without re-freezing."""
    meta = order.metadata if isinstance(order.metadata, dict) else {}
    last_code = str(meta.get("last_freeze_code") or "").strip()
    # Always check when last freeze was treasury; also when cost known and no other freeze hint.
    if last_code and last_code != "TREASURY_NOT_FUNDED":
        return
    need = Decimal(order.amount_usdt_cost or 0)
    if need <= 0:
        return
    product = str(meta.get("product_type") or "").strip().lower()
    if product in {"gifts", "nft"}:
        return
    try:
        if product in {"premium", "tg_premium"}:
            quote = fragment_client.get_premium_price_quote(order.quantity)
        else:
            quote = fragment_client.get_stars_price_quote(order.quantity)
        fragment_client.payment_methods_to_try(
            need_usdt=need,
            need_ton=quote.get("ton"),
        )
    except ClientError as exc:
        if (exc.code or "").strip() != "TREASURY_NOT_FUNDED":
            raise
        try:
            from .binance_topup import enqueue_binance_usdt_topup

            enqueue_binance_usdt_topup(urgent=True, need_usdt=need)
        except Exception:  # noqa: BLE001
            logger.exception("admin_process_topup_enqueue_failed order=%s", order.id)
        raise ClientError(
            "TREASURY_NOT_FUNDED",
            "Fragment wallet still underfunded — Binance top-up queued. "
            "Wait until Fragment has USDT/TON, then Process again. "
            "Order was NOT re-frozen.",
            400,
        ) from exc


@transaction.atomic
def admin_cancel_order(*, order_id: str) -> dict[str, Any]:
    """Admin: cancel pending_payment (frees pay slot) or mark failed → cancelled."""
    order = (
        BuyOrder.objects.select_for_update()
        .select_related("asset", "user")
        .filter(id=order_id)
        .first()
    )
    if not order:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
    if order.status == BuyOrder.STATUS_PENDING_PAYMENT:
        meta = dict(order.metadata or {})
        meta["cancel_reason"] = "admin_cancelled"
        order.metadata = meta
        order.save(update_fields=["metadata", "updated_at"])
        _cancel_pending_order_locked(order)
        return {"ok": True, "status": order.status}
    if order.status in {BuyOrder.STATUS_FAILED, BuyOrder.STATUS_FROZEN}:
        order.status = BuyOrder.STATUS_CANCELLED
        order.save(update_fields=["status", "updated_at"])
        abort_fragment_fulfill_retries(order, reason="admin_cancel")
        publish_user_event(
            order.user_id,
            ORDER_STATUS_CHANGED,
            data={"order_id": str(order.id), "status": order.status},
        )
        schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)
        return {"ok": True, "status": order.status}
    raise ClientError(
        "ORDER_NOT_CANCELLABLE",
        "Only pending payment, failed, or frozen orders can be cancelled",
        400,
    )


def _pending_order_ttl_cutoff(*, ttl_minutes: int | None = None) -> tuple[int, datetime]:
    cfg = get_or_create_app_config()
    ttl = int(ttl_minutes) if ttl_minutes is not None else order_pending_ttl_minutes(cfg)
    ttl = max(5, min(ttl, 24 * 60))
    return ttl, timezone.now() - timedelta(minutes=ttl)


def _cancel_stale_pending_order_id(order_id) -> bool:
    with transaction.atomic():
        order = (
            BuyOrder.objects.select_for_update(of=("self",))
            .filter(id=order_id, status=BuyOrder.STATUS_PENDING_PAYMENT)
            .first()
        )
        if not order:
            return False
        meta = dict(order.metadata or {})
        meta["cancel_reason"] = "pending_ttl_expired"
        order.metadata = meta
        order.save(update_fields=["metadata", "updated_at"])
        _cancel_pending_order_locked(order)
        from .order_system_broadcasts import schedule_auto_cancel_notice

        schedule_auto_cancel_notice(order_id=str(order.id))
        return True


def expire_stale_pending_buy_orders_for_user(
    user: User,
    *,
    ttl_minutes: int | None = None,
    limit: int = 12,
) -> int:
    """Lazy TTL cancel on read (orders list/detail) — same rules as the Celery sweeper."""
    _ttl, cutoff = _pending_order_ttl_cutoff(ttl_minutes=ttl_minutes)
    ids = list(
        BuyOrder.objects.filter(
            user=user,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            created_at__lt=cutoff,
        )
        .order_by("created_at")
        .values_list("id", flat=True)[: max(1, int(limit or 12))]
    )
    cancelled = 0
    for order_id in ids:
        if _cancel_stale_pending_order_id(order_id):
            cancelled += 1
    return cancelled


def expire_pending_buy_order_if_stale(order: BuyOrder, *, ttl_minutes: int | None = None) -> bool:
    if order.status != BuyOrder.STATUS_PENDING_PAYMENT:
        return False
    _ttl, cutoff = _pending_order_ttl_cutoff(ttl_minutes=ttl_minutes)
    if order.created_at >= cutoff:
        return False
    return _cancel_stale_pending_order_id(order.id)


def expire_pending_buy_orders(*, ttl_minutes: int | None = None) -> dict[str, int]:
    """Auto-cancel stale pending_payment buy orders (frees unique payment amounts)."""
    ttl, cutoff = _pending_order_ttl_cutoff(ttl_minutes=ttl_minutes)
    cancelled = 0
    qs = (
        BuyOrder.objects.filter(
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            created_at__lt=cutoff,
        )
        .order_by("created_at")
        .values_list("id", flat=True)[:200]
    )
    for order_id in list(qs):
        if _cancel_stale_pending_order_id(order_id):
            cancelled += 1
    if cancelled:
        logger.info("expire_pending_buy_orders cancelled=%s ttl_min=%s", cancelled, ttl)
    return {"cancelled": cancelled, "ttl_minutes": ttl}


def admin_mark_order_complete(*, order_id: str) -> dict[str, Any]:
    """Admin: force-complete without enqueueing fulfill (manual Stars send already done).

    Takes the same Redis fulfill lock so we never race an in-flight Celery broadcast.
    """
    from .locks import try_named_lock

    with try_named_lock(f"fulfill:{order_id}", ttl_seconds=60) as owned:
        if not owned:
            raise ClientError(
                "ORDER_FULFILL_IN_PROGRESS",
                "Fulfillment in progress — wait or retry",
                409,
            )
        return _admin_mark_order_complete_locked(order_id)


@transaction.atomic
def _admin_mark_order_complete_locked(order_id: str) -> dict[str, Any]:
    order = (
        BuyOrder.objects.select_for_update()
        .select_related("asset", "user")
        .filter(id=order_id)
        .first()
    )
    if not order:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
    if order.status == BuyOrder.STATUS_COMPLETED:
        return {"ok": True, "status": order.status, "already_done": True}

    # Stamp immediately under lock so a concurrent Celery fulfill cannot race-send.
    meta = dict(order.metadata or {})
    meta["admin_manual_complete"] = True
    meta["admin_manual_complete_at"] = timezone.now().isoformat()
    order.metadata = meta
    order.save(update_fields=["metadata", "updated_at"])
    abort_fragment_fulfill_retries(order, reason="admin_manual_complete")

    if order.status in {
        BuyOrder.STATUS_CANCELLED,
        BuyOrder.STATUS_EXPIRED,
        BuyOrder.STATUS_QUOTE,
    }:
        raise ClientError(
            "ORDER_NOT_COMPLETABLE",
            "Order cannot be marked complete in its current state",
            400,
        )

    empty_claim = _empty_submitted_payout_claim(order)
    if empty_claim is not None and _payout_claim_fragment_invoked(empty_claim):
        # System may already have sent — still allow complete, but surface the ambiguity.
        logger.warning(
            "admin_mark_complete_with_ambiguous_invoke order=%s number=%s",
            order.id,
            order.number,
        )

    sent = _payout_already_sent(order)
    if sent:
        return _complete_order_from_transfers(
            order,
            dry_run=sent.status == OnChainTransfer.STATUS_DRY_RUN,
            swap_tx=order.swap_tx_hash,
            payout_tx=sent.tx_hash,
        )

    if order.status == BuyOrder.STATUS_PENDING_PAYMENT:
        payment = _pick_pending_payment_for_admin(order)
        _mark_order_paid(
            order=order,
            payment=payment,
            provider_ref=f"admin:mark_complete:{order.id.hex[:12]}",
            metadata={"admin_manual_complete": True},
        )
        from .checkout import cancel_pending_payments_for_target

        cancel_pending_payments_for_target(order=order, skip_in_flight_guard=True)
        _alert_if_live_inpay_after_admin_force(order, kind="admin_complete_live_inpay")
    elif order.status not in {
        *BuyOrder.ACTIVE_FULFILL_STATUSES,
        BuyOrder.STATUS_FAILED,
        BuyOrder.STATUS_FROZEN,
    }:
        raise ClientError(
            "ORDER_NOT_COMPLETABLE",
            "Order cannot be marked complete in its current state",
            400,
        )

    if order.status == BuyOrder.STATUS_FROZEN:
        meta = dict(order.metadata or {})
        meta.pop("frozen_from_status", None)
        order.metadata = meta
        order.frozen_at = None
        order.freeze_code = ""
        order.freeze_reason = ""
        order.freeze_source = ""

    meta = dict(order.metadata or {})
    meta["admin_manual_complete"] = True
    meta["admin_manual_complete_at"] = timezone.now().isoformat()
    order.metadata = meta
    order.save(
        update_fields=[
            "metadata",
            "frozen_at",
            "freeze_code",
            "freeze_reason",
            "freeze_source",
            "updated_at",
        ]
    )
    result = _complete_order_from_transfers(
        order,
        dry_run=False,
        swap_tx=order.swap_tx_hash or "",
        payout_tx=order.payout_tx_hash or "",
    )
    result["manual"] = True
    return result


def fulfill_order(order_id: str) -> dict[str, Any]:
    """Buy Telegram Stars or Premium on Fragment after fiat payment.

    Spends USDT on TON when funded; falls back to native TON (wallet GRAM/TON)
    when USDT is short. Money-safety:
    - prepare claims + treasury debit before calling Fragment
    - payout claim tx_hash = Fragment transaction id (idempotent resume)
    - COMPLETED only after a successful Fragment purchase result
    - Redis fulfill lock prevents two workers racing the same order
    - manual_fulfill_only / admin_manual_complete never touch Fragment
    """
    from .locks import try_named_lock

    # Cheap pre-lock gate so queued Celery jobs die immediately when manual ON.
    order_gate = BuyOrder.objects.filter(id=order_id).select_related("asset").only(
        "manual_fulfill_only", "metadata", "amount_crypto", "asset_id", "asset__symbol", "asset__metadata"
    ).first()
    if order_gate is not None:
        if getattr(order_gate, "manual_fulfill_only", False) or is_manual_premium_order(order_gate):
            logger.info("fulfill_skip_manual_only_early order=%s", order_id)
            return {"ok": False, "error": "manual_fulfill_only", "skipped": True}
        meta_gate = order_gate.metadata if isinstance(order_gate.metadata, dict) else {}
        if meta_gate.get("admin_manual_complete"):
            logger.info("fulfill_skip_admin_manual_complete_early order=%s", order_id)
            return {"ok": False, "error": "admin_manual_complete", "skipped": True}

    with try_named_lock(f"fulfill:{order_id}", ttl_seconds=900) as owned:
        if not owned:
            logger.info("fulfill_skipped_lock order=%s", order_id)
            return {"ok": False, "error": "fulfill_in_progress"}
        from . import partner_signer
        from .partner_lifecycle import safe_handoff

        safe_handoff(order_id)
        with partner_signer.for_order(order_id):
            return _fulfill_order_locked(order_id)


def _fulfill_order_locked(order_id: str) -> dict[str, Any]:
    try:
        from .risk.fingerprint import KIND_FULFILL_START, SOURCE_WORKER, persist_action_snapshot
        from .models import BuyOrder as _BO

        order_pre = _BO.objects.select_related("user").filter(id=order_id).first()
        if order_pre is not None:
            persist_action_snapshot(
                user=order_pre.user,
                kind=KIND_FULFILL_START,
                snapshot=None,
                subject=order_pre,
                source=SOURCE_WORKER,
            )
    except Exception:  # noqa: BLE001
        logger.exception("fulfill_start_snapshot_failed order=%s", order_id)

    prepared = _fulfill_prepare(order_id)
    if prepared.get("done"):
        return prepared["result"]
    if not prepared.get("ok"):
        return {"ok": False, "error": prepared.get("error", "prepare_failed")}

    order_id_str = str(prepared["order_id"])
    username = prepared["username"]
    quantity = int(prepared["quantity"])
    need_usdt = prepared.get("need_usdt")
    product = str(prepared.get("product_type") or PRODUCT_STARS)

    try:
        # Wallet/method selection can raise TREASURY_NOT_FUNDED before any send.
        # Stamp only after this gate so underfunded orders never look "maybe sent".
        if product in {PRODUCT_STARS, PRODUCT_PREMIUM} and need_usdt is not None:
            quote = (
                fragment_client.get_premium_price_quote(quantity)
                if product == PRODUCT_PREMIUM
                else fragment_client.get_stars_price_quote(quantity)
            )
            fragment_client.payment_methods_to_try(
                need_usdt=Decimal(need_usdt),
                need_ton=quote.get("ton"),
            )

        _stamp_payout_claim_invoke_started(
            order_id_str, tracked=product in {PRODUCT_STARS, PRODUCT_PREMIUM}
        )

        if product == PRODUCT_GIFTS:
            from .gift_fulfillment import fulfill_gift_order

            order_row = (
                BuyOrder.objects.select_related("asset", "user").filter(id=order_id_str).first()
            )
            if not order_row:
                return {"ok": False, "error": "not_found"}
            gift_result = fulfill_gift_order(order_row)
            tx_id = f"gift:{order_id_str}:{gift_result.get('gift_id') or quantity}"
            result = {
                "transaction_id": tx_id,
                "payment_method": fragment_client.FRAGMENT_PAYMENT_USDT,
                "attempted_methods": [fragment_client.FRAGMENT_PAYMENT_USDT],
                "gift": gift_result,
            }
        elif product == PRODUCT_NFT:
            from .nft_fulfillment import fulfill_nft_order

            order_row = (
                BuyOrder.objects.select_related("asset", "user").filter(id=order_id_str).first()
            )
            if not order_row:
                return {"ok": False, "error": "not_found"}
            nft_result = fulfill_nft_order(order_row)
            tx_id = f"nft:{order_id_str}:{nft_result.get('slug') or quantity}"
            result = {
                "transaction_id": tx_id,
                "payment_method": fragment_client.FRAGMENT_PAYMENT_USDT,
                "attempted_methods": [fragment_client.FRAGMENT_PAYMENT_USDT],
                "nft": nft_result,
            }
        elif product == PRODUCT_PREMIUM:
            with fragment_broadcast.guard_order(order_id_str):
                result = fragment_client.purchase_premium(
                    username=username,
                    months=quantity,
                    need_usdt=need_usdt,
                )
        else:
            with fragment_broadcast.guard_order(order_id_str):
                result = fragment_client.purchase_stars(
                    username=username,
                    quantity=quantity,
                    need_usdt=need_usdt,
                )
        tx_id = (result.get("transaction_id") or "").strip()
        if not tx_id:
            raise ClientError("FRAGMENT_FULFILL_FAILED", "Fragment returned no transaction id", 502)
        _record_broadcast_hash(
            order_id=order_id_str,
            kind=OnChainTransfer.KIND_PAYOUT,
            tx_hash=tx_id,
            order_field="payout_tx_hash",
        )
        _record_broadcast_hash(
            order_id=order_id_str,
            kind=OnChainTransfer.KIND_SWAP,
            tx_hash=tx_id,
            order_field="swap_tx_hash",
        )
    except ClientError as exc:
        with transaction.atomic():
            order = BuyOrder.objects.select_for_update().filter(id=order_id_str).first()
            if order and order.status != BuyOrder.STATUS_COMPLETED:
                if _payout_already_sent(order):
                    logger.warning(
                        "fulfill_partial order=%s code=%s — hash saved, not marking failed",
                        order.id,
                        exc.code,
                    )
                    try:
                        from .ops_alerts import enqueue_ops_loss_alert

                        enqueue_ops_loss_alert(
                            kind=f"fulfill_partial:{order.id}",
                            text=(
                                "⚠️ Partial fulfill — product may already be sent\n"
                                f"Order №{order.number or order.id}\n"
                                f"Status: {order.status}\n"
                                f"Code: {exc.code}\n"
                                f"Reason: {(exc.client_message or '')[:240]}\n"
                                "Payout tx_hash exists but order is not COMPLETED. "
                                "Finish in admin (Process / Mark complete) — beat will not retry."
                            ),
                            ttl_sec=60 * 60,
                        )
                    except Exception:  # noqa: BLE001
                        logger.exception("fulfill_partial_ops_alert_failed")
                    return {"ok": False, "error": exc.code, "partial": True}
                empty_claim = _empty_submitted_payout_claim(order)
                # Gift not delivered → cancel + credit Stars balance (never leave stuck claim).
                if product == PRODUCT_GIFTS:
                    from .gift_fulfillment import (
                        GIFT_SAFE_REFUND_CODES,
                        cancel_gift_order_with_star_refund,
                    )

                    if exc.code in GIFT_SAFE_REFUND_CODES or (
                        empty_claim is not None and not _payout_claim_fragment_invoked(empty_claim)
                    ):
                        cancel_gift_order_with_star_refund(
                            order,
                            code=exc.code,
                            reason=exc.client_message or "",
                        )
                        return {"ok": False, "error": exc.code, "gift_refunded": True}
                if exc.code == "TREASURY_BALANCE_UNKNOWN" and not _payout_claim_fragment_invoked(
                    empty_claim
                ):
                    deferred = _defer_on_unknown_balance(order, exc=exc)
                    if deferred is not None:
                        return deferred
                journal_may_have_sent = bool(
                    empty_claim is not None
                    and (empty_claim.metadata or {}).get("fragment_tx_tracking")
                    and _payout_claim_fragment_invoked(empty_claim)
                )
                # Underfunded/config OR claim never stamped → safe to release + freeze/retry.
                safe_retry = (
                    empty_claim is not None
                    and not journal_may_have_sent
                    and (
                        exc.code in _FULFILL_SAFE_RETRY_CODES
                        or not _payout_claim_fragment_invoked(empty_claim)
                    )
                )
                if safe_retry:
                    if exc.code in _FRAGMENT_SAFE_DEFER_CODES:
                        deferred = _defer_safe_fragment_fulfill(order, exc=exc)
                        if deferred is not None:
                            return deferred
                    _release_empty_payout_claim_for_retry(
                        order, reason=f"client_error:{exc.code}"
                    )
                    freeze_reason = exc.client_message or ""
                    defers = int((order.metadata or {}).get("fragment_fulfill_defers") or 0)
                    if defers:
                        freeze_reason = (
                            f"{freeze_reason} (auto-retries exhausted: "
                            f"{defers}/{FRAGMENT_FULFILL_MAX_DEFERS})"
                        )[:255]
                    _mark_order_failed(order, code=exc.code, reason=freeze_reason)
                    logger.warning(
                        "fulfill_safe_retry_freeze order=%s code=%s reason=%s",
                        order.id,
                        exc.code,
                        freeze_reason[:300],
                    )
                    return {"ok": False, "error": exc.code}
                if empty_claim is not None:
                    logger.warning(
                        "fulfill_claim_ambiguous order=%s number=%s code=%s reason=%s",
                        order.id,
                        order.number,
                        exc.code,
                        (exc.client_message or "")[:300],
                    )
                    _enqueue_payout_verify(str(order.id))
                    try:
                        from .ops_alerts import enqueue_ops_loss_alert

                        enqueue_ops_loss_alert(
                            kind=f"fulfill_claim_ambiguous:{order.id}",
                            text=(
                                "⚠️ Fulfill error after payout claim — verifying on chain\n"
                                f"Order №{order.number or order.id}\n"
                                f"Status: {order.status}\n"
                                f"Code: {exc.code}\n"
                                f"Reason: {(exc.client_message or '')[:240]}\n"
                                "Auto chain check in ~3 min: found → order completes, "
                                "not found → claim released and retried. "
                                "Manual: admin «Check payout on chain»."
                            ),
                            ttl_sec=60 * 60,
                        )
                    except Exception:  # noqa: BLE001
                        logger.exception("fulfill_claim_ambiguous_alert_failed")
                    return {"ok": False, "error": exc.code, "partial": True}
                _mark_order_failed(order, code=exc.code, reason=exc.client_message)
        logger.warning("fulfill_failed order=%s code=%s", order_id_str, exc.code)
        return {"ok": False, "error": exc.code}
    except Exception:  # noqa: BLE001
        with transaction.atomic():
            order = BuyOrder.objects.select_for_update().filter(id=order_id_str).first()
            if order and order.status != BuyOrder.STATUS_COMPLETED:
                if _payout_already_sent(order):
                    logger.exception("fulfill_partial_crash order=%s", order.id)
                    try:
                        from .ops_alerts import enqueue_ops_loss_alert

                        enqueue_ops_loss_alert(
                            kind=f"fulfill_partial:{order.id}",
                            text=(
                                "⚠️ Partial fulfill crash — product may already be sent\n"
                                f"Order №{order.number or order.id}\n"
                                f"Status: {order.status}\n"
                                "Crash after payout hash. Finish in admin — beat will not retry."
                            ),
                            ttl_sec=60 * 60,
                        )
                    except Exception:  # noqa: BLE001
                        logger.exception("fulfill_partial_crash_ops_alert_failed")
                    return {"ok": False, "error": "internal", "partial": True}
                empty_claim = _empty_submitted_payout_claim(order)
                if empty_claim is not None and not _payout_claim_fragment_invoked(empty_claim):
                    _release_empty_payout_claim_for_retry(
                        order, reason="crash_before_invoke"
                    )
                    _mark_order_failed(
                        order, code="FULFILLMENT_FAILED", reason="Fulfillment failed"
                    )
                    return {"ok": False, "error": "internal"}
                if empty_claim is not None:
                    _enqueue_payout_verify(str(order.id))
                    try:
                        from .ops_alerts import enqueue_ops_loss_alert

                        enqueue_ops_loss_alert(
                            kind=f"fulfill_claim_ambiguous:{order.id}",
                            text=(
                                "⚠️ Fulfill crash after payout claim — verifying on chain\n"
                                f"Order №{order.number or order.id}\n"
                                f"Status: {order.status}\n"
                                "Auto chain check in ~3 min; manual: admin «Check payout on chain»."
                            ),
                            ttl_sec=60 * 60,
                        )
                    except Exception:  # noqa: BLE001
                        logger.exception("fulfill_claim_crash_alert_failed")
                    return {"ok": False, "error": "internal", "partial": True}
                _mark_order_failed(order, code="FULFILLMENT_FAILED", reason="Fulfillment failed")
        logger.exception("fulfill_crashed order=%s", order_id_str)
        return {"ok": False, "error": "internal"}

    paid_with = (result.get("payment_method") or fragment_client.FRAGMENT_PAYMENT_METHOD).strip()
    spend_symbol = "TON" if paid_with == fragment_client.FRAGMENT_PAYMENT_TON else "USDT"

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

        raw = dict(order.stonfi_raw or {})
        raw.update(
            {
                "provider": (
                    "telethon+fragment" if product in {PRODUCT_GIFTS, PRODUCT_NFT} else "fragment"
                ),
                "product_type": product,
                "payment_method": paid_with,
                "attempted_methods": result.get("attempted_methods") or [paid_with],
                "spend_asset": spend_symbol,
                "quantity": quantity,
            }
        )
        if product == PRODUCT_GIFTS and isinstance(result.get("gift"), dict):
            raw["gift_fulfillment"] = result["gift"]
        if product == PRODUCT_NFT and isinstance(result.get("nft"), dict):
            raw["nft_fulfillment"] = result["nft"]
        order.stonfi_raw = raw
        order.save(update_fields=["stonfi_raw", "updated_at"])

        payout_tx = (order.payout_tx_hash or tx_id).strip()
        OnChainTransfer.objects.filter(idempotency_key=f"swap:{order.id}").update(
            tx_hash=payout_tx,
            status=OnChainTransfer.STATUS_CONFIRMED,
            asset_symbol=spend_symbol,
            metadata=result,
            updated_at=timezone.now(),
        )
        OnChainTransfer.objects.filter(idempotency_key=f"payout:{order.id}").update(
            tx_hash=payout_tx,
            status=OnChainTransfer.STATUS_CONFIRMED,
            metadata=result,
            updated_at=timezone.now(),
        )
        completed = _complete_order_from_transfers(
            order,
            dry_run=False,
            swap_tx=payout_tx,
            payout_tx=payout_tx,
        )
    try:
        from .binance_topup import enqueue_binance_usdt_topup

        enqueue_binance_usdt_topup(spent=True)
    except Exception:  # noqa: BLE001
        logger.exception("Failed to enqueue Binance USDT top-up after order %s", order_id_str)
    return completed


def execution_enabled() -> bool:
    """Kill-switch: admin can block live fulfillment via the wallet toggle."""
    wallet = get_wallet()
    if wallet is None:
        return False
    return bool(wallet.swap_execution_enabled)


def _fulfill_prepare(order_id: str) -> dict[str, Any]:
    """Commit cost, treasury debit, and empty payout claim before touching Fragment."""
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

        if order.status == BuyOrder.STATUS_FROZEN:
            return {"ok": False, "error": "frozen"}

        if getattr(order, "manual_fulfill_only", False) or is_manual_premium_order(order):
            logger.info("fulfill_skip_manual_only order=%s", order.id)
            return {"ok": False, "error": "manual_fulfill_only", "skipped": True}

        meta_gate0 = order.metadata if isinstance(order.metadata, dict) else {}
        if meta_gate0.get("admin_manual_complete"):
            logger.info("fulfill_skip_admin_manual_complete order=%s", order.id)
            return {"ok": False, "error": "admin_manual_complete", "skipped": True}

        if getattr(order.user, "is_blocked", False):
            from .risk.freeze import FREEZE_SOURCE_SYSTEM, mark_order_frozen

            mark_order_frozen(
                order,
                code="USER_BLOCKED",
                reason="User is blocked — fulfillment held",
                source=FREEZE_SOURCE_SYSTEM,
            )
            return {"ok": False, "error": "user_blocked"}

        from .risk.freeze import FREEZE_SOURCE_SYSTEM, mark_order_frozen, user_money_ops_frozen

        if user_money_ops_frozen(order.user):
            admin_frozen = bool(getattr(order.user, "money_ops_frozen", False))
            mark_order_frozen(
                order,
                code="ACCOUNT_FROZEN" if admin_frozen else "RISK_HOLD",
                reason=(
                    "Account money operations frozen — fulfillment held"
                    if admin_frozen
                    else "Account under review — fulfillment held"
                ),
                source=FREEZE_SOURCE_SYSTEM,
                arm_account_hold=False,
                alert=False,
            )
            return {"ok": False, "error": "account_frozen"}

        already_payout = _payout_already_sent(order)
        if already_payout:
            result = _complete_order_from_transfers(
                order,
                dry_run=False,
                swap_tx=order.swap_tx_hash or already_payout.tx_hash,
                payout_tx=already_payout.tx_hash,
            )
            return {"ok": True, "done": True, "result": result}

        if order.status not in set(BuyOrder.ACTIVE_FULFILL_STATUSES):
            return {"ok": False, "error": f"bad_status:{order.status}"}

        meta_gate = order.metadata if isinstance(order.metadata, dict) else {}
        inventory_gate = bool(meta_gate.get("inventory")) or bool(
            ((order.stonfi_raw or {}).get("nft") or {}).get("inventory")
        )
        product_gate = str(
            meta_gate.get("product_type") or asset_product_type(order.asset)
        ).strip().lower()
        from . import partner_signer

        signer = partner_signer.current()
        if order.assigned_partner_id:
            # A partner order is paid from the partner wallet or not at all.
            error = None
            if product_gate not in {PRODUCT_STARS, PRODUCT_PREMIUM}:
                error = ("PARTNER_PRODUCT_UNSUPPORTED", "Partners can only fulfil Stars and Premium")
            elif signer is None or not signer.mnemonic:
                error = ("PARTNER_WALLET_UNAVAILABLE", "Partner has no wallet to pay this order")
            if error:
                _mark_order_failed(order, code=error[0], reason=error[1])
                return {"ok": False, "error": error[0]}
        elif signer is not None:
            return {"ok": False, "error": "provider_changed"}

        if not (product_gate == PRODUCT_NFT and inventory_gate):
            if not fragment_client.is_configured() or not execution_enabled():
                _mark_order_failed(
                    order,
                    code="LIVE_EXECUTION_REQUIRED",
                    reason="Live execution is disabled or Fragment wallet is not configured",
                )
                return {"ok": False, "error": "LIVE_EXECUTION_REQUIRED"}

        order.dry_run = False
        order.status = BuyOrder.STATUS_FULFILLING
        order.save(update_fields=["status", "dry_run", "updated_at"])
        publish_user_event(
            order.user_id, ORDER_STATUS_CHANGED, data={"order_id": str(order.id), "status": order.status}
        )
        schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)

        try:
            meta = order.metadata if isinstance(order.metadata, dict) else {}
            product = str(meta.get("product_type") or asset_product_type(order.asset)).strip().lower()
            if product not in {PRODUCT_STARS, PRODUCT_PREMIUM, PRODUCT_GIFTS, PRODUCT_NFT}:
                product = PRODUCT_STARS
            inventory_nft = product == PRODUCT_NFT and (
                bool(meta.get("inventory"))
                or bool(((order.stonfi_raw or {}).get("nft") or {}).get("inventory"))
            )

            need_usdt = Decimal(order.amount_usdt_cost or 0)
            if inventory_nft:
                need_usdt = Decimal("0")
                order.amount_usdt_cost = need_usdt
                order.save(update_fields=["amount_usdt_cost", "updated_at"])
            elif need_usdt <= 0:
                if product == PRODUCT_PREMIUM:
                    if is_manual_premium_months(order.quantity):
                        need_usdt = premium_usdt_cost_for_quote(None, order.quantity)
                    else:
                        need_usdt = fragment_client.get_premium_usd_price(order.quantity)
                else:
                    # Stars + gifts: quantity is star count.
                    need_usdt = fragment_client.get_stars_usd_price(order.quantity)
                # Guard market moves against pre-discount charge. Subscription discounts
                # intentionally allow fill below post-discount amount_usdt_charged.
                charged = Decimal(order.amount_usdt_charged or 0)
                disc = Decimal(order.subscription_discount_percent or 0)
                pricing = (order.stonfi_raw if isinstance(order.stonfi_raw, dict) else {}).get("pricing") or {}
                full_raw = pricing.get("amount_usdt_charged_full")
                if full_raw not in (None, ""):
                    ceiling = Decimal(str(full_raw))
                elif disc > 0 and disc < 100 and charged > 0:
                    ceiling = (charged * Decimal("100") / (Decimal("100") - disc)).quantize(
                        USDT_DECIMALS, rounding=ROUND_HALF_UP
                    )
                else:
                    ceiling = charged
                if ceiling > 0 and need_usdt > ceiling:
                    raise ClientError(
                        "COST_EXCEEDED",
                        "Market moved — order cannot be filled without a loss",
                        409,
                    )
                prev = order.stonfi_raw if isinstance(order.stonfi_raw, dict) else {}
                order.amount_usdt_cost = need_usdt
                order.stonfi_raw = {
                    **prev,
                    "provider": "fragment",
                    "product_type": product,
                    "payment_method": "auto",  # resolved at purchase: usdt_ton | ton
                    "payment_methods": [
                        fragment_client.FRAGMENT_PAYMENT_USDT,
                        fragment_client.FRAGMENT_PAYMENT_TON,
                    ],
                    "quantity": order.quantity,
                    "usd_price": str(need_usdt),
                }
                order.save(update_fields=["amount_usdt_cost", "stonfi_raw", "updated_at"])

            username = (order.recipient or order.destination_address or "").lstrip("@")
            if inventory_nft:
                username = username or "inventory"
            elif not username:
                raise ClientError("INVALID_RECIPIENT", "Order is missing recipient username", 400)
            quantity = order.quantity

            # Paid orders must have USDT cover even if payment matched before this fix.
            usdt_cover = Decimal(order.amount_usdt_charged or 0)
            if usdt_cover > 0:
                apply_treasury_entry(
                    entry_type=TreasuryLedgerEntry.CREDIT,
                    amount=usdt_cover,
                    reason="order_usdt_cover",
                    idempotency_key=f"order_usdt_cover:{order.id}",
                    asset_symbol="USDT",
                    order=order,
                    metadata={"order_id": str(order.id), "source": "fulfill_prepare"},
                )

            if product == PRODUCT_PREMIUM:
                treasury_reason = "fragment_premium_buy"
                treasury_key = f"fragment_premium:{order.id}"
                product_label = "premium"
            elif product == PRODUCT_GIFTS:
                treasury_reason = "fragment_gifts_buy"
                treasury_key = f"fragment_gifts:{order.id}"
                product_label = "gifts"
            elif product == PRODUCT_NFT and inventory_nft:
                treasury_reason = "nft_inventory_sale"
                treasury_key = f"nft_inventory:{order.id}"
                product_label = "nft"
            elif product == PRODUCT_NFT:
                treasury_reason = "fragment_nft_buy"
                treasury_key = f"fragment_nft:{order.id}"
                product_label = "nft"
            else:
                treasury_reason = "fragment_stars_buy"
                treasury_key = f"fragment_stars:{order.id}"
                product_label = "stars"
            provider_label = (
                "custody"
                if inventory_nft
                else ("telethon+fragment" if product in {PRODUCT_GIFTS, PRODUCT_NFT} else "fragment")
            )
            treasury_row = None
            if need_usdt > 0:
                treasury_row = apply_treasury_entry(
                    entry_type=TreasuryLedgerEntry.DEBIT,
                    amount=need_usdt,
                    reason=treasury_reason,
                    idempotency_key=treasury_key,
                    order=order,
                    metadata={
                        "asset": order.asset.symbol,
                        "product_type": product,
                        "quantity": quantity,
                        "recipient": username,
                        "payment_method": "auto",
                        "payment_methods": [
                            fragment_client.FRAGMENT_PAYMENT_USDT,
                            fragment_client.FRAGMENT_PAYMENT_TON,
                        ],
                    },
                )

            # Release uninvoked empty claims BEFORE preflight so Process/retry
            # re-checks Fragment balance and can enqueue Binance when short.
            existing_payout = OnChainTransfer.objects.filter(
                idempotency_key=f"payout:{order.id}"
            ).first()
            if (
                existing_payout is not None
                and existing_payout.status == OnChainTransfer.STATUS_SUBMITTED
                and not (existing_payout.tx_hash or "").strip()
                and not _payout_claim_fragment_invoked(existing_payout)
            ):
                logger.warning(
                    "fulfill_release_uninvoked_claim_preflight order=%s",
                    order.id,
                )
                _release_empty_payout_claim_for_retry(
                    order, reason="prepare_preflight_uninvoked"
                )
                existing_payout = OnChainTransfer.objects.filter(
                    idempotency_key=f"payout:{order.id}"
                ).first()

            # Preflight Fragment wallet BEFORE (re)creating SUBMITTED claims.
            # Skip only for invoked empty claims (may already be sent).
            if need_usdt > 0 and not inventory_nft:
                skip_preflight = (
                    existing_payout is not None
                    and existing_payout.status == OnChainTransfer.STATUS_SUBMITTED
                    and not (existing_payout.tx_hash or "").strip()
                    and _payout_claim_fragment_invoked(existing_payout)
                )
                if not skip_preflight:
                    balances = fragment_client.get_wallet_balances_for_payment()
                    methods = fragment_client.payment_methods_to_try(
                        need_usdt=need_usdt,
                        balances=balances,
                    )
                    prev_raw = order.stonfi_raw if isinstance(order.stonfi_raw, dict) else {}
                    order.stonfi_raw = {
                        **prev_raw,
                        "payment_methods": methods,
                        "preflight_balances": {
                            "usdt": str(balances.get("balance_usdt") or 0),
                            "usdt_source": str(balances.get("usdt_source") or ""),
                            "ton": str(
                                balances.get("balance_ton")
                                or balances.get("balance_gram")
                                or 0
                            ),
                        },
                    }
                    order.save(update_fields=["stonfi_raw", "updated_at"])

            OnChainTransfer.objects.get_or_create(
                idempotency_key=f"swap:{order.id}",
                defaults={
                    "order": order,
                    "kind": OnChainTransfer.KIND_SWAP,
                    "status": OnChainTransfer.STATUS_SUBMITTED,
                    "asset_symbol": "USDT",
                    "amount": need_usdt,
                    "from_address": "custody:inventory" if inventory_nft else "fragment:wallet",
                    "to_address": f"{product_label}:@{username}",
                    "tx_hash": (order.swap_tx_hash or ""),
                    "treasury_entry": treasury_row,
                    "metadata": {
                        "claim": True,
                        "provider": provider_label,
                        "product_type": product,
                    },
                },
            )
            payout_claim, payout_created = OnChainTransfer.objects.get_or_create(
                idempotency_key=f"payout:{order.id}",
                defaults={
                    "order": order,
                    "kind": OnChainTransfer.KIND_PAYOUT,
                    "status": OnChainTransfer.STATUS_SUBMITTED,
                    "asset_symbol": order.asset.symbol,
                    "amount": order.amount_crypto,
                    "from_address": (
                        "custody:inventory"
                        if inventory_nft
                        else "telethon:gifts"
                        if product == PRODUCT_GIFTS
                        else "telethon:nft"
                        if product == PRODUCT_NFT
                        else "fragment:wallet"
                    ),
                    "to_address": username,
                    "tx_hash": "",
                    "treasury_entry": treasury_row,
                    "metadata": {
                        "claim": True,
                        "provider": provider_label,
                        "product_type": product,
                    },
                },
            )
            if payout_claim.tx_hash:
                result = _complete_order_from_transfers(
                    order,
                    dry_run=False,
                    swap_tx=order.swap_tx_hash or payout_claim.tx_hash,
                    payout_tx=payout_claim.tx_hash,
                )
                return {"ok": True, "done": True, "result": result}

            # Existing SUBMITTED claim with empty hash:
            # - no fragment_invoke stamp → worker died before send → safe retry
            # - invoke stamped → may already be sent → ops must Mark complete
            if (
                not payout_created
                and payout_claim.status == OnChainTransfer.STATUS_SUBMITTED
                and not (payout_claim.tx_hash or "").strip()
            ):
                if not _payout_claim_fragment_invoked(payout_claim):
                    logger.warning(
                        "fulfill_release_uninvoked_claim order=%s — safe retry",
                        order.id,
                    )
                    _release_empty_payout_claim_for_retry(
                        order, reason="prepare_uninvoked_claim"
                    )
                    payout_claim.refresh_from_db()
                else:
                    return _block_on_ambiguous_claim(order)

            # FAILED empty claim from a recorded error — allow a fresh attempt,
            # unless the broadcast journal says money may already be on chain.
            if (
                payout_claim.status == OnChainTransfer.STATUS_FAILED
                and not (payout_claim.tx_hash or "").strip()
                and (payout_claim.metadata or {}).get("fragment_tx_tracking")
                and _payout_claim_fragment_invoked(payout_claim)
            ):
                return _block_on_ambiguous_claim(order)
            if payout_claim.status == OnChainTransfer.STATUS_FAILED and not (
                payout_claim.tx_hash or ""
            ).strip():
                payout_claim.status = OnChainTransfer.STATUS_SUBMITTED
                meta = dict(payout_claim.metadata or {})
                meta["retried_after_fail"] = True
                meta.pop("fragment_invoke_started", None)
                meta.pop("fragment_invoke_started_at", None)
                meta.pop("released_for_retry", None)
                payout_claim.metadata = meta
                payout_claim.save(update_fields=["status", "metadata", "updated_at"])
                OnChainTransfer.objects.filter(
                    order=order,
                    kind=OnChainTransfer.KIND_SWAP,
                    status=OnChainTransfer.STATUS_FAILED,
                    tx_hash="",
                ).update(status=OnChainTransfer.STATUS_SUBMITTED, updated_at=timezone.now())

            return {
                "ok": True,
                "done": False,
                "order_id": order.id,
                "username": username,
                "quantity": quantity,
                "need_usdt": need_usdt,
                "product_type": product,
            }
        except ClientError as exc:
            if exc.code == "TREASURY_BALANCE_UNKNOWN":
                deferred = _defer_on_unknown_balance(order, exc=exc)
                if deferred is not None:
                    return deferred
            _mark_order_failed(order, code=exc.code, reason=exc.client_message)
            logger.warning("fulfill_prepare_failed order=%s code=%s", order.id, exc.code)
            return {"ok": False, "error": exc.code}
        except Exception:  # noqa: BLE001
            _mark_order_failed(order, code="FULFILLMENT_FAILED", reason="Fulfillment failed")
            logger.exception("fulfill_prepare_crashed order=%s", order.id)
            return {"ok": False, "error": "internal"}
