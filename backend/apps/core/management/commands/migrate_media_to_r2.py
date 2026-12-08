"""Upload local MEDIA_ROOT objects to R2 (public library + user avatars)."""

from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from apps.core.models import MediaAsset, User
from config.storage_backends import (
    PublicR2Storage,
    _local_media_storage,
    remember_public_object,
)


class Command(BaseCommand):
    help = "Gradual migration: copy local files to R2 public bucket."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=200, help="Max assets per run")
        parser.add_argument(
            "--delete-local",
            action="store_true",
            help="Remove local copy after successful upload",
        )
        parser.add_argument(
            "--avatars",
            action="store_true",
            help="Also migrate User.profile_photo files (included by default)",
        )
        parser.add_argument(
            "--library-only",
            action="store_true",
            help="Skip user avatars",
        )
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        if not getattr(settings, "USE_R2_MEDIA", False):
            self.stderr.write("USE_R2_MEDIA is off — set R2 env vars first.")
            return

        limit = max(1, int(options["limit"] or 200))
        dry_run = bool(options["dry_run"])
        delete_local = bool(options["delete_local"])
        include_avatars = not bool(options["library_only"])

        public = PublicR2Storage()
        local = _local_media_storage()

        uploaded = 0
        skipped = 0
        errors = 0

        def _upload_name(name: str, label: str) -> None:
            nonlocal uploaded, skipped, errors
            name = (name or "").strip()
            if not name:
                skipped += 1
                return
            if public.exists(name):
                skipped += 1
                if delete_local and local.exists(name) and not dry_run:
                    local.delete(name)
                return
            if not local.exists(name):
                skipped += 1
                return
            try:
                if dry_run:
                    self.stdout.write(f"would upload {label}:{name}")
                    uploaded += 1
                    return
                with local.open(name, "rb") as handle:
                    public.save(name, ContentFile(handle.read()))
                remember_public_object(name, True)
                uploaded += 1
                if delete_local:
                    local.delete(name)
            except Exception as exc:  # noqa: BLE001
                errors += 1
                self.stderr.write(f"{label} {name}: {exc}")

        qs = (
            MediaAsset.objects.exclude(file="")
            .exclude(file__isnull=True)
            .order_by("created_at")[:limit]
        )
        for asset in qs.iterator():
            _upload_name(asset.file.name, "library")

        if include_avatars:
            users = (
                User.objects.exclude(profile_photo="")
                .exclude(profile_photo__isnull=True)
                .order_by("id")[:limit]
            )
            for user in users.iterator():
                _upload_name(user.profile_photo.name, "avatar")

        media_root = Path(settings.MEDIA_ROOT)
        leftover = sum(1 for p in media_root.rglob("*") if p.is_file()) if media_root.is_dir() else 0

        self.stdout.write(
            f"uploaded={uploaded} skipped={skipped} errors={errors} "
            f"local_files_remaining≈{leftover} dry_run={dry_run}"
        )