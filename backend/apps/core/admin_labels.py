"""Localized labels for core models shown in Django admin."""

from __future__ import annotations

from collections.abc import Iterable

from django.db import models
from django.utils.translation import gettext_lazy as _


MODEL_LABELS = {
    "Account": ("Account", "Account"),
    "AnalyticsEvent": ("Analytics event", "Analytics events"),
    "AppConfigSingleton": ("App config", "App config"),
    "Asset": ("Asset", "Assets"),
    "BuyOrder": ("Buy order", "Buy orders"),
    "MediaAsset": ("Media asset", "Media assets"),
    "Payment": ("Payment", "Payments"),
    "PaymentCard": ("Payment card", "Payment card"),
    "ReferralLink": ("Referral link", "Referral links"),
    "TreasuryLedgerEntry": ("Treasury ledger entry", "Treasury ledger"),
    "User": ("User", "Users"),
    "Wallet": ("Wallet", "Wallet"),
    "WalletLedgerEntry": ("Wallet ledger entry", "Wallet ledger"),
}


FIELD_LABELS = {
    "amount": "Amount",
    "amount_crypto": "Crypto amount",
    "amount_fiat": "Fiat amount",
    "amount_usdt_charged": "USDT charged",
    "amount_usdt_cost": "USDT cost (Fragment)",
    "asset": "Asset",
    "asset_symbol": "Asset",
    "balance_after": "Balance after",
    "balance_usdt": "USDT balance",
    "bot_enabled": "Bot enabled",
    "bot_token_encrypted": "Bot token (encrypted)",
    "bot_username": "Bot username",
    "buy_margin_percent": "Buy margin, %",  # 3 = +3% on MEXC cost
    "buy_rub_enabled": "RUB purchases enabled",
    "buy_usd_enabled": "USD purchases enabled",
    "buy_uzs_enabled": "UZS purchases enabled",
    "chain": "Chain",
    "community_url": "Community URL",
    "completed_at": "Completed at",
    "config_version": "Config version",
    "contract_address": "Contract address",
    "created_at": "Created at",
    "decimals": "Decimals",
    "destination_address": "Destination address",
    "dry_run": "Dry run",
    "entry_type": "Entry type",
    "failed_at": "Failed at",
    "failure_reason": "Failure reason",
    "failure_code": "Failure code",
    "fiat_currency": "Fiat currency",
    "icon_url": "Icon URL",
    "idempotency_key": "Idempotency key",
    "is_blocked": "Blocked",
    "is_enabled": "Enabled",
    "is_native": "Native asset",
    "locale": "Language",
    "maintenance_mode": "Maintenance mode",
    "margin_percent": "Margin, %",
    "max_buy_amount": "Max buy amount",
    "metadata": "Metadata",
    "min_buy_amount": "Min buy amount",
    "address": "Address",
    "api_hash_encrypted": "API hash (encrypted)",
    "api_id_encrypted": "API ID (encrypted)",
    "first_name": "First name",
    "last_name": "Last name",
    "holder_name": "Cardholder name",
    "is_authorized": "Authorized",
    "monitor_enabled": "HUMO monitor enabled",
    "mnemonic_encrypted": "Mnemonic (encrypted)",
    "number_encrypted": "Card number (encrypted)",
    "phone_encrypted": "Phone (encrypted)",
    "paid_at": "Paid at",
    "number": "Order №",
    "last4": "Last 4 digits",
    "ops_alert_resolved_for": "Ops alert bound username",
    "ops_alert_telegram_id": "Ops alert Telegram ID",
    "ops_alert_telegram_username": "Ops alert Telegram username",
    "payout_tx_hash": "Payout tx hash",
    "swap_execution_enabled": "Live swap execution enabled",
    "wallet_version": "Wallet version",
    "preferred_currency": "Preferred currency",
    "provider": "Provider",
    "provider_ref": "Provider reference",
    "quote_expires_at": "Quote expires at",
    "quote_ttl_seconds": "Quote TTL, seconds",
    "reason": "Reason",
    "referred_by": "Referred by",
    "session_path": "Session path",
    "singleton_key": "Singleton key",
    "status": "Status",
    "stonfi_ask_units": "Legacy ask units",
    "stonfi_min_ask_units": "Legacy min ask units",
    "stonfi_offer_units": "Legacy offer units",
    "stonfi_pool_address": "Legacy pool",
    "stonfi_raw": "Exchange quote snapshot",
    "stonfi_router_address": "Legacy router",
    "stonfi_slippage": "Price pad (slippage)",
    "succeeded_at": "Succeeded at",
    "support_url": "Support URL",
    "swap_tx_hash": "Swap tx hash",
    "symbol": "Symbol",
    "telegram_first_name": "Telegram first name",
    "telegram_id": "Telegram ID",
    "telegram_last_name": "Telegram last name",
    "telegram_username": "Telegram username",
    "timezone": "Timezone",
    "username": "Username",
    "updated_at": "Updated at",
    "usd_rub_rate": "USD→RUB rate",
    "usd_uzs_rate": "USD→UZS rate",
    "user": "User",
    "wallet_enabled": "Wallet feature enabled",
}


def apply_admin_model_labels(models_iterable: Iterable[type[models.Model]]) -> None:
    for model in models_iterable:
        name = model.__name__
        if name in MODEL_LABELS:
            singular, plural = MODEL_LABELS[name]
            model._meta.verbose_name = _(singular)
            model._meta.verbose_name_plural = _(plural)
        for field in model._meta.get_fields():
            if not hasattr(field, "verbose_name"):
                continue
            label = FIELD_LABELS.get(field.name)
            if label:
                field.verbose_name = _(label)
