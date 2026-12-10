"""Center-crop shop announcement banners to 1200×322 before MediaAsset storage."""

from __future__ import annotations

import struct
from io import BytesIO

from django.core.files.uploadedfile import InMemoryUploadedFile, UploadedFile

ANNOUNCEMENT_ASPECT_W = 1200
ANNOUNCEMENT_ASPECT_H = 322
MAX_ANNOUNCEMENT_WIDTH = 1200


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


def prepare_shop_announcement_upload(upload: UploadedFile) -> UploadedFile:
    """Center-crop to 1200:322 and downscale — skip Pillow when already exact."""
    aw, ah = ANNOUNCEMENT_ASPECT_W, ANNOUNCEMENT_ASPECT_H
    width, height = read_image_dimensions(upload)
    if width and height:
        ratio = width / height
        target = aw / ah
        if abs(ratio - target) <= 0.02 and width <= MAX_ANNOUNCEMENT_WIDTH:
            return upload

    try:
        from PIL import Image
    except ImportError:
        return upload

    if hasattr(upload, "seek"):
        upload.seek(0)
    raw = upload.read() if hasattr(upload, "read") else b""
    if hasattr(upload, "seek"):
        upload.seek(0)
    if not raw:
        return upload

    try:
        with Image.open(BytesIO(raw)) as img:
            name = (getattr(upload, "name", "") or "announcement.jpg").strip()
            cropped = _center_crop_to_aspect(img, aw, ah)
            out_w = min(cropped.size[0], MAX_ANNOUNCEMENT_WIDTH)
            out_h = max(1, int(round(out_w * ah / aw)))
            if cropped.size != (out_w, out_h):
                cropped = cropped.resize((out_w, out_h), Image.Resampling.LANCZOS)

            transparent = _image_has_transparency(cropped)
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else "jpg"
            keep_alpha = ext == "png" or transparent

            buf = BytesIO()
            if ext == "png" or keep_alpha:
                rgba = cropped.convert("RGBA") if cropped.mode != "RGBA" else cropped
                if not name.lower().endswith(".png"):
                    name = f"{name.rsplit('.', 1)[0] if '.' in name else name}.png"
                rgba.save(buf, format="PNG", compress_level=6)
                content_type = "image/png"
                filename = name
            else:
                rgb = cropped.convert("RGB")
                rgb.save(buf, format="WEBP", quality=88, method=6)
                content_type = "image/webp"
                stem = name.rsplit(".", 1)[0] if "." in name else name
                filename = f"{stem}.webp"

            buf.seek(0)
            return InMemoryUploadedFile(
                buf,
                upload.field_name if hasattr(upload, "field_name") else None,
                filename,
                content_type,
                buf.getbuffer().nbytes,
                None,
            )
    except Exception:
        if hasattr(upload, "seek"):
            upload.seek(0)
        return upload