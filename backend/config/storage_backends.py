"""S3-compatible object storage (Cloudflare R2) with gradual VPS → bucket migration."""

from __future__ import annotations

import hashlib
import mimetypes
from functools import lru_cache
from typing import IO

from django.conf import settings
from django.core.cache import cache
from django.core.files.base import File
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.deconstruct import deconstructible


def _s3_common_options() -> dict:
    return {
        "access_key": settings.AWS_ACCESS_KEY_ID,
        "secret_key": settings.AWS_SECRET_ACCESS_KEY,
        "endpoint_url": settings.AWS_S3_ENDPOINT_URL,
        "region_name": settings.AWS_S3_REGION_NAME or "auto",
        "signature_version": "s3v4",
        "addressing_style": "path",
        "file_overwrite": False,
        "default_acl": None,
        "object_parameters": {
            "CacheControl": "public, max-age=31536000, immutable",
        },
    }


@deconstructible
class PublicR2Storage(Storage):
    """Public library assets — served via Cloudflare CDN custom domain."""

    def __init__(self):
        from storages.backends.s3 import S3Storage

        opts = _s3_common_options()
        opts.update(
            {
                "bucket_name": settings.AWS_PUBLIC_BUCKET_NAME,
                "custom_domain": (settings.AWS_S3_PUBLIC_CUSTOM_DOMAIN or "").strip() or None,
                "querystring_auth": False,
                "url_protocol": "https:",
            }
        )
        self._backend = S3Storage(**opts)

    def open(self, name: str, mode: str = "rb") -> IO:
        return self._backend.open(name, mode)

    def save(self, name: str, content: File, max_length: int | None = None) -> str:
        return self._backend.save(name, content, max_length=max_length)

    def delete(self, name: str) -> None:
        self._backend.delete(name)

    def exists(self, name: str) -> bool:
        return self._backend.exists(name)

    def listdir(self, path: str):
        return self._backend.listdir(path)

    def size(self, name: str) -> int:
        return self._backend.size(name)

    def url(self, name: str) -> str:
        return self._backend.url(name)

    def get_available_name(self, name: str, max_length: int | None = None) -> str:
        return self._backend.get_available_name(name, max_length=max_length)


@deconstructible
class PrivateR2Storage(Storage):
    """Private bucket — backend-only access, never public CDN."""

    def __init__(self):
        from storages.backends.s3 import S3Storage

        opts = _s3_common_options()
        opts.update(
            {
                "bucket_name": settings.AWS_PRIVATE_BUCKET_NAME,
                "custom_domain": None,
                "querystring_auth": False,
            }
        )
        self._backend = S3Storage(**opts)

    def open(self, name: str, mode: str = "rb") -> IO:
        return self._backend.open(name, mode)

    def save(self, name: str, content: File, max_length: int | None = None) -> str:
        return self._backend.save(name, content, max_length=max_length)

    def delete(self, name: str) -> None:
        self._backend.delete(name)

    def exists(self, name: str) -> bool:
        return self._backend.exists(name)

    def size(self, name: str) -> int:
        return self._backend.size(name)

    def get_available_name(self, name: str, max_length: int | None = None) -> str:
        return self._backend.get_available_name(name, max_length=max_length)


@lru_cache(maxsize=1)
def _local_media_storage() -> FileSystemStorage:
    return FileSystemStorage(location=settings.MEDIA_ROOT, base_url=settings.MEDIA_URL)


@lru_cache(maxsize=1)
def _public_r2_storage() -> PublicR2Storage:
    return PublicR2Storage()


@lru_cache(maxsize=1)
def _private_r2_storage() -> PrivateR2Storage:
    return PrivateR2Storage()


_R2_EXISTS_CACHE_PREFIX = "starpay:r2:pub:exists:"
_R2_EXISTS_TTL_HIT = 7 * 24 * 3600
_R2_EXISTS_TTL_MISS = 5 * 60


def _r2_exists_cache_key(name: str) -> str:
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()
    return f"{_R2_EXISTS_CACHE_PREFIX}{digest}"


def remember_public_object(name: str, exists: bool) -> None:
    """Record a known R2 state (after save/delete) so readers skip the HEAD."""
    name = (name or "").lstrip("/")
    if not name:
        return
    try:
        cache.set(
            _r2_exists_cache_key(name),
            1 if exists else 0,
            _R2_EXISTS_TTL_HIT if exists else _R2_EXISTS_TTL_MISS,
        )
    except Exception:  # noqa: BLE001
        pass


def public_object_in_r2(name: str) -> bool:
    if not getattr(settings, "USE_R2_MEDIA", False):
        return False
    name = (name or "").lstrip("/")
    if not name:
        return False
    cache_key = _r2_exists_cache_key(name)
    try:
        cached = cache.get(cache_key)
    except Exception:  # noqa: BLE001
        cached = None
    if cached is not None:
        return bool(cached)
    try:
        found = bool(_public_r2_storage().exists(name))
    except Exception:  # noqa: BLE001
        return False
    remember_public_object(name, found)
    return found


def public_cdn_url(path: str) -> str:
    """Absolute HTTPS URL on the public CDN host (no auth)."""
    domain = (getattr(settings, "AWS_S3_PUBLIC_CUSTOM_DOMAIN", "") or "").strip().rstrip("/")
    if not domain:
        return ""
    key = (path or "").lstrip("/")
    if not key:
        return ""
    return f"https://{domain}/{key}"


def media_public_url(key: str, *, absolute: bool = False) -> str:
    """
    Public URL for any stored object key (library/, users/avatars/, …).
    CDN when R2 is enabled; otherwise same-origin /media/… path.
    """
    return library_media_public_url(key, absolute=absolute)


def library_media_public_url(key: str, *, absolute: bool = False) -> str:
    clean = (key or "").strip().lstrip("/")
    if not clean:
        return ""
    if getattr(settings, "USE_R2_MEDIA", False):
        if getattr(settings, "LIBRARY_MEDIA_VIA_ORIGIN", False):
            rel = f"{(settings.MEDIA_URL or '/media/').rstrip('/')}/{clean}"
            origin = (getattr(settings, "PUBLIC_ORIGIN", "") or "").rstrip("/")
            if absolute and origin:
                return f"{origin}{rel}"
            if origin:
                return f"{origin}{rel}"
            return rel
        cdn = public_cdn_url(clean)
        if cdn:
            return cdn
    rel = f"{(settings.MEDIA_URL or '/media/').rstrip('/')}/{clean}"
    if absolute:
        origin = (getattr(settings, "PUBLIC_ORIGIN", "") or "").rstrip("/")
        return f"{origin}{rel}" if origin else rel
    return rel


def stored_media_public_url(key: str, *, absolute: bool = False) -> str:
    """CDN when object is in R2 (or readable from gradual storage); else legacy /media path."""
    clean = (key or "").strip().lstrip("/")
    if not clean:
        return ""
    if getattr(settings, "USE_R2_MEDIA", False):
        if public_object_in_r2(clean):
            return media_public_url(clean, absolute=absolute)
        try:
            from django.core.files.storage import default_storage

            if default_storage.exists(clean):
                raw = (default_storage.url(clean) or "").strip()
                if raw.startswith("https://"):
                    remember_public_object(clean, True)
                    return raw
                cdn = public_cdn_url(clean)
                if cdn:
                    remember_public_object(clean, True)
                    return cdn
        except Exception:  # noqa: BLE001
            pass
    rel = f"{(settings.MEDIA_URL or '/media/').rstrip('/')}/{clean}"
    if absolute:
        origin = (getattr(settings, "PUBLIC_ORIGIN", "") or "").rstrip("/")
        return f"{origin}{rel}" if origin else rel
    return rel


@deconstructible
class GradualPublicStorage(Storage):
    """New uploads → R2; reads prefer R2 then local disk until migration completes."""

    def _remote(self) -> PublicR2Storage:
        return _public_r2_storage()

    def _local(self) -> FileSystemStorage:
        return _local_media_storage()

    def _remote_exists(self, name: str) -> bool:
        return public_object_in_r2(name)

    def open(self, name: str, mode: str = "rb") -> IO:
        if self._remote_exists(name):
            return self._remote().open(name, mode)
        return self._local().open(name, mode)

    def save(self, name: str, content: File, max_length: int | None = None) -> str:
        saved = self._remote().save(name, content, max_length=max_length)
        remember_public_object(saved or name, True)
        return saved

    def delete(self, name: str) -> None:
        if self._remote_exists(name):
            self._remote().delete(name)
        remember_public_object(name, False)
        if self._local().exists(name):
            self._local().delete(name)

    def exists(self, name: str) -> bool:
        return self._remote_exists(name) or self._local().exists(name)

    def listdir(self, path: str):
        try:
            return self._remote().listdir(path)
        except Exception:  # noqa: BLE001
            return self._local().listdir(path)

    def size(self, name: str) -> int:
        if self._remote_exists(name):
            return self._remote().size(name)
        return self._local().size(name)

    def url(self, name: str) -> str:
        key = (name or "").lstrip("/")
        if not key:
            return self._local().url(name)
        if self._remote_exists(key):
            cdn = public_cdn_url(key)
            if cdn:
                return cdn
            return self._remote().url(key)
        return self._local().url(name)

    def get_available_name(self, name: str, max_length: int | None = None) -> str:
        return self._remote().get_available_name(name, max_length=max_length)


@deconstructible
class GradualPrivateStorage(Storage):
    """Private objects: new → private R2; legacy files may still be on local MEDIA_ROOT."""

    def _remote(self) -> PrivateR2Storage:
        return _private_r2_storage()

    def _local(self) -> FileSystemStorage:
        return _local_media_storage()

    def _remote_exists(self, name: str) -> bool:
        if not getattr(settings, "USE_R2_MEDIA", False):
            return False
        try:
            return self._remote().exists(name)
        except Exception:  # noqa: BLE001
            return False

    def open(self, name: str, mode: str = "rb") -> IO:
        if self._remote_exists(name):
            try:
                return self._remote().open(name, mode)
            except Exception:  # noqa: BLE001
                if self._local().exists(name):
                    return self._local().open(name, mode)
                raise
        return self._local().open(name, mode)

    def save(self, name: str, content: File, max_length: int | None = None) -> str:
        return self._remote().save(name, content, max_length=max_length)

    def delete(self, name: str) -> None:
        if self._remote_exists(name):
            try:
                self._remote().delete(name)
            except Exception:  # noqa: BLE001
                pass
        if self._local().exists(name):
            self._local().delete(name)

    def exists(self, name: str) -> bool:
        return self._remote_exists(name) or self._local().exists(name)

    def size(self, name: str) -> int:
        if self._remote_exists(name):
            try:
                return self._remote().size(name)
            except Exception:  # noqa: BLE001
                pass
        return self._local().size(name)

    def get_available_name(self, name: str, max_length: int | None = None) -> str:
        return self._remote().get_available_name(name, max_length=max_length)


def guess_content_type(path: str) -> str:
    content_type, _ = mimetypes.guess_type(path)
    return content_type or "application/octet-stream"