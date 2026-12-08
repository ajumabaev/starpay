from io import BytesIO

from django.test import SimpleTestCase


class AvatarMediaTests(SimpleTestCase):
    def test_raster_avatar_webp_variants_produces_smaller_thumb(self):
        from PIL import Image

        from apps.core.avatar_media import (
            AVATAR_PREVIEW_EDGE,
            AVATAR_THUMB_EDGE,
            raster_avatar_webp_variants,
        )

        img = Image.new("RGB", (640, 480), color=(40, 80, 120))
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=90)
        raw = buf.getvalue()

        result = raster_avatar_webp_variants(raw)
        self.assertIsNotNone(result)
        thumb, preview = result
        self.assertTrue(thumb)
        self.assertTrue(preview)
        self.assertLess(len(thumb), len(raw))
        self.assertLess(len(preview), len(raw))

        thumb_img = Image.open(BytesIO(thumb))
        preview_img = Image.open(BytesIO(preview))
        self.assertEqual(thumb_img.size, (AVATAR_THUMB_EDGE, AVATAR_THUMB_EDGE))
        self.assertEqual(preview_img.size, (AVATAR_PREVIEW_EDGE, AVATAR_PREVIEW_EDGE))