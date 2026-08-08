"""Gift catalog sync, snapshot revision, Fragment top-up amount."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from apps.core.gift_media import persist_gift_catalog
from apps.core.models import Asset, GiftMediaRevision, MediaAsset, TelegramGift
from apps.core.services import PRODUCT_GIFTS, build_quote, fiat_amounts_for_gift_stars
from apps.core.telethon_gifts import fragment_purchase_amount


class FragmentTopUpAmountTests(TestCase):
    def test_min_50(self):
        self.assertEqual(fragment_purchase_amount(1), 50)
        self.assertEqual(fragment_purchase_amount(49), 50)
        self.assertEqual(fragment_purchase_amount(50), 50)
        self.assertEqual(fragment_purchase_amount(51), 51)
        self.assertEqual(fragment_purchase_amount(200), 200)


class GiftCatalogSyncTests(TestCase):
    def test_persist_never_overwrites_admin_titles(self):
        gift = TelegramGift.objects.create(
            gift_id="1001",
            star_count=50,
            title_en="Admin EN",
            title_ru="Admin RU",
            title_uz="Admin UZ",
            is_available=True,
            telegram_present=True,
        )
        rows = [
            {
                "gift_id": "1001",
                "star_count": 75,
                "is_animated": False,
                "file_unique_id": "abc",
                "media": {},
            }
        ]
        persist_gift_catalog(rows)
        gift.refresh_from_db()
        self.assertEqual(gift.title_en, "Admin EN")
        self.assertEqual(gift.title_ru, "Admin RU")
        self.assertEqual(gift.title_uz, "Admin UZ")
        self.assertEqual(gift.star_count, 75)

    def test_missing_from_sync_soft_deactivates_no_delete(self):
        TelegramGift.objects.create(
            gift_id="gone",
            star_count=15,
            title_en="A",
            title_ru="B",
            title_uz="C",
            is_available=True,
            telegram_present=True,
        )
        persist_gift_catalog(
            [
                {
                    "gift_id": "kept",
                    "star_count": 25,
                    "is_animated": False,
                    "file_unique_id": "x",
                    "media": {},
                }
            ]
        )
        gone = TelegramGift.objects.get(gift_id="gone")
        self.assertFalse(gone.telegram_present)
        self.assertFalse(gone.is_available)
        self.assertTrue(TelegramGift.objects.filter(gift_id="gone").exists())
        kept = TelegramGift.objects.get(gift_id="kept")
        self.assertTrue(kept.telegram_present)
        self.assertFalse(kept.is_available)

    def test_new_revision_when_file_unique_id_changes(self):
        gift = TelegramGift.objects.create(gift_id="2002", star_count=30)
        preview = MediaAsset.objects.create(
            title="p1",
            sha256="a" * 64,
            mime_type="image/webp",
            size_bytes=4,
            is_validated=True,
        )
        rev1 = GiftMediaRevision.objects.create(
            gift=gift,
            preview=preview,
            telegram_file_unique_id="uid-1",
        )
        gift.media_revision = rev1
        gift.save(update_fields=["media_revision"])

        rows = [
            {
                "gift_id": "2002",
                "star_count": 30,
                "is_animated": False,
                "file_unique_id": "uid-2",
                "media": {
                    "sticker": {
                        "content": b"webp-bytes-here",
                        "ext": "webp",
                        "file_unique_id": "uid-2",
                    }
                },
            }
        ]
        persist_gift_catalog(rows)
        gift.refresh_from_db()
        self.assertIsNotNone(gift.media_revision_id)
        self.assertNotEqual(gift.media_revision_id, rev1.id)
        self.assertEqual(gift.media_revision.telegram_file_unique_id, "uid-2")
        self.assertEqual(GiftMediaRevision.objects.filter(gift=gift).count(), 2)


class GiftQuoteSnapshotTests(TestCase):
    def setUp(self):
        Asset.objects.create(
            symbol="GIFTS",
            name="Gifts",
            chain="telegram",
            decimals=0,
            is_enabled=True,
            min_buy_amount=Decimal("1"),
            max_buy_amount=Decimal("100000"),
            metadata={"product_type": "gifts"},
        )
        preview = MediaAsset.objects.create(
            title="gift-preview",
            sha256="b" * 64,
            mime_type="image/webp",
            size_bytes=8,
            is_validated=True,
        )
        self.gift = TelegramGift.objects.create(
            gift_id="555",
            star_count=50,
            title_en="Rose",
            title_ru="Роза",
            title_uz="Atirgul",
            is_available=True,
            telegram_present=True,
        )
        rev = GiftMediaRevision.objects.create(
            gift=self.gift,
            preview=preview,
            telegram_file_unique_id="snap-1",
        )
        self.gift.media_revision = rev
        self.gift.save(update_fields=["media_revision"])
        self.rev_id = str(rev.id)

    @patch("apps.core.fragment_client.get_stars_usd_price", return_value=Decimal("1.00"))
    @patch("apps.core.services.get_or_create_app_config")
    @patch("apps.core.services.get_usd_uzs_rate", return_value=Decimal("12500"))
    @patch("apps.core.subscriptions.subscription_discount_for_user", return_value=(Decimal("0"), None))
    def test_quote_includes_media_revision_id(self, _disc, _rate, get_cfg, _price):
        get_cfg.return_value = type(
            "Cfg",
            (),
            {
                "usd_uzs_rate": Decimal("12500"),
                "quote_ttl_seconds": 60,
                "buy_margin_percent": 5,
                "buy_margin_percent_premium": 5,
                "buy_margin_percent_gifts": 5,
            },
        )()
        quote = build_quote(asset_symbol="GIFTS", fiat_currency="UZS", gift_id="555")
        self.assertEqual(quote["product_type"], PRODUCT_GIFTS)
        self.assertEqual(quote["gift"]["media_revision_id"], self.rev_id)
        self.assertEqual(quote["gift"]["telegram_gift_id"], "555")
        self.assertEqual(int(quote["quantity"]), 50)
        self.assertEqual(int(quote["margin_percent"]), 5)

    @patch("apps.core.fragment_client.get_stars_usd_price", return_value=Decimal("1.00"))
    @patch("apps.core.services.get_or_create_app_config")
    @patch("apps.core.services.get_usd_uzs_rate", return_value=Decimal("12500"))
    @patch("apps.core.subscriptions.subscription_discount_for_user", return_value=(Decimal("0"), None))
    def test_fiat_amounts_for_gift_stars(self, _disc, _rate, get_cfg, _price):
        get_cfg.return_value = type(
            "Cfg",
            (),
            {
                "usd_uzs_rate": Decimal("12500"),
                "quote_ttl_seconds": 60,
                "buy_margin_percent": 5,
                "buy_margin_percent_premium": 5,
                "buy_margin_percent_gifts": 5,
            },
        )()
        priced = fiat_amounts_for_gift_stars(50, fiat_currency="UZS")
        self.assertEqual(priced["fiat_currency"], "UZS")
        self.assertTrue(Decimal(priced["amount_fiat"]) > 0)

    @patch("apps.core.fragment_client.get_stars_usd_price", return_value=Decimal("1.00"))
    @patch("apps.core.services.get_or_create_app_config")
    @patch("apps.core.services.get_usd_uzs_rate", return_value=Decimal("12500"))
    @patch(
        "apps.core.subscriptions.subscription_discount_for_user",
        return_value=(Decimal("15"), SimpleNamespace(id=1, code="basic")),
    )
    def test_gift_subscription_discount_applies(self, _disc, _rate, get_cfg, _price):
        get_cfg.return_value = type(
            "Cfg",
            (),
            {
                "usd_uzs_rate": Decimal("12500"),
                "quote_ttl_seconds": 60,
                "buy_margin_percent": 5,
                "buy_margin_percent_premium": 5,
                "buy_margin_percent_gifts": 5,
            },
        )()
        user = SimpleNamespace(id=1)
        priced = fiat_amounts_for_gift_stars(50, user=user, fiat_currency="UZS")
        before = Decimal(priced["amount_fiat_before_discount"])
        after = Decimal(priced["amount_fiat"])
        self.assertEqual(priced["subscription_discount_percent"], "15")
        self.assertLess(after, before)
        expected = (before * Decimal("0.85")).quantize(Decimal("0.01"))
        self.assertLessEqual(abs(after - expected), Decimal("2"))

        quote = build_quote(
            asset_symbol="GIFTS",
            fiat_currency="UZS",
            gift_id="555",
            user=user,
        )
        self.assertEqual(Decimal(quote["subscription_discount_percent"]), Decimal("15"))
        self.assertLess(Decimal(quote["amount_fiat"]), Decimal(quote["amount_fiat_before_discount"]))
