"""Promo code admin change view (Unfold detail actions)."""

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.core.models import PromoCode, PromoCodeRedemption, User

User = get_user_model()


@override_settings(
    AXES_ENABLED=False,
    DATABASES={
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    },
)
class PromoCodeAdminChangeViewTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            username="promo_admin_view",
            password="test-password-123",
        )
        self.promo = PromoCode.objects.create(code="ADM01", stars_amount=50)
        self.client = Client()
        self.client.force_login(self.admin_user)

    def test_promocode_change_view_returns_200(self):
        url = reverse("admin:core_promocode_change", args=[self.promo.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_promocode_with_activations_change_view_returns_200(self):
        self.promo.redemption_count = 1
        self.promo.save(update_fields=["redemption_count"])
        url = reverse("admin:core_promocode_change", args=[self.promo.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_change_view_shows_redemption_inline(self):
        redeemer = User.objects.create_user(
            username="promo_redeemer",
            telegram_id=88001,
            telegram_username="redeemed_promo",
        )
        PromoCodeRedemption.objects.create(
            promo_code=self.promo,
            user=redeemer,
            stars_amount=50,
        )
        url = reverse("admin:core_promocode_change", args=[self.promo.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "@redeemed_promo")

    def test_ended_promocode_change_view_returns_200(self):
        from django.utils import timezone

        from apps.core.promo_codes import admin_end_promo_code

        admin_end_promo_code(promo_id=str(self.promo.id), admin_user=self.admin_user)
        self.promo.refresh_from_db()
        url = reverse("admin:core_promocode_change", args=[self.promo.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)