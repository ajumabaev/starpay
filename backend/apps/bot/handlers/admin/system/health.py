import asyncio
from aiogram import Router, types
from aiogram.filters import Command
from django.utils.translation import gettext as _
from apps.bot.utils.user import is_admin

router = Router()

async def check_telegram_health():
    """
    Simple telegram health check without using models.
    Returns True if we're able to process this message (so connection is OK).
    """
    try:
        # If we're here, it means:
        # 1. The bot is running
        # 2. The webhook/polling is working
        # 3. We received a message from Telegram
        # All of these mean Telegram connection is healthy
        return True, "Connected & Ready"
    except Exception as e:
        return False, str(e)

@router.message(Command("health"))
async def cmd_health(message: types.Message):
    if not await is_admin(message.from_user.id):
        return
        
    from apps.automation.fragment.client import fragment_service
    
    status_msg = _("🔍 <b>System Health Check</b>\n\n")
    
    # Telegram
    try:
        is_healthy, status = await check_telegram_health()
        if is_healthy:
            status_msg += _("✅ <b>Telegram Bot:</b> %(status)s\n") % {"status": status}
        else:
            status_msg += _("❌ <b>Telegram Bot:</b> %(status)s\n") % {"status": status}
    except Exception as e:
        status_msg += _("❌ <b>Telegram Bot:</b> Unexpected Error (%(error)s)\n") % {"error": str(e)}
        
    # Fragment Wallet
    try:
        health = await fragment_service.health_check()
        balance = health.get("balance_ton")
        address = health.get("address_full")
        warning = health.get("warning")
        
        if balance is not None:
            # Balance is available and valid
            if balance < 5.0:
                status_msg += _("⚠️ <b>Fragment Wallet:</b> Low Balance (%(balance).2f TON)\n") % {"balance": balance}
            else:
                status_msg += _("✅ <b>Fragment Wallet:</b> OK (%(balance).2f TON)\n") % {"balance": balance}
        elif warning:
            status_msg += _("❌ <b>Fragment Wallet:</b> %(warning)s\n") % {"warning": warning}
        else:
            status_msg += _("⚠️ <b>Fragment Wallet:</b> Status Unknown\n")
            
        # Add address if available
        if address:
            if "LOCKED_VAULT" in address:
                masked = address
            else:
                masked = f"{address[:6]}...{address[-6:]}"
            status_msg += _("  🏦 Address: <code>%(address)s</code>\n") % {"address": masked}
    except Exception as e:
        status_msg += _("❌ <b>Fragment Wallet:</b> Exception (%(error)s)\n") % {"error": str(e)}
        
    await message.answer(status_msg, parse_mode="HTML")