from django.conf import settings
from django.utils import timezone, translation
from django.utils.deprecation import MiddlewareMixin

from apps.core.admin_paths import is_admin_request_path
from apps.core.utils_timezone import resolve_request_timezone


SUPPORTED_LOCALES = {code for code, _ in getattr(settings, "LANGUAGES", [("en", "English")])}


def resolve_accept_language(header: str) -> str:
    if not header:
        return settings.LANGUAGE_CODE
    for part in header.split(","):
        token = part.split(";")[0].strip().lower().replace("_", "-")
        if not token:
            continue
        if token in SUPPORTED_LOCALES:
            return token
        primary = token.split("-")[0]
        if primary in SUPPORTED_LOCALES:
            return primary
    return settings.LANGUAGE_CODE


class StaffLocaleMiddleware(MiddlewareMixin):
    """Activate admin UI language for staff; optionally persist empty user.locale."""

    def process_request(self, request) -> None:
        if not is_admin_request_path(request.path):
            return

        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False):
            return

        session_language = request.session.get("django_language")
        cookie_language = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
        if session_language in SUPPORTED_LOCALES:
            language = session_language
        elif cookie_language in SUPPORTED_LOCALES:
            language = cookie_language
        else:
            preferred = (getattr(user, "locale", "") or "").strip().lower()
            if preferred in SUPPORTED_LOCALES:
                language = preferred
            else:
                header = request.META.get("HTTP_ACCEPT_LANGUAGE", "")
                language = resolve_accept_language(header)
                if getattr(user, "is_staff", False) and not preferred and getattr(user, "pk", None):
                    # Avoid full model save/signals on admin clicks — one cheap UPDATE.
                    type(user).objects.filter(pk=user.pk, locale="").update(locale=language)
                    user.locale = language

        translation.activate(language)
        request.LANGUAGE_CODE = language


class StaffTimezoneMiddleware(MiddlewareMixin):
    """Activate browser/staff TZ so admin dates render in local time (DB stays UTC)."""

    def process_request(self, request) -> None:
        if request.path.startswith("/api/"):
            timezone.deactivate()
            return
        if not is_admin_request_path(request.path):
            return
        # Keep activation for the whole request (including template render).
        timezone.activate(resolve_request_timezone(request))

    def process_response(self, request, response):
        # Do not deactivate before the response body is fully rendered for TemplateResponse.
        # Gunicorn serves already-rendered content here; safe to clear the thread-local TZ.
        if is_admin_request_path(request.path) or request.path.startswith("/api/"):
            timezone.deactivate()
        return response
