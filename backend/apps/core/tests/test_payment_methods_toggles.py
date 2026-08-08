"""Admin payment toggles gate external methods; P2P follows PaymentCard only."""

from __future__ import annotations

from django.test import TestCase, override_settings

from apps.core.models import PaymentCard
from apps.core.payment_methods import METHOD_CLICK, METHOD_P2P_UZ, METHOD_WHOP_CARD, list_payment_methods
from apps.core.services import get_or_create_app_config


@override_settings(
    DEBUG=True,
    INPAY_MERCHANT_ID="123",
    INPAY_MERCHANT_TOKEN="token",
    WHOP_API_KEY="whop-key",
    WHOP_COMPANY_ID="biz_1",
    PRIME_PROJECT_ID="42",
    PRIME_SECRET1="s1",
    PRIME_SECRET2="s2",
)
class PaymentMethodToggleTests(TestCase):
    def setUp(self):
        PaymentCard.objects.create(number="8600123412349999", first_name="A", last_name="B")
        cfg = get_or_create_app_config()
        cfg.pay_click_enabled = False
        cfg.pay_payme_enabled = False
        cfg.pay_whop_enabled = False
        cfg.pay_prime_enabled = False
        cfg.save()

    def test_toggles_off_only_p2p_available(self):
        methods = {m["id"]: m["available"] for m in list_payment_methods()}
        self.assertTrue(methods[METHOD_P2P_UZ])
        self.assertFalse(methods[METHOD_CLICK])
        self.assertFalse(methods[METHOD_WHOP_CARD])
        self.assertFalse(methods["payme"])
        self.assertFalse(methods["prime_rub"])

    def test_toggle_on_with_credentials_enables_method(self):
        cfg = get_or_create_app_config()
        cfg.pay_click_enabled = True
        cfg.pay_whop_enabled = True
        cfg.save()
        methods = {m["id"]: m["available"] for m in list_payment_methods()}
        self.assertTrue(methods[METHOD_CLICK])
        self.assertTrue(methods[METHOD_WHOP_CARD])
        self.assertFalse(methods["payme"])
