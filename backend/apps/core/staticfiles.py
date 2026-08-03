"""Static storage that version-stamps URLs.

Admin assets (Unfold, Django admin) live at stable unversioned paths, so a
package upgrade keeps the old file cached in browsers and CDNs while templates
already expect the new one. Stamping ?v=<version> changes the cache key.
"""

from __future__ import annotations

import time
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version

from django.conf import settings
from whitenoise.storage import CompressedStaticFilesStorage


@lru_cache(maxsize=1)
def asset_version() -> str:
    override = (getattr(settings, "STATIC_ASSET_VERSION", "") or "").strip()
    if override:
        return override

    parts = []
    for package in ("django-unfold", "django"):
        try:
            parts.append(version(package))
        except PackageNotFoundError:
            continue

    if settings.DEBUG:
        # Local edits to admin CSS/JS must show up without a manual hard reload.
        parts.append(str(int(time.time())))

    return "-".join(parts) or "dev"


class VersionedStaticFilesStorage(CompressedStaticFilesStorage):
    def url(self, name: str) -> str:
        url = super().url(name)
        if "?" in url:
            return url
        return f"{url}?v={asset_version()}"
