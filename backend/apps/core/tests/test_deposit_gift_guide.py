from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from apps.core.deposit_gift_guide import deposit_gift_guide_frame_rows, sync_deposit_gift_guide_frames
from apps.core.models import DepositGiftGuideFrame, MediaAsset
from apps.core.services import get_or_create_app_config

User = get_user_model()


class DepositGiftGuideSyncTests(TestCase):
    def setUp(self):
        self.cfg = get_or_create_app_config()
        DepositGiftGuideFrame.objects.filter(app_config=self.cfg).delete()
        self.user = User.objects.create_user(username="guide_admin", password="x")

    def test_upload_creates_media_and_frame(self):
        upload = SimpleUploadedFile("step.png", b"fake-png-bytes", content_type="image/png")
        sync_deposit_gift_guide_frames(
            self.cfg,
            [{"title": "Step 1", "file": upload, "removed": False}],
            uploaded_by=self.user,
        )
        frames = DepositGiftGuideFrame.objects.filter(app_config=self.cfg)
        self.assertEqual(frames.count(), 1)
        self.assertEqual(frames.first().media.title, "Step 1")
        self.assertTrue(frames.first().media.file)

    def test_reupload_same_bytes_reuses_media_asset(self):
        """Admin re-save with the same image must not hit unique sha256."""
        payload = b"identical-png-bytes-for-dedupe"
        first = SimpleUploadedFile("a.png", payload, content_type="image/png")
        sync_deposit_gift_guide_frames(
            self.cfg,
            [{"title": "Step 1", "file": first, "removed": False}],
            uploaded_by=self.user,
        )
        media_id = DepositGiftGuideFrame.objects.get(app_config=self.cfg).media_id
        before = MediaAsset.objects.count()

        second = SimpleUploadedFile("a-again.png", payload, content_type="image/png")
        sync_deposit_gift_guide_frames(
            self.cfg,
            [{"title": "Step 1 renamed", "file": second, "removed": False}],
            uploaded_by=self.user,
        )
        frame = DepositGiftGuideFrame.objects.get(app_config=self.cfg)
        self.assertEqual(frame.media_id, media_id)
        self.assertEqual(MediaAsset.objects.count(), before)
        self.assertEqual(frame.media.title, "Step 1 renamed")

    def test_missing_file_still_listed_for_admin(self):
        from unittest.mock import patch

        media = MediaAsset.objects.create(title="Gone", external_url="")
        media.file.name = "library/2026/09/gone.png"
        media.sha256 = "abc"
        media.save(update_fields=["file", "sha256"])
        DepositGiftGuideFrame.objects.create(app_config=self.cfg, media=media, sort_order=0)

        with patch.object(media.file.storage, "exists", return_value=False):
            # Re-fetch so storage.exists is used via the related media instance.
            rows = deposit_gift_guide_frame_rows(self.cfg)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["file_missing"])
        self.assertEqual(rows[0]["url"], "")

    def test_missing_local_falls_back_to_external_url(self):
        from unittest.mock import patch

        media = MediaAsset.objects.create(
            title="CDN",
            external_url="https://cdn.example/guide.png",
        )
        media.file.name = "library/2026/09/gone.png"
        media.save(update_fields=["file"])
        DepositGiftGuideFrame.objects.create(app_config=self.cfg, media=media, sort_order=0)

        with patch.object(media.file.storage, "exists", return_value=False):
            rows = deposit_gift_guide_frame_rows(self.cfg)
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["file_missing"])
        self.assertEqual(rows[0]["url"], "https://cdn.example/guide.png")

    def test_reupload_restores_missing_file_same_sha(self):
        from unittest.mock import patch

        payload = b"restore-me-png-bytes"
        first = SimpleUploadedFile("a.png", payload, content_type="image/png")
        sync_deposit_gift_guide_frames(
            self.cfg,
            [{"title": "Step", "file": first, "removed": False}],
            uploaded_by=self.user,
        )
        media = DepositGiftGuideFrame.objects.get(app_config=self.cfg).media
        media_id = media.pk

        with patch.object(type(media.file.storage), "exists", return_value=False):
            again = SimpleUploadedFile("a2.png", payload, content_type="image/png")
            sync_deposit_gift_guide_frames(
                self.cfg,
                [{"title": "Step fixed", "file": again, "removed": False}],
                uploaded_by=self.user,
            )
        media.refresh_from_db()
        self.assertEqual(media.pk, media_id)
        self.assertEqual(media.title, "Step fixed")
        self.assertTrue(media.file.storage.exists(media.file.name))


    @override_settings(FILE_UPLOAD_MAX_MEMORY_SIZE=1)
    def test_upload_via_temp_file(self):
        """Large uploads use TemporaryUploadedFile; metadata must not delete /tmp before save."""
        upload = SimpleUploadedFile("step.png", b"fake-png-bytes-for-temp-upload", content_type="image/png")
        sync_deposit_gift_guide_frames(
            self.cfg,
            [{"title": "Temp step", "file": upload, "removed": False}],
            uploaded_by=self.user,
        )
        frame = DepositGiftGuideFrame.objects.filter(app_config=self.cfg).first()
        self.assertIsNotNone(frame)
        self.assertTrue(frame.media.file.name)
        self.assertGreater(frame.media.size_bytes, 0)

    def test_remove_clears_frames(self):
        media = MediaAsset.objects.create(title="Old", external_url="https://cdn.example/x.png")
        DepositGiftGuideFrame.objects.create(app_config=self.cfg, media=media, sort_order=0)
        sync_deposit_gift_guide_frames(
            self.cfg,
            [{"frame_id": str(DepositGiftGuideFrame.objects.get().pk), "media_id": str(media.pk), "removed": True}],
            uploaded_by=self.user,
        )
        self.assertEqual(DepositGiftGuideFrame.objects.filter(app_config=self.cfg).count(), 0)
        self.assertTrue(MediaAsset.objects.filter(pk=media.pk).exists())

    def test_frame_rows_for_admin_widget(self):
        media = MediaAsset.objects.create(title="A", external_url="https://cdn.example/a.png")
        frame = DepositGiftGuideFrame.objects.create(app_config=self.cfg, media=media, sort_order=0)
        rows = deposit_gift_guide_frame_rows(self.cfg)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["frame_id"], str(frame.pk))
        self.assertEqual(rows[0]["url"], "https://cdn.example/a.png")
