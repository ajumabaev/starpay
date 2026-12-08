"""Gift catalog sync, snapshot revision, Fragment top-up amount."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, TestCase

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

    def test_sticker_ref_updated_without_media_revision(self):
        gift = TelegramGift.objects.create(gift_id="2002", star_count=30)
        rows = [
            {
                "gift_id": "2002",
                "star_count": 30,
                "is_animated": True,
                "file_unique_id": "uid-2",
                "sticker_ref": {
                    "id": 99,
                    "access_hash": 1,
                    "file_reference": "",
                    "dc_id": 2,
                    "mime_type": "application/x-tgsticker",
                },
                "media": {},
            }
        ]
        persist_gift_catalog(rows)
        gift.refresh_from_db()
        self.assertEqual(gift.sticker_ref.get("id"), 99)
        self.assertTrue(gift.is_animated)
        self.assertEqual(GiftMediaRevision.objects.filter(gift=gift).count(), 0)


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
        self.assertEqual(quote["gift"]["telegram_gift_id"], "555")
        self.assertEqual(int(quote["quantity"]), 50)
        self.assertEqual(int(quote["margin_percent"]), 5)
        self.assertEqual(quote["gift"]["preview_url"], "/api/gifts/555/preview")
        self.assertEqual(quote["gift"]["animated_url"], "")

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


class GiftMediaProxyCacheTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.gift = TelegramGift.objects.create(
            gift_id="777",
            star_count=25,
            title_en="Media",
            title_ru="Media",
            title_uz="Media",
            is_available=True,
            telegram_present=True,
            is_animated=True,
            sticker_ref={
                "id": 111,
                "access_hash": 222,
                "file_reference": "AQID",  # base64
                "mime_type": "application/x-tgsticker",
            },
        )

    @patch("apps.core.gift_media_proxy._gift_ops_account")
    @patch("apps.core.gift_media_proxy._load_shared_sticker_map")
    @patch("apps.core.gift_media_proxy._run")
    def test_uses_sticker_ref_without_star_gifts_catalog(self, run_mock, map_mock, account_mock):
        from apps.core.gift_media_proxy import download_gift_media

        account_mock.return_value = SimpleNamespace(id=1)
        map_mock.return_value = {}
        run_mock.return_value = (b"webp-bytes", "image/webp")

        content, ctype = download_gift_media("777", kind="preview")
        self.assertEqual(content, b"webp-bytes")
        self.assertEqual(ctype, "image/webp")
        # Download runs once; map warm-up does not call GetStarGifts via _run here.
        self.assertEqual(run_mock.call_count, 1)

        # Second hit is pure Redis.
        run_mock.side_effect = AssertionError("cache miss should not hit Telethon")
        content2, _ = download_gift_media("777", kind="preview")
        self.assertEqual(content2, b"webp-bytes")

    @patch("apps.core.gift_media_proxy._gift_ops_account")
    @patch("apps.core.gift_media_proxy._load_shared_sticker_map")
    @patch("apps.core.gift_media_proxy._run")
    def test_refreshes_sticker_map_when_ref_missing(self, run_mock, map_mock, account_mock):
        from apps.core.gift_media_proxy import download_gift_media

        self.gift.sticker_ref = {}
        self.gift.save(update_fields=["sticker_ref"])
        account_mock.return_value = SimpleNamespace(id=1)
        map_mock.return_value = {
            "777": {
                "id": 333,
                "access_hash": 444,
                "file_reference": "AQID",
                "mime_type": "image/webp",
            }
        }
        run_mock.return_value = (b"thumb", "image/webp")

        content, _ = download_gift_media("777", kind="preview")
        self.assertEqual(content, b"thumb")
        map_mock.assert_called()
        self.gift.refresh_from_db()
        self.assertEqual(self.gift.sticker_ref.get("id"), 333)

    @patch("apps.core.gift_media_proxy._gift_ops_account")
    @patch("apps.core.gift_media_proxy._refresh_sticker_ref")
    @patch("apps.core.gift_media_proxy._load_shared_sticker_map")
    @patch("apps.core.gift_media_proxy._run")
    def test_retries_when_preview_empty_then_succeeds(self, run_mock, map_mock, refresh_mock, account_mock):
        from apps.core.exceptions import ClientError
        from apps.core.gift_media_proxy import download_gift_media

        account_mock.return_value = SimpleNamespace(id=1)
        map_mock.return_value = {}
        refresh_mock.return_value = {
            "id": 555,
            "access_hash": 666,
            "file_reference": "AQID",
            "mime_type": "image/webp",
        }
        run_mock.side_effect = [
            ClientError("GIFT_MEDIA_UNAVAILABLE", "Gift preview unavailable", 404),
            (b"ok-preview", "image/webp"),
        ]

        content, ctype = download_gift_media("777", kind="preview")
        self.assertEqual(content, b"ok-preview")
        self.assertEqual(ctype, "image/webp")
        self.assertEqual(run_mock.call_count, 2)
        refresh_mock.assert_called_once()

    @patch("apps.core.gift_media_proxy._gift_ops_account")
    @patch("apps.core.gift_media_proxy._download_bytes")
    def test_preview_falls_back_to_thumb(self, download_mock, account_mock):
        from apps.core.exceptions import ClientError
        from apps.core.gift_media_proxy import download_gift_media

        account_mock.return_value = SimpleNamespace(id=1)
        download_mock.side_effect = [
            ClientError("GIFT_MEDIA_UNAVAILABLE", "Gift preview unavailable", 404),
            (b"thumb-bytes", "image/webp"),
        ]

        content, ctype = download_gift_media("777", kind="preview")
        self.assertEqual(content, b"thumb-bytes")
        self.assertEqual(ctype, "image/webp")
        self.assertEqual(
            [call.kwargs.get("kind") for call in download_mock.call_args_list],
            ["preview", "thumb"],
        )


class GiftSnapshotMediaUrlTests(SimpleTestCase):
    def test_prefers_cdn_over_frozen_api_paths(self):
        from apps.core.gift_media_proxy import resolve_gift_snapshot_media_urls

        row = SimpleNamespace(gift_id="5170233102089322756")
        qs = MagicMock()
        qs.first.return_value = row
        cdn_thumb = "https://media.market.jumabaev.com/library/2026/12/gift_5170233102089322756_thumb.webp"
        with patch("apps.core.models.TelegramGift.objects") as tg_objects:
            tg_objects.select_related.return_value.filter.return_value = qs
            with patch(
                "apps.core.gift_media_proxy.gift_public_media_urls",
                return_value={
                    "preview_url": cdn_thumb,
                    "thumb_url": cdn_thumb,
                    "animated_url": "https://media.market.jumabaev.com/library/2026/12/gift_5170233102089322756.tgs",
                },
            ):
                out = resolve_gift_snapshot_media_urls(
                    telegram_gift_id="5170233102089322756",
                    thumb_url="https://market.jumabaev.com/api/gifts/5170233102089322756/thumb",
                )
        self.assertEqual(out["thumb_url"], cdn_thumb)
