"""Fragment recipient cache enrichment for inline photo placeholders."""

from __future__ import annotations

from django.test import SimpleTestCase

from apps.core.fragment_client import _enrich_stars_recipient_payload


class FragmentRecipientPhotoMetaTests(SimpleTestCase):
    def test_enrich_flags_data_url(self):
        raw = {
            "username": "alice",
            "recipient": "x",
            "photo_url": "data:image/svg+xml;base64,AAA",
        }
        out = _enrich_stars_recipient_payload(raw)
        self.assertTrue(out["photo_is_placeholder"])

    def test_enrich_https_not_placeholder(self):
        raw = {
            "username": "alice",
            "recipient": "x",
            "photo_url": "https://cdn.example/photo.jpg",
        }
        out = _enrich_stars_recipient_payload(raw)
        self.assertFalse(out["photo_is_placeholder"])