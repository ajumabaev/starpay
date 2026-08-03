"""Django root error handlers — JSON for /api/, HTML defaults elsewhere."""

from __future__ import annotations

from django.core.exceptions import DisallowedHost
from django.http import JsonResponse
from django.views import defaults


def _api_json(code: str, message: str, status: int) -> JsonResponse:
    return JsonResponse({"code": code, "client_message": message, "meta_safe": {}}, status=status)


def _is_api(request) -> bool:
    return request.path.startswith("/api/")


def handler400(request, exception):
    if _is_api(request):
        if isinstance(exception, DisallowedHost):
            return _api_json(
                "INVALID_HOST",
                "Public host is not allowed. Set PUBLIC_ORIGIN in .env to your public URL and restart.",
                400,
            )
        return _api_json("BAD_REQUEST", "Bad request", 400)
    return defaults.bad_request(request, exception)


def handler403(request, exception):
    if _is_api(request):
        return _api_json("FORBIDDEN", "Forbidden", 403)
    return defaults.permission_denied(request, exception)


def handler404(request, exception):
    if _is_api(request):
        return _api_json("NOT_FOUND", "Not found", 404)
    return defaults.page_not_found(request, exception)


def handler500(request):
    if _is_api(request):
        return _api_json("INTERNAL_ERROR", "Something went wrong", 500)
    return defaults.server_error(request)
