"""Payment method availability for Mini App checkout sheet."""

from __future__ import annotations

from django.conf import settings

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
    cfg = _app_config()
    return _first_nonempty(cfg.inpay_merchant_token, getattr(settings, "INPAY_MERCHANT_TOKEN", ""))


def resolve_inpay_webhook_secret() -> str:
    cfg = _app_config()
    return _first_nonempty(cfg.inpay_webhook_secret, getattr(settings, "INPAY_WEBHOOK_SECRET", ""))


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


def list_payment_methods() -> list[dict]:
    """Public availability flags for the payment-method sheet."""
    cfg = _app_config()
    click_on = bool(cfg.pay_click_enabled) and inpay_configured()
    payme_on = bool(cfg.pay_payme_enabled) and inpay_configured()
    whop_on = bool(cfg.pay_whop_enabled) and whop_configured()
    prime_on = bool(cfg.pay_prime_enabled) and prime_configured()
    return [
        {"id": METHOD_P2P_UZ, "available": p2p_available()},
        {"id": METHOD_CLICK, "available": click_on},
        {"id": METHOD_PAYME, "available": payme_on},
        {"id": METHOD_WHOP_CARD, "available": whop_on},
        {"id": METHOD_PRIME_RUB, "available": prime_on},
    ]
