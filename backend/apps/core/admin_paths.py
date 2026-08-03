from django.conf import settings


def admin_url_prefix() -> str:
    """Return admin mount path with slashes, e.g. /admin/."""
    path = getattr(settings, "DJANGO_ADMIN_URL_PATH", None) or getattr(settings, "ADMIN_URL_PATH", "admin")
    path = str(path).strip().strip("/") or "admin"
    return f"/{path}/"


def is_admin_request_path(path: str) -> bool:
    prefix = admin_url_prefix()
    bare = prefix.rstrip("/")
    return path.startswith(prefix) or path.rstrip("/") == bare
