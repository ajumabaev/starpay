"""Serve legacy /media on VPS or redirect to Cloudflare CDN (R2 public bucket)."""

from __future__ import annotations

import mimetypes
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponseNotModified, HttpResponseRedirect
from django.utils.http import http_date
from django.views.static import was_modified_since

from config.storage_backends import PublicR2Storage, public_cdn_url, public_object_in_r2


def _stream_from_r2(name: str):
    content_type, encoding = mimetypes.guess_type(name)
    content_type = content_type or "application/octet-stream"
    storage = PublicR2Storage()
    handle = storage.open(name, "rb")
    response = FileResponse(handle, content_type=content_type)
    if encoding:
        response.headers["Content-Encoding"] = encoding
    response.headers["Cache-Control"] = "public, max-age=86400, stale-while-revalidate=604800"
    response.headers["CDN-Cache-Control"] = "public, max-age=86400, stale-while-revalidate=604800"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def media_serve(request, path: str):
    """Legacy /media/* — stream from R2 or 302 to CDN; otherwise local disk."""
    name = (path or "").lstrip("/")
    cdn_url = public_cdn_url(name)
    in_r2 = bool(cdn_url) and public_object_in_r2(name)
    if in_r2:
        if getattr(settings, "LIBRARY_MEDIA_VIA_ORIGIN", False):
            return _stream_from_r2(name)
        response = HttpResponseRedirect(cdn_url, status=302)
        response.headers["Cache-Control"] = "public, max-age=300"
        return response

    document_root = Path(settings.MEDIA_ROOT).resolve()
    fullpath = (document_root / path).resolve()
    if not str(fullpath).startswith(str(document_root)) or not fullpath.is_file():
        if cdn_url and getattr(settings, "USE_R2_MEDIA", False):
            return HttpResponseRedirect(cdn_url, status=302)
        raise Http404("Media not found")

    statobj = fullpath.stat()
    if not was_modified_since(request.META.get("HTTP_IF_MODIFIED_SINCE"), statobj.st_mtime):
        return HttpResponseNotModified()

    etag = f'W/"{statobj.st_mtime_ns:x}-{statobj.st_size:x}"'
    if_none_match = (request.META.get("HTTP_IF_NONE_MATCH") or "").strip()
    if if_none_match and if_none_match == etag:
        return HttpResponseNotModified()

    content_type, encoding = mimetypes.guess_type(str(fullpath))
    content_type = content_type or "application/octet-stream"
    response = FileResponse(fullpath.open("rb"), content_type=content_type)
    if encoding:
        response.headers["Content-Encoding"] = encoding
    response.headers["Last-Modified"] = http_date(statobj.st_mtime)
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = "public, max-age=86400, stale-while-revalidate=604800"
    response.headers["CDN-Cache-Control"] = "public, max-age=86400, stale-while-revalidate=604800"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response