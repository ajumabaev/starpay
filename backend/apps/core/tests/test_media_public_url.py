from django.test import SimpleTestCase, override_settings

from config.storage_backends import media_public_url, stored_media_public_url


@override_settings(
    USE_R2_MEDIA=True,
    AWS_S3_PUBLIC_CUSTOM_DOMAIN="media.example.com",
    MEDIA_URL="/media/",
    LIBRARY_MEDIA_VIA_ORIGIN=False,
)
class MediaPublicUrlCdnTests(SimpleTestCase):
    def test_media_public_url_uses_cdn(self):
        url = media_public_url("users/avatars/u1.jpg")
        self.assertEqual(url, "https://media.example.com/users/avatars/u1.jpg")

    def test_stored_media_public_url_without_r2_object_uses_media_path(self):
        with override_settings(USE_R2_MEDIA=True):
            with self.settings(USE_R2_MEDIA=True):
                from unittest.mock import patch

                from config import storage_backends

                with patch.object(storage_backends, "public_object_in_r2", return_value=False):
                    with patch(
                        "django.core.files.storage.default_storage.exists",
                        return_value=False,
                    ):
                        url = stored_media_public_url("library/2026/12/x.webp")
                        self.assertEqual(url, "/media/library/2026/12/x.webp")


@override_settings(
    USE_R2_MEDIA=True,
    AWS_S3_PUBLIC_CUSTOM_DOMAIN="media.example.com",
    PUBLIC_ORIGIN="https://market.example.com",
    MEDIA_URL="/media/",
    LIBRARY_MEDIA_VIA_ORIGIN=True,
)
class MediaPublicUrlOriginTests(SimpleTestCase):
    def test_media_public_url_via_origin(self):
        url = media_public_url("library/1/a.png", absolute=True)
        self.assertEqual(url, "https://market.example.com/media/library/1/a.png")