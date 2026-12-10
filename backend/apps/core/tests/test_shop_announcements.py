from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.core.models import MediaAsset, ShopAnnouncementFrame
from apps.core.services import get_or_create_app_config
from apps.core.shop_announcement_media import prepare_shop_announcement_upload
from apps.core.shop_announcements import (
    normalize_announcement_href,
    shop_announcement_api_items,
    shop_announcement_frame_rows,
    sync_shop_announcement_frames,
)

User = get_user_model()


class ShopAnnouncementHrefTests(TestCase):
    def test_accepts_https(self):
        self.assertEqual(normalize_announcement_href("https://t.me/bot"), "https://t.me/bot")

    def test_rejects_javascript(self):
        with self.assertRaises(ValueError):
            normalize_announcement_href("javascript:alert(1)")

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
        processed = prepare_shop_announcement_upload(upload)
        processed.open("rb")
        try:
            from PIL import Image

            with Image.open(processed) as img:
                w, h = img.size
        finally:
            processed.close()
        self.assertEqual(w, 1200)
        self.assertEqual(h, 322)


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
        items = shop_announcement_api_items(self.cfg)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["href"], "https://t.me/example")
        self.assertTrue(items[0]["image_url"])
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