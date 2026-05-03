import logging
from concurrent.futures import ThreadPoolExecutor

from core.rate_limiter import rate_limit, user_or_ip_key
from django.http import JsonResponse
from django.utils.translation import gettext_lazy as _
from ninja import Router, Schema

from .tasks import validate_username_task

logger = logging.getLogger(__name__)

router = Router(tags=["Fragment"])

# Dedicated thread pool for Playwright-based validation so long-running
# browser calls don't exhaust Daphne's default ASGI thread pool.
_playwright_executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="playwright")

class UsernameSchema(Schema):
    username: str

@router.post("/validate-username/")
@rate_limit(user_or_ip_key, limit=25, period=60, cooldown=1, error_msg=_("Too many username checks. Please wait."))
def validate_username(request, data: UsernameSchema):
    username = data.username
    if not username:
        return JsonResponse({"valid": False, "detail": str(_("Username required."))}, status=400)
    try:
        # Run the blocking Playwright call in a dedicated thread pool so we
        # don't block Daphne's ASGI worker thread for 5-10 seconds per request.
        future = _playwright_executor.submit(validate_username_task, username)
        result = future.result(timeout=30)
            
        if not isinstance(result, dict):
            logger.error("validate_username_task returned invalid type: %s", type(result))
            return JsonResponse({"valid": False, "detail": str(_("Invalid task result."))}, status=400)
            
        found = result.get('found', False)
        name = result.get('name') or username
        return JsonResponse({
            "valid": found,
            "name": name,
            "found": found,
            "photo_url": result.get('photo_url')
        })
    except Exception as e:
        # Check if it's a "User not found" or "Invalid format" error from the library
        error_str = str(e)
        if "UserNotFoundError" in type(e).__name__ or "User not found" in error_str or "Invalid username format" in error_str:
            return JsonResponse({"valid": False, "found": False, "error": error_str})
            
        logger.exception("Username validation failed")
        return JsonResponse({"valid": False, "detail": str(_("Validation failed. Please try again."))}, status=400)

@router.post("/validate-ton/")
@rate_limit(user_or_ip_key, limit=25, period=60, cooldown=1, error_msg=_("Too many address checks. Please wait."))
def validate_ton(request, data: UsernameSchema):
    address = data.username.strip()
    if not address:
        return JsonResponse({"valid": False, "detail": str(_("Address required."))}, status=400)
    try:
        from pytoniq_core import Address
        # pytoniq_core automatically validates base64url checksums and lengths.
        addr = Address(address)
        # Standardize return object to mirror the username validator.
        return JsonResponse({
            "valid": True,
            "name": addr.to_str(is_bounceable=False),
            "found": True,
        })
    except Exception:
        return JsonResponse({"valid": False, "found": False, "error": str(_("Invalid TON address format."))})
