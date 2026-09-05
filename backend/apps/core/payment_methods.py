"""Payment method availability + checkout fees for Mini App sheet."""

from __future__ import annotations

from decimal import ROUND_CEILING, Decimal

from django.conf import settings
from django.core.cache import cache

from .models import AppConfigSingleton, PaymentCard

METHOD_P2P_UZ = "p2p_uz"
METHOD_CLICK = "click"
METHOD_PAYME = "payme"
METHOD_WHOP_CARD = "whop_card"
METHOD_PRIME_RUB = "prime_rub"

ALL_METHOD_IDS = (
    METHOD_P2P_UZ,
    METHOD_CLICK,
    METHOD_PAYME,
    METHOD_WHOP_CARD,
    METHOD_PRIME_RUB,
)

# Sheet method id → Payment.provider
METHOD_TO_PROVIDER = {
    METHOD_CLICK: "inpay_click",
    METHOD_PAYME: "inpay_payme",
    METHOD_WHOP_CARD: "whop",
    METHOD_PRIME_RUB: "prime",
}

_FEE_FIELD_BY_METHOD = {
    METHOD_P2P_UZ: "pay_p2p_fee_percent",
    METHOD_CLICK: "pay_click_fee_percent",
    METHOD_PAYME: "pay_payme_fee_percent",
    METHOD_WHOP_CARD: "pay_whop_fee_percent",
    METHOD_PRIME_RUB: "pay_prime_fee_percent",
}

_DEFAULT_FEE_BY_METHOD = {
    METHOD_P2P_UZ: Decimal("0"),
    METHOD_CLICK: Decimal("5"),
    METHOD_PAYME: Decimal("5"),
    METHOD_WHOP_CARD: Decimal("0"),
    METHOD_PRIME_RUB: Decimal("0"),
}

_METHODS_LIST_TTL = 45


def _app_config() -> AppConfigSingleton:
    config, _ = AppConfigSingleton.objects.get_or_create(singleton_key="default")
    return config


def _first_nonempty(*values: str) -> str:
    for value in values:
        cleaned = (value or "").strip()
        if cleaned:
            return cleaned
    return ""


def resolve_inpay_merchant_id() -> str:
    cfg = _app_config()
    return _first_nonempty(cfg.inpay_merchant_id, getattr(settings, "INPAY_MERCHANT_ID", ""))


def resolve_inpay_merchant_token() -> str:
    """Admin ciphertext wins. Never fall back to .env when a DB secret is stored.

    Otherwise a FERNET_KEY rotate decrypts to '' and silently uses a stale
    INPAY_MERCHANT_TOKEN from the environment → inPAY INVALID_CREDENTIALS.
    """
    cfg = _app_config()
    if (cfg.inpay_merchant_token_encrypted or "").strip():
        return (cfg.inpay_merchant_token or "").strip()
    return _first_nonempty(getattr(settings, "INPAY_MERCHANT_TOKEN", ""))


def resolve_inpay_webhook_secret() -> str:
    cfg = _app_config()
    if (cfg.inpay_webhook_secret_encrypted or "").strip():
        return (cfg.inpay_webhook_secret or "").strip()
    return _first_nonempty(getattr(settings, "INPAY_WEBHOOK_SECRET", ""))


def resolve_whop_company_id() -> str:
    cfg = _app_config()
    return _first_nonempty(cfg.whop_company_id, getattr(settings, "WHOP_COMPANY_ID", ""))


def resolve_whop_api_key() -> str:
    cfg = _app_config()
    return _first_nonempty(cfg.whop_api_key, getattr(settings, "WHOP_API_KEY", ""))


def resolve_whop_webhook_secret() -> str:
    cfg = _app_config()
    return _first_nonempty(cfg.whop_webhook_secret, getattr(settings, "WHOP_WEBHOOK_SECRET", ""))


def resolve_prime_project_id() -> str:
    cfg = _app_config()
    return _first_nonempty(cfg.prime_project_id, getattr(settings, "PRIME_PROJECT_ID", ""))


def resolve_prime_secret1() -> str:
    cfg = _app_config()
    return _first_nonempty(cfg.prime_secret1, getattr(settings, "PRIME_SECRET1", ""))


def resolve_prime_secret2() -> str:
    cfg = _app_config()
    return _first_nonempty(cfg.prime_secret2, getattr(settings, "PRIME_SECRET2", ""))


def inpay_configured() -> bool:
    return bool(resolve_inpay_merchant_id() and resolve_inpay_merchant_token())


def whop_configured() -> bool:
    return bool(resolve_whop_api_key() and resolve_whop_company_id())


def prime_configured() -> bool:
    return bool(resolve_prime_project_id() and resolve_prime_secret1() and resolve_prime_secret2())


def p2p_available() -> bool:
    """P2P UZB is always on when a payment card exists — no admin off switch."""
    return PaymentCard.objects.exists()


def method_fee_percent(method_id: str, cfg: AppConfigSingleton | None = None) -> Decimal:
    """Checkout fee %% for a sheet method (0 = no surcharge)."""
    config = cfg or _app_config()
    field = _FEE_FIELD_BY_METHOD.get(method_id)
    if not field:
        return Decimal("0")
    raw = getattr(config, field, None)
    if raw is None:
        return _DEFAULT_FEE_BY_METHOD.get(method_id, Decimal("0"))
    try:
        pct = Decimal(str(raw))
    except Exception:  # noqa: BLE001
        pct = _DEFAULT_FEE_BY_METHOD.get(method_id, Decimal("0"))
    if pct < 0:
        pct = Decimal("0")
    if pct > Decimal("100"):
        pct = Decimal("100")
    return pct.quantize(Decimal("0.01"))


def apply_checkout_fee(book_amount: Decimal, fee_percent: Decimal) -> tuple[Decimal, Decimal]:
    """Book amount stays; return (charge_total, fee_amount) with fee on top (ceil)."""
    book = Decimal(book_amount).quantize(Decimal("0.01"))
    if book < 0:
        book = Decimal("0.00")
    pct = Decimal(fee_percent or 0)
    if pct <= 0:
        return book, Decimal("0.00")
    total = (book * (Decimal("100") + pct) / Decimal("100")).to_integral_value(rounding=ROUND_CEILING)
    charge = Decimal(total).quantize(Decimal("0.01"))
    fee = (charge - book).quantize(Decimal("0.01"))
    return charge, fee


def invalidate_payment_methods_cache() -> None:
    """Best-effort clear of payment-method list cache entries."""
    try:
        # Keys are pm:list:v3:<config_version>:… — we cannot enumerate Redis easily,
        # so bumping config_version on admin save is the real invalidation path.
        # Keep a small delete_many for legacy v2 leftovers + common low versions.
        keys = [f"pm:list:v2:{i}" for i in range(0, 32)]
        keys.extend(f"pm:list:v3:{v}:{s}" for v in range(0, 8) for s in ("", "0"))
        cache.delete_many(keys)
    except Exception:  # noqa: BLE001
        pass


def list_payment_methods() -> list[dict]:
    """Public availability + fee flags for the payment-method sheet (cached briefly).

    inPAY health is lazy: only the last real auth/create outcome is applied
    (no periodic Celery probe). Missing probe cache → optimistic from toggles.

    ``available`` = admin toggle + credentials.
    ``degraded`` = toggle on but last real inPAY call failed (sheet: opacity,
    still tappable so the next checkout can recover).
    """
    cfg = _app_config()
    inpay_ok = inpay_configured()
    click_toggle = bool(cfg.pay_click_enabled) and inpay_ok
    payme_toggle = bool(cfg.pay_payme_enabled) and inpay_ok
    click_on = click_toggle
    payme_on = payme_toggle
    click_degraded = False
    payme_degraded = False

    probe_sig = "none"
    if inpay_ok and (click_toggle or payme_toggle):
        try:
            from .providers import inpay

            probe = inpay.get_cached_probe()
            if probe is not None:
                probe_sig = (
                    f"{int(bool(probe.get('ok')))}"
                    f"{int(bool(probe.get('click', True)))}"
                    f"{int(bool(probe.get('payme', True)))}"
                )
                if not probe.get("ok"):
                    click_degraded = click_toggle
                    payme_degraded = payme_toggle
                else:
                    if click_toggle and not bool(probe.get("click", True)):
                        click_degraded = True
                    if payme_toggle and not bool(probe.get("payme", True)):
                        payme_degraded = True
        except Exception:  # noqa: BLE001
            pass

    whop_on = bool(cfg.pay_whop_enabled) and whop_configured()
    prime_on = bool(cfg.pay_prime_enabled) and prime_configured()
    p2p_on = p2p_available()

    cache_key = (
        f"pm:list:v3:{int(cfg.config_version or 0)}:"
        f"{int(p2p_on)}{int(click_on)}{int(payme_on)}{int(whop_on)}{int(prime_on)}:"
        f"{int(click_degraded)}{int(payme_degraded)}:{probe_sig}"
    )
    cached = cache.get(cache_key)
    if isinstance(cached, list) and cached:
        return cached

    methods = [
        {
            "id": METHOD_P2P_UZ,
            "available": p2p_on,
            "degraded": False,
            "fee_percent": str(method_fee_percent(METHOD_P2P_UZ, cfg)),
        },
        {
            "id": METHOD_CLICK,
            "available": click_on,
            "degraded": click_degraded,
            "fee_percent": str(method_fee_percent(METHOD_CLICK, cfg)),
        },
        {
            "id": METHOD_PAYME,
            "available": payme_on,
            "degraded": payme_degraded,
            "fee_percent": str(method_fee_percent(METHOD_PAYME, cfg)),
        },
        {
            "id": METHOD_WHOP_CARD,
            "available": whop_on,
            "degraded": False,
            "fee_percent": str(method_fee_percent(METHOD_WHOP_CARD, cfg)),
        },
        {
            "id": METHOD_PRIME_RUB,
            "available": prime_on,
            "degraded": False,
            "fee_percent": str(method_fee_percent(METHOD_PRIME_RUB, cfg)),
        },
    ]
    cache.set(cache_key, methods, _METHODS_LIST_TTL)
    return methods
