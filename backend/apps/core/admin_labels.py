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
    "ClaimableReward": ("Claimable reward", "Claimable rewards"),
    "CryptoOperation": ("Withdrawal", "Withdrawals"),
    "MediaAsset": ("Media asset", "Media assets"),
    "Payment": ("Payment", "Payments"),
    "PaymentCard": ("Payment card", "Payment card"),
    "ReferralLink": ("Referral link", "Referral links"),
    "ReferralReward": ("Referral accrual", "Referral accruals"),
    "RewardBalance": ("Reward balance", "Reward balances"),
    "RewardLedgerEntry": ("Reward journal entry", "Reward journal"),
    "SubscriptionOrder": ("Subscription order", "Subscription orders"),
    "SubscriptionPlan": ("Subscription plan", "Subscription plans"),
    "TaskDefinition": ("Task", "Tasks"),
    "TreasuryLedgerEntry": ("Treasury ledger entry", "Treasury ledger"),
    "User": ("User", "Users"),
    "UserSubscription": ("User subscription", "User subscriptions"),
    "UserTaskProgress": ("Task progress", "Task progress"),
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
    "referral_enabled": "Referral rewards enabled",
    "referral_referrer_percent": "Referrer reward, %",
    "referral_invitee_percent_1": "Invitee bonus 1st buy, %",
    "referral_invitee_percent_2": "Invitee bonus 2nd buy, %",
    "referral_invitee_percent_3": "Invitee bonus 3rd buy, %",
    "reward_withdraw_enabled": "Reward withdraw enabled",
    "subscription_discount_percent": "Subscription discount, %",
    "amount_fiat_before_discount": "Fiat before discount",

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
    "pay_click_enabled": "Click payments enabled",
    "pay_payme_enabled": "Payme payments enabled",
    "pay_whop_enabled": "Whop card payments enabled",
    "pay_prime_enabled": "PrimePayments enabled",
    "inpay_merchant_id": "inPAY merchant ID",
    "inpay_merchant_token_encrypted": "inPAY merchant token (encrypted)",
    "inpay_webhook_secret_encrypted": "inPAY webhook secret (encrypted)",
    "whop_company_id": "Whop company ID",
    "whop_api_key_encrypted": "Whop API key (encrypted)",
    "whop_webhook_secret_encrypted": "Whop webhook secret (encrypted)",
    "prime_project_id": "PrimePayments project ID",
    "prime_secret1_encrypted": "PrimePayments secret 1 (encrypted)",
    "prime_secret2_encrypted": "PrimePayments secret 2 (encrypted)",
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
    "usd_rub_rate": "USD→RUB (CBR)",
    "usd_uzs_rate": "USD→UZS (CBU)",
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
