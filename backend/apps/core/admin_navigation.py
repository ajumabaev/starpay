"""Curated Unfold sidebar — daily ops only."""

from __future__ import annotations

from django.urls import reverse
from django.utils.translation import gettext_lazy as _


def _reverse_admin(name: str) -> str:
    return reverse(name)


def admin_sidebar_navigation() -> list[dict]:
    return [
        {
            "separator": False,
            "items": [
                {
                    "title": _("Users"),
                    "icon": "group",
                    "link": lambda request: _reverse_admin("admin:core_user_changelist"),
                },
                {
                    "title": _("Orders"),
                    "icon": "receipt_long",
                    "link": lambda request: _reverse_admin("admin:core_buyorder_changelist"),
                },
                {
                    "title": _("Assets"),
                    "icon": "token",
                    "link": lambda request: _reverse_admin("admin:core_asset_changelist"),
                },
                {
                    "title": _("Treasury"),
                    "icon": "account_balance",
                    "link": lambda request: _reverse_admin("admin:core_treasuryledgerentry_changelist"),
                },
                {
                    "title": _("Payments"),
                    "icon": "payments",
                    "link": lambda request: _reverse_admin("admin:core_payment_changelist"),
                },
                {
                    "title": _("Withdrawals"),
                    "icon": "outbox",
                    "link": lambda request: _reverse_admin("admin:core_cryptooperation_changelist"),
                },
                {
                    "title": _("Tasks"),
                    "icon": "task_alt",
                    "link": lambda request: _reverse_admin("admin:core_taskdefinition_changelist"),
                },
                {
                    "title": _("Subscriptions"),
                    "icon": "workspace_premium",
                    "link": lambda request: _reverse_admin("admin:core_subscriptionplan_changelist"),
                },
                {
                    "title": _("Reward balances"),
                    "icon": "account_balance_wallet",
                    "link": lambda request: _reverse_admin("admin:core_rewardbalance_changelist"),
                },
            ],
        },
    ]
