"""Gift ops account resolution + Account hub routing."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core.models import Account
from apps.core.services import (
    get_dedicated_gift_account,
    get_gift_ops_account,
    get_monitor_account,
    get_or_create_app_config,
)

User = get_user_model()


@override_settings(DEBUG=True)
class GiftOpsAccountResolutionTests(TestCase):
    def setUp(self):
        self.cfg = get_or_create_app_config()
        self.monitor = Account.objects.create(
            monitor_enabled=True,
            gift_ops=False,
            is_authorized=True,
        )
        self.monitor.phone = "+998901111111"
        self.monitor.save()
        self.gift = Account.objects.create(
            monitor_enabled=False,
            gift_ops=True,
            is_authorized=True,
        )
        self.gift.phone = "+998902222222"
        self.gift.save()

    def test_use_monitor_returns_monitor_account(self):
        self.cfg.gifts_use_monitor_account = True
        self.cfg.save(update_fields=["gifts_use_monitor_account"])
        self.assertEqual(get_gift_ops_account().pk, self.monitor.pk)

    def test_dedicated_gift_when_toggle_off(self):
        self.cfg.gifts_use_monitor_account = False
        self.cfg.save(update_fields=["gifts_use_monitor_account"])
        self.assertEqual(get_gift_ops_account().pk, self.gift.pk)

    def test_dedicated_required_no_fallback_to_monitor(self):
        self.cfg.gifts_use_monitor_account = False
        self.cfg.save(update_fields=["gifts_use_monitor_account"])
        self.gift.is_authorized = False
        self.gift.save(update_fields=["is_authorized"])
        self.assertIsNone(get_gift_ops_account())

    def test_helpers(self):
        self.assertEqual(get_monitor_account().pk, self.monitor.pk)
        self.assertEqual(get_dedicated_gift_account().pk, self.gift.pk)

    def test_use_monitor_no_fallback_to_gift_phone(self):
        """Toggle ON must not use dedicated gift phone when monitor is unauthorized."""
        self.cfg.gifts_use_monitor_account = True
        self.cfg.save(update_fields=["gifts_use_monitor_account"])
        self.monitor.is_authorized = False
        self.monitor.save(update_fields=["is_authorized"])
        self.assertIsNone(get_gift_ops_account())

    def test_use_monitor_uses_primary_row_without_monitor_flag(self):
        """Toggle ON: authorized gift_ops=False row is OK when monitor_enabled is unset."""
        self.cfg.gifts_use_monitor_account = True
        self.cfg.save(update_fields=["gifts_use_monitor_account"])
        self.monitor.monitor_enabled = False
        self.monitor.save(update_fields=["monitor_enabled"])
        self.assertEqual(get_gift_ops_account().pk, self.monitor.pk)
        self.assertNotEqual(get_gift_ops_account().pk, self.gift.pk)

    def test_monitor_helper_never_returns_sole_gift_row(self):
        self.monitor.delete()
        self.assertIsNone(get_monitor_account())
        self.assertEqual(get_dedicated_gift_account().pk, self.gift.pk)


@override_settings(DEBUG=True, AXES_ENABLED=False)
class AccountHubAdminTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_superuser(
            username="admin_hub",
            password="x",
            telegram_id=9001,
        )
        self.client.force_login(self.staff)

    def test_changelist_redirects_to_hub(self):
        res = self.client.get(reverse("admin:core_account_changelist"))
        self.assertEqual(res.status_code, 302)
        self.assertIn("/hub/", res.url)

    def test_hub_monitor_gifts_api_ok(self):
        for name in (
            "admin:core_account_hub",
            "admin:core_account_monitor",
            "admin:core_account_gifts",
            "admin:core_account_api",
        ):
            res = self.client.get(reverse(name))
            self.assertEqual(res.status_code, 200, name)
