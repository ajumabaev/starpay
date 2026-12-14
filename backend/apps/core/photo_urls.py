"""Shared helpers for Telegram / Fragment profile photo URLs."""

from __future__ import annotations

import base64
import re
from urllib.parse import unquote_to_bytes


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


def decode_inline_photo_data_url(photo_url: str | None) -> tuple[bytes, str] | None:
    """Decode ``data:image/...`` (base64 or percent-encoded) for Fragment placeholder SVG."""
    raw = (photo_url or "").strip()
    if not raw.lower().startswith("data:"):
        return None
    try:
        header, payload = raw.split(",", 1)
    except ValueError:
        return None
    media = header[5:].split(";", 1)[0].strip().lower()
    if ";base64" in header.lower():
        # Fragment mixes ``;base64`` with percent-encoded payload (``%2B`` → ``+``).
        from urllib.parse import unquote

        payload_clean = unquote(payload)
        pad = (-len(payload_clean)) % 4
        if pad:
            payload_clean = payload_clean + ("=" * pad)
        try:
            data = base64.b64decode(payload_clean, validate=False)
        except Exception:  # noqa: BLE001
            return None
    else:
        data = unquote_to_bytes(payload)
    if not data or len(data) > 512 * 1024:
        return None
    ct = media or "application/octet-stream"
    if "svg" in ct or b"<svg" in data[:400] or data.lstrip().startswith(b"<?xml"):
        ct = "image/svg+xml"
    return data, ct


def svg_visual_fingerprint(data: bytes) -> str:
    """Stable hash of SVG visuals (fills, shapes, letter) for default-avatar revision."""
    import hashlib

    text = data.decode("utf-8", errors="replace")
    compact = re.sub(r"\s+", " ", text).strip()
    fills = tuple(sorted({m.lower() for m in re.findall(r'fill="([^"]+)"', text, re.I)}))
    circle_tags = tuple(re.findall(r"<circle[^>]*>", text, re.I))
    text_tags = tuple(re.findall(r"<text[^>]*>.*?</text>", text, re.I | re.S))
    payload = "|".join(
        [
            ",".join(fills),
            str(len(circle_tags)),
            "".join(text_tags),
            hashlib.sha256(compact.encode("utf-8")).hexdigest()[:20],
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]