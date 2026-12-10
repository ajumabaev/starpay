"""Access policy: maintenance and blocked-user gating."""

from .exceptions import ClientError
from .readiness import is_client_gate_ready
from .services import get_or_create_app_config

# Paths allowed even in maintenance (relative to /api).
MAINTENANCE_ALLOW_PREFIXES = (
    "/health",
    "/ready",
    "/auth/telegram",
    "/auth/telegram/widget",
    "/auth/dev",
    "/auth/refresh",
    "/auth/logout",
    "/internal/",
    "/public/",
    "/webhooks/",
    "/analytics/events",
    "/sse/ticket",
    "/sse/stream",
)

# Mutations blocked in maintenance for everyone except staff.
MUTATION_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def is_maintenance_active() -> bool:
    """Admin flag OR client-gate failure (DB/redis/fragment session/…).

    Celery workers are ops-only (/ready/) — a worker blip must not hide the Mini App.
    """
    cfg = get_or_create_app_config()
    if cfg.maintenance_mode:
        return True
    return not is_client_gate_ready()


def enforce_client_access(*, user, path: str, method: str, allow_staff_bypass: bool = True) -> None:
    normalized = path[len("/api") :] if path.startswith("/api") else path
    if not normalized.startswith("/"):
        normalized = f"/{normalized}"

    if user is not None and getattr(user, "is_blocked", False):
        raise ClientError("USER_BLOCKED", "User is blocked", 403)

    if not is_maintenance_active():
        return

    if any(normalized.startswith(p) for p in MAINTENANCE_ALLOW_PREFIXES):
        return

    if method.upper() not in MUTATION_METHODS and not normalized.startswith("/wallet/"):
        # Allow safe reads during maintenance.
        if method.upper() == "GET":
            return

    if allow_staff_bypass and user is not None and getattr(user, "is_staff", False):
        return

    raise ClientError("MAINTENANCE_MODE", "Service is under maintenance", 503)
