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
