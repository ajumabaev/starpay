import json
import logging
from django.conf import settings
from django.http import JsonResponse
from django.db import connection
from django.db.utils import OperationalError
from django.utils.translation import gettext_lazy as _
from ninja import NinjaAPI
from ninja.security import django_auth
from constance import config
from core.auth import global_auth

from apps.orders.api import router as orders_router
from apps.users.api import router as users_router
from apps.wallet.api import router as wallet_router
from apps.products.api import router as products_router
from apps.automation.fragment.api import router as fragment_router

logger = logging.getLogger(__name__)

api = NinjaAPI(
    title="Premium Service API",
    version="1.0.0",
    docs_url="/docs/" if settings.DEBUG else None,
    auth=[global_auth],
)

# ── Sub-routers ────────────────────────────────────────────────────────────────
api.add_router("/orders/",    orders_router)
api.add_router("/users/",     users_router)
api.add_router("/wallet/",    wallet_router)
api.add_router("/shop/",      products_router)
api.add_router("/fragment/",  fragment_router)


# ── Health Check Endpoint ──────────────────────────────────────────────────────

from django.core.cache import cache
from core.rate_limiter import rate_limit, ip_key
from apps.bot.utils.notify import notify_staff_error_sync

@api.get("/health", tags=["health"], auth=None)
@rate_limit(ip_key, limit=120, period=60)
def health_check(request):
    """
    Simple health check endpoint for frontend service status.
    Returns 200 OK if backend is healthy, otherwise 503 Service Unavailable.
    Caches result for 15 seconds to minimize DB load.
    """
    cache_key = "system_health_status"
    cached_result = cache.get(cache_key)
    if cached_result:
        if cached_result.get("status") == "unhealthy":
            return JsonResponse(cached_result, status=503)
        return cached_result

    try:
        cached_status = cache.get("service_status_cache")
        if cached_status:
            status = cached_status
        else:
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1')
            status = _compute_service_status()

        if status.get('state') == 'error':
            result = {"status": "unhealthy", "message": status.get('message', str(_('Service unhealthy')))}
            # Notify admins and rate limit it (10 mins)
            if not cache.get("health_error_notified"):
                try:
                    notify_staff_error_sync(
                        title="System Unavailable (Health Check Failed)",
                        details={"Reason": result["message"]}
                    )
                    cache.set("health_error_notified", True, 600)
                except Exception as e:
                    logger.error(f"Failed to notify staff of health check failure: {e}")
            cache.set(cache_key, result, 15)
            return JsonResponse(result, status=503)
        
        result = {"status": "healthy", "message": str(_("Backend is operational"))}
        cache.delete("health_error_notified")
        cache.set(cache_key, result, 15)
        return result
    except OperationalError:
        return JsonResponse({"status": "unhealthy", "message": str(_("Database connection failed"))}, status=503)
    except Exception:
        logger.exception("Health check failed")
        return JsonResponse({"status": "unhealthy", "message": str(_("Health check failed"))}, status=503)

def _compute_service_status() -> dict:
    """
    Returns the current system health as a dict with keys:
      state   : "initializing" | "ready" | "error"
      message : str | None
    
    Health criteria:
    - MAINTENANCE_MODE constance flag is False
    - WALLET_API_KEY is defined and valid
    - At least 1 active Wallet
    - At least 1 active FragmentAccount
    - At least 2 active TelegramAccounts total
    - At least 1 active TelegramAccount with can_monitor_payments=True
    """
    try:
        if config.MAINTENANCE_MODE:
            return {"state": "error", "message": str(_("Service is under maintenance. Please try again later."))}

        # 1. Validate TON API Key
        api_key = getattr(settings, 'WALLET_API_KEY', None)
        if not api_key:
            return {"state": "error", "message": str(_("API key configuration missing. Please try again later."))}

        from apps.automation.models import FragmentAccount, TelegramAccount
        from apps.wallet.models import Wallet

        # 2. Validate TON Wallet
        # Needs at least one active TON wallet for blockchain operations
        has_wallet = Wallet.objects.filter(is_active=True).exists()
        if not has_wallet:
            return {"state": "error", "message": str(_("Wallet configuration unavailable. Please try again later."))}

        # 3. Validate Monitoring Capability
        # Needs at least one active authorized monitor account AND the background loop running
        has_monitor_db = TelegramAccount.objects.filter(
            is_active=True, 
            is_authorized=True,
            can_monitor_payments=True
        ).exists()
        
        from apps.automation.telegram.runner import is_monitor_running
        is_running = is_monitor_running()
        
        if not has_monitor_db or not is_running:
            return {"state": "error", "message": str(_("Payment monitoring unavailable. Please try again later."))}

        # 3. Validate Fragment Capability
        # Needs at least one active Fragment account where the linked Telegram account is authorized
        has_fragment_buyer = FragmentAccount.objects.filter(
            is_active=True, 
            telegram_account__is_active=True,
            telegram_account__is_authorized=True,
            telegram_account__can_buy_fragment=True
        ).exists()
        
        if not has_fragment_buyer:
            return {"state": "error", "message": str(_("Fragment automation unavailable. Please try again later."))}

        # 3. Final Result
        return {"state": "ready", "message": None}

    except Exception:
        logger.exception("Error computing service status")
        return {"state": "error", "message": str(_("Service check failed. Please try again later."))}





def bad_gateway_view(request):
    """
    Registered as a Django error URL so Nginx can proxy to it for 502 pages.
    GET /api/v1/bad-gateway/
    """
    return JsonResponse(
        {
            "state": "error",
            "message": str(_("Service is temporarily unavailable. Please try again shortly.")),
        },
        status=503,
    )
