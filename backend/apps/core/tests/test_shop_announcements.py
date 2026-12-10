from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.core.models import MediaAsset, ShopAnnouncementFrame, ShopAnnouncementMediaVariant
from apps.core.services import get_or_create_app_config
from apps.core.shop_announcement_media import prepare_shop_announcement_upload
from apps.core.shop_announcements import (
    announcement_href_kind,
    normalize_announcement_href,
    normalize_shop_announcement_locale,
    resolve_frame_media,
    shop_announcement_api_items,
    shop_announcement_frame_rows,
    sync_shop_announcement_frames,
)

User = get_user_model()


class ShopAnnouncementHrefTests(TestCase):
    def test_accepts_https(self):
        self.assertEqual(normalize_announcement_href("https://t.me/bot"), "https://t.me/bot")

    def test_accepts_internal_shop(self):
        self.assertEqual(normalize_announcement_href("/shop"), "/shop")
        self.assertEqual(announcement_href_kind("/tasks"), "internal")

    def test_strips_locale_prefix(self):
        self.assertEqual(normalize_announcement_href("/ru/shop"), "/shop")

    def test_rejects_javascript(self):
        with self.assertRaises(ValueError):
            normalize_announcement_href("javascript:alert(1)")

    def test_rejects_api_path(self):
        with self.assertRaises(ValueError):
            normalize_announcement_href("/api/secret")

    def test_rejects_credentials(self):
        with self.assertRaises(ValueError):
            normalize_announcement_href("https://user:pass@example.com/x")


def _make_wide_png(width: int, height: int) -> bytes:
    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (width, height), color=(40, 80, 120)).save(buf, format="PNG")
    return buf.getvalue()


class ShopAnnouncementMediaTests(TestCase):
    def test_center_crop_to_1200_by_322(self):
        payload = _make_wide_png(1600, 900)
        upload = SimpleUploadedFile("banner.png", payload, content_type="image/png")
        bundle = prepare_shop_announcement_upload(upload)
        bundle.display.open("rb")
        try:
            from PIL import Image

            with Image.open(bundle.display) as img:
                w, h = img.size
                self.assertEqual(img.format, "WEBP")
        finally:
            bundle.display.close()
        self.assertEqual(w, 1200)
        self.assertEqual(h, 322)
        bundle.mobile.open("rb")
        try:
            from PIL import Image

            with Image.open(bundle.mobile) as img:
                self.assertLessEqual(img.size[0], 720)
        finally:
            bundle.mobile.close()


class ShopAnnouncementSyncTests(TestCase):
    def setUp(self):
        self.cfg = get_or_create_app_config()
        ShopAnnouncementFrame.objects.filter(app_config=self.cfg).delete()
        self.user = User.objects.create_user(username="shop_ann_admin", password="x")

    def test_sync_creates_frame_and_api_item(self):
        payload = _make_wide_png(800, 600)
        upload = SimpleUploadedFile("slide.png", payload, content_type="image/png")
        sync_shop_announcement_frames(
            self.cfg,
            [
                {
                    "href": "https://t.me/example",
                    "file": upload,
                    "removed": False,
                }
            ],
            uploaded_by=self.user,
        )
        self.assertEqual(ShopAnnouncementFrame.objects.filter(app_config=self.cfg).count(), 1)
        items = shop_announcement_api_items(self.cfg, locale="en")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["href"], "https://t.me/example")
        self.assertEqual(items[0]["href_type"], "external")
        self.assertTrue(items[0]["image_url"])
        self.assertNotIn("image_light_url", items[0])
        frame = ShopAnnouncementFrame.objects.get(app_config=self.cfg)
        self.assertEqual((frame.media.metadata or {}).get("source"), "shop_announcement")
        self.assertTrue((frame.media.file.name or "").startswith("library/"))

    def test_empty_frames_hide_section(self):
        sync_shop_announcement_frames(self.cfg, [], uploaded_by=self.user)
        self.assertEqual(shop_announcement_api_items(self.cfg), [])

    def test_admin_rows_skip_missing_file(self):
        media = MediaAsset.objects.create(title="orphan", external_url="https://cdn.example/x.png")
        ShopAnnouncementFrame.objects.create(
            app_config=self.cfg,
            media=media,
            href="https://example.com",
            sort_order=0,
        )
        rows = shop_announcement_frame_rows(self.cfg)
        self.assertEqual(len(rows), 1)
        items = shop_announcement_api_items(self.cfg)
        self.assertEqual(len(items), 1)

    def test_internal_href_in_api(self):
        media = MediaAsset.objects.create(title="m", external_url="https://cdn.example/x.png")
        ShopAnnouncementFrame.objects.create(
            app_config=self.cfg,
            media=media,
            href="/tasks",
            sort_order=0,
        )
        items = shop_announcement_api_items(self.cfg)
        self.assertEqual(items[0]["href"], "/tasks")
        self.assertEqual(items[0]["href_type"], "internal")


class ShopAnnouncementLocaleThemeTests(TestCase):
    def setUp(self):
        self.cfg = get_or_create_app_config()
        ShopAnnouncementFrame.objects.filter(app_config=self.cfg).delete()
        self.user = User.objects.create_user(username="shop_ann_loc", password="x")
        from apps.core.shop_announcements import _media_from_upload

        self.media_en = _media_from_upload(
            upload=SimpleUploadedFile(
                "en.png", _make_wide_png(800, 600), content_type="image/png"
            ),
            title="en",
            uploaded_by=self.user,
        )
        self.media_ru = _media_from_upload(
            upload=SimpleUploadedFile(
                "ru.png", _make_wide_png(900, 700), content_type="image/png"
            ),
            title="ru",
            uploaded_by=self.user,
        )
        self.media_dark = _media_from_upload(
            upload=SimpleUploadedFile(
                "dark.png", _make_wide_png(850, 650), content_type="image/png"
            ),
            title="dark",
            uploaded_by=self.user,
        )
        self.frame = ShopAnnouncementFrame.objects.create(
            app_config=self.cfg,
            media=self.media_en,
            href="https://example.com/promo",
            sort_order=0,
            same_image_all_locales=False,
            same_image_all_themes=False,
        )
        ShopAnnouncementMediaVariant.objects.create(
            frame=self.frame, locale="en", appearance="any", media=self.media_en
        )
        ShopAnnouncementMediaVariant.objects.create(
            frame=self.frame, locale="ru", appearance="any", media=self.media_ru
        )
        ShopAnnouncementMediaVariant.objects.create(
            frame=self.frame, locale="all", appearance="dark", media=self.media_dark
        )

    def test_normalize_locale(self):
        self.assertEqual(normalize_shop_announcement_locale("ru-RU"), "ru")
        self.assertEqual(normalize_shop_announcement_locale("xx"), "en")

    def test_resolve_per_locale(self):
        self.frame.same_image_all_themes = True
        self.frame.save(update_fields=["same_image_all_themes", "updated_at"])
        self.assertEqual(resolve_frame_media(self.frame, "ru", "light").pk, self.media_ru.pk)
        self.assertEqual(resolve_frame_media(self.frame, "en", "light").pk, self.media_en.pk)

    def test_resolve_theme_variant(self):
        self.frame.same_image_all_locales = True
        self.frame.same_image_all_themes = False
        self.frame.save(update_fields=["same_image_all_locales", "same_image_all_themes", "updated_at"])
        ShopAnnouncementMediaVariant.objects.filter(frame=self.frame).delete()
        ShopAnnouncementMediaVariant.objects.create(
            frame=self.frame, locale="all", appearance="light", media=self.media_en
        )
        ShopAnnouncementMediaVariant.objects.create(
            frame=self.frame, locale="all", appearance="dark", media=self.media_dark
        )
        self.assertEqual(resolve_frame_media(self.frame, "ru", "dark").pk, self.media_dark.pk)
        self.assertEqual(resolve_frame_media(self.frame, "en", "light").pk, self.media_en.pk)

    def test_api_items_single_theme_url(self):
        from apps.core.deposit_gift_guide import _media_public_url
        from apps.core.shop_announcements import paginate_shop_announcement_items

        light = shop_announcement_api_items(self.cfg, locale="ru", appearance="light")
        dark = shop_announcement_api_items(self.cfg, locale="ru", appearance="dark")
        self.assertEqual(len(light), 1)
        self.assertEqual(light[0]["image_url"], _media_public_url(self.media_ru))
        self.assertEqual(dark[0]["image_url"], _media_public_url(self.media_dark))
        self.assertNotIn("image_dark_url", light[0])
        page = paginate_shop_announcement_items(light, page=1, page_size=1)
        self.assertEqual(page["total"], 1)
        self.assertFalse(page["has_more"])