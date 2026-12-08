"""Square WebP avatars (thumb + preview), aligned with gift raster sizes."""

from __future__ import annotations

import logging
from io import BytesIO

logger = logging.getLogger(__name__)

# Gift list thumbs are ~128px; profile UI max ~76px — 256px preview is enough at 3× DPR.
AVATAR_THUMB_EDGE = 128
AVATAR_PREVIEW_EDGE = 256
_WEBP_QUALITY = 85


def avatar_thumb_storage_name(user_id: int) -> str:
    return f"users/avatars/u{int(user_id)}_thumb.webp"


def avatar_preview_storage_name(user_id: int) -> str:
    return f"users/avatars/u{int(user_id)}.webp"


def _square_cover_resize(img, size: int):
    from PIL import Image

    w, h = img.size
    if w <= 0 or h <= 0:
        return None
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    cropped = img.crop((left, top, left + side, top + side))
    if side != size:
        cropped = cropped.resize((size, size), Image.Resampling.LANCZOS)
    return cropped


def _encode_webp(img) -> bytes | None:
    from PIL import Image

    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA")
    elif img.mode == "RGB":
        pass
    out = BytesIO()
    img.save(out, format="WEBP", quality=_WEBP_QUALITY, method=4)
    data = out.getvalue()
    return data if data else None


def rasterize_svg_webp_variants(svg_data: bytes) -> tuple[bytes, bytes] | None:
    """Rasterize Telegram / Fragment placeholder SVG to thumb + preview WebP."""
    if not svg_data or len(svg_data) > 512 * 1024:
        return None
    try:
        import cairosvg

        png = cairosvg.svg2png(bytestring=svg_data, output_width=AVATAR_PREVIEW_EDGE)
        if not png:
            return None
        return raster_avatar_webp_variants(png)
    except Exception:  # noqa: BLE001
        logger.debug("avatar_svg_raster_failed", exc_info=True)
        return None


def raster_avatar_webp_variants(data: bytes) -> tuple[bytes, bytes] | None:
    """Return (thumb_128_webp, preview_256_webp) from arbitrary raster bytes."""
    if not data or len(data) > 4 * 1024 * 1024:
        return None
    try:
        from PIL import Image, ImageOps

        with Image.open(BytesIO(data)) as opened:
            img = ImageOps.exif_transpose(opened)
            thumb_img = _square_cover_resize(img.copy(), AVATAR_THUMB_EDGE)
            preview_img = _square_cover_resize(img, AVATAR_PREVIEW_EDGE)
        if thumb_img is None or preview_img is None:
            return None
        thumb_bytes = _encode_webp(thumb_img)
        preview_bytes = _encode_webp(preview_img)
        if not thumb_bytes or not preview_bytes:
            return None
        return thumb_bytes, preview_bytes
    except Exception:  # noqa: BLE001
        logger.debug("avatar_webp_encode_failed", exc_info=True)
        return None