from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import override_settings

from config import storage_backends

_LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


@override_settings(USE_R2_MEDIA=True, CACHES=_LOCMEM)
def test_public_object_in_r2_caches_head_result():
    cache.clear()
    remote = MagicMock()
    remote.exists.return_value = True
    with patch.object(storage_backends, "_public_r2_storage", return_value=remote):
        assert storage_backends.public_object_in_r2("library/1/a.jpg") is True
        assert storage_backends.public_object_in_r2("/library/1/a.jpg") is True
    assert remote.exists.call_count == 1


@override_settings(USE_R2_MEDIA=True, CACHES=_LOCMEM)
def test_public_object_in_r2_does_not_cache_errors():
    cache.clear()
    remote = MagicMock()
    remote.exists.side_effect = [RuntimeError("r2 down"), True]
    with patch.object(storage_backends, "_public_r2_storage", return_value=remote):
        assert storage_backends.public_object_in_r2("library/1/b.jpg") is False
        assert storage_backends.public_object_in_r2("library/1/b.jpg") is True


@override_settings(USE_R2_MEDIA=True, CACHES=_LOCMEM)
def test_remember_public_object_overrides_cached_miss():
    cache.clear()
    remote = MagicMock()
    remote.exists.return_value = False
    with patch.object(storage_backends, "_public_r2_storage", return_value=remote):
        assert storage_backends.public_object_in_r2("library/1/c.jpg") is False
        storage_backends.remember_public_object("library/1/c.jpg", True)
        assert storage_backends.public_object_in_r2("library/1/c.jpg") is True
    assert remote.exists.call_count == 1


@override_settings(USE_R2_MEDIA=False, CACHES=_LOCMEM)
def test_public_object_in_r2_off_without_r2():
    assert storage_backends.public_object_in_r2("library/1/d.jpg") is False