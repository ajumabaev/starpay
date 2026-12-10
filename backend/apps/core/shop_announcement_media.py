"""Center-crop shop announcement banners and emit WebP display + mobile variants."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from io import BytesIO

from django.core.files.uploadedfile import InMemoryUploadedFile, UploadedFile

ANNOUNCEMENT_ASPECT_W = 1200
ANNOUNCEMENT_ASPECT_H = 322
MAX_ANNOUNCEMENT_WIDTH = 1200
MOBILE_ANNOUNCEMENT_WIDTH = 720
DISPLAY_WEBP_QUALITY = 88
MOBILE_WEBP_QUALITY = 82


@dataclass(frozen=True)
class PreparedAnnouncementBundle:
    """Display (1200×322 max) + mobile (~720w) assets for shop carousel srcSet."""

    display: InMemoryUploadedFile
    mobile: InMemoryUploadedFile


def _read_upload_head(upload: UploadedFile, nbytes: int = 262_144) -> bytes:
    if hasattr(upload, "seek"):
        upload.seek(0)
    chunk = upload.read(nbytes) if hasattr(upload, "read") else b""
    if hasattr(upload, "seek"):
        upload.seek(0)
    return chunk or b""


def read_image_dimensions(upload: UploadedFile) -> tuple[int | None, int | None]:
    data = _read_upload_head(upload)
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        width, height = struct.unpack(">II", data[16:24])
        return int(width), int(height)
    if len(data) >= 4 and data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                height, width = struct.unpack(">HH", data[i + 5 : i + 9])
                return int(width), int(height)
            if marker == 0xD9 or marker == 0xDA:
                break
            if i + 4 > len(data):
                break
            length = struct.unpack(">H", data[i + 2 : i + 4])[0]
            i += 2 + length
    return None, None


def _center_crop_to_aspect(img, aspect_w: int, aspect_h: int):
    w, h = img.size
    target = aspect_w / aspect_h
    current = w / h
    if current > target:
        new_w = int(round(h * target))
        left = max(0, (w - new_w) // 2)
        return img.crop((left, 0, left + new_w, h))
    new_h = int(round(w / target))
    top = max(0, (h - new_h) // 2)
    return img.crop((0, top, w, top + new_h))


def _image_has_transparency(img) -> bool:
    from PIL import Image

    if img.mode in ("RGBA", "LA"):
        alpha = img.split()[-1]
        lo, _hi = alpha.getextrema()
        return lo < 255
    if img.mode == "P":
        converted = img.convert("RGBA")
        alpha = converted.split()[-1]
        lo, _hi = alpha.getextrema()
        return lo < 255
    return False


def _encode_webp_image(img, *, width: int, quality: int, stem: str, field_name: str | None) -> InMemoryUploadedFile:
    from PIL import Image

    aw, ah = ANNOUNCEMENT_ASPECT_W, ANNOUNCEMENT_ASPECT_H
    cropped = _center_crop_to_aspect(img, aw, ah)
    out_w = min(max(width, 1), cropped.size[0])
    out_h = max(1, int(round(out_w * ah / aw)))
    if cropped.size != (out_w, out_h):
        cropped = cropped.resize((out_w, out_h), Image.Resampling.LANCZOS)

    transparent = _image_has_transparency(cropped)
    if transparent:
        rgba = cropped.convert("RGBA") if cropped.mode != "RGBA" else cropped
        buf = BytesIO()
        rgba.save(buf, format="WEBP", quality=quality, method=6, lossless=False)
        content_type = "image/webp"
        filename = f"{stem}_m.webp" if width < MAX_ANNOUNCEMENT_WIDTH else f"{stem}.webp"
    else:
        rgb = cropped.convert("RGB")
        buf = BytesIO()
        rgb.save(buf, format="WEBP", quality=quality, method=6)
        content_type = "image/webp"
        filename = f"{stem}_m.webp" if width < MAX_ANNOUNCEMENT_WIDTH else f"{stem}.webp"

    buf.seek(0)
    return InMemoryUploadedFile(
        buf,
        field_name,
        filename,
        content_type,
        buf.getbuffer().nbytes,
        None,
    )


def prepare_shop_announcement_upload(upload: UploadedFile) -> PreparedAnnouncementBundle:
    """Always crop to 1200:322 and store WebP display + mobile (admin / library)."""
    try:
        from PIL import Image
    except ImportError:
        field = upload.field_name if hasattr(upload, "field_name") else None
        stem = (getattr(upload, "name", "") or "announcement").rsplit(".", 1)[0]
        return PreparedAnnouncementBundle(
            display=upload,
            mobile=upload,
        )

    if hasattr(upload, "seek"):
        upload.seek(0)
    raw = upload.read() if hasattr(upload, "read") else b""
    if hasattr(upload, "seek"):
        upload.seek(0)
    if not raw:
        field = upload.field_name if hasattr(upload, "field_name") else None
        return PreparedAnnouncementBundle(display=upload, mobile=upload)

    name = (getattr(upload, "name", "") or "announcement.jpg").strip()
    stem = name.rsplit(".", 1)[0] if "." in name else name
    field = upload.field_name if hasattr(upload, "field_name") else None

    try:
        with Image.open(BytesIO(raw)) as img:
            display = _encode_webp_image(
                img.copy(),
                width=MAX_ANNOUNCEMENT_WIDTH,
                quality=DISPLAY_WEBP_QUALITY,
                stem=stem,
                field_name=field,
            )
            mobile = _encode_webp_image(
                img.copy(),
                width=MOBILE_ANNOUNCEMENT_WIDTH,
                quality=MOBILE_WEBP_QUALITY,
                stem=stem,
                field_name=field,
            )
            return PreparedAnnouncementBundle(display=display, mobile=mobile)
    except Exception:
        if hasattr(upload, "seek"):
            upload.seek(0)
        return PreparedAnnouncementBundle(display=upload, mobile=upload)


def announcement_mobile_storage_name(main_storage_name: str) -> str:
    if not main_storage_name:
        return ""
    if main_storage_name.endswith(".webp"):
        return f"{main_storage_name[:-5]}_m.webp"
    if "." in main_storage_name:
        base = main_storage_name.rsplit(".", 1)[0]
        return f"{base}_m.webp"
    return f"{main_storage_name}_m.webp"