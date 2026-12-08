"""User theme preference field."""

from django.test import TestCase

from apps.core.models import User
from apps.core.theme_mode import normalize_theme_mode


class UserThemeModeTests(TestCase):
    def test_default_is_system(self):
        user = User.objects.create_user(username="theme_default")
        self.assertEqual(user.theme_mode, User.THEME_SYSTEM)

    def test_normalize_theme_mode(self):
        self.assertEqual(normalize_theme_mode("dark"), "dark")
        self.assertEqual(normalize_theme_mode("INVALID"), "system")