"""Shared helpers for Telegram / Fragment profile photo URLs."""

from __future__ import annotations


def is_inline_placeholder_photo_url(photo_url: str | None) -> bool:
    """Inline SVG (Fragment ``data:image/svg+xml``) is UI preview, not a CDN URL."""
    raw = (photo_url or "").strip().lower()
    if not raw:
        return False
    return raw.startswith("data:") or raw.startswith("blob:")


def http_photo_source_url(source_url: str | None) -> str | None:
    url = (source_url or "").strip()
    if not url or is_inline_placeholder_photo_url(url):
        return None
    if url.startswith("http://") or url.startswith("https://"):
        return url
    return None


def recipient_photo_placeholder_flag(photo_url: str | None) -> bool:
    return is_inline_placeholder_photo_url(photo_url)