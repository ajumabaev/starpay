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
                    "title": _("Online"),
                    "icon": "sensors",
                    "link": lambda request: _reverse_admin("admin:online_users"),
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
            ],
        },
    ]
