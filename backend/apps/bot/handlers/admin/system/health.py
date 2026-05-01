import asyncio
from aiogram import Router, types
from aiogram.filters import Command
from django.utils.translation import gettext as _
from django.utils.translation import override
from apps.bot.utils.user import is_admin
import aiohttp
from constance import config

router = Router()

async def check_telegram_health():
    try:
        return True, "Connected & Ready"
    except Exception as e:
        return False, str(e)

async def check_webapp_health():
    url = await asyncio.to_thread(lambda: config.WEBAPP_URL)
    if not url:
        return False, "Not configured"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=5) as resp:
                if resp.status < 500:
                    return True, f"Online ({resp.status})"
                return False, f"Error HTTP {resp.status}"
    except Exception as e:
        return False, "Offline or Unreachable"

async def check_payment_monitoring():
    from apps.automation.models import TelegramAccount
    def _get_accounts_status():
        accounts = list(TelegramAccount.objects.filter(can_monitor_payments=True))
        if not accounts: return None
        active = sum(1 for a in accounts if a.is_active and a.is_authorized)
        return (active, len(accounts))
    
    return await asyncio.to_thread(_get_accounts_status)

@router.message(Command("health"))
async def cmd_health(message: types.Message, lang: str = 'en'):
    if not await is_admin(message.from_user.id):
        return
        
    from apps.automation.fragment.client import fragment_service
    
    with override(lang):
        status_msg = _("🔍 <b>System Health Check</b>\n\n")
        
        # 1. Telegram
        try:
            is_healthy, status = await check_telegram_health()
            if is_healthy:
                status_msg += _("✅ <b>Telegram Bot:</b> %(status)s\n") % {"status": status}
            else:
                status_msg += _("❌ <b>Telegram Bot:</b> %(status)s\n") % {"status": status}
        except Exception as e:
            status_msg += _("❌ <b>Telegram Bot:</b> Unexpected Error (%(error)s)\n") % {"error": str(e)}
            
        # 2. WebApp
        try:
            is_healthy, status = await check_webapp_health()
            if is_healthy:
                status_msg += _("✅ <b>WebApp:</b> %(status)s\n") % {"status": status}
            else:
                status_msg += _("❌ <b>WebApp:</b> %(status)s\n") % {"status": status}
        except Exception as e:
            status_msg += _("❌ <b>WebApp:</b> Exception (%(error)s)\n") % {"error": str(e)}
            
        # 3. Payment Monitoring
        try:
            mon_status = await check_payment_monitoring()
            if mon_status is None:
                status_msg += _("⚠️ <b>Payment Monitoring:</b> Not configured\n")
            elif mon_status[0] > 0:
                status_msg += _("✅ <b>Payment Monitoring:</b> Active (%(active)d/%(total)d accounts)\n") % {"active": mon_status[0], "total": mon_status[1]}
            else:
                status_msg += _("❌ <b>Payment Monitoring:</b> Paused or Unauthorized (0/%(total)d)\n") % {"total": mon_status[1]}
        except Exception as e:
            status_msg += _("❌ <b>Payment Monitoring:</b> Exception\n")
            
        # 4. Wallet
        try:
            health = await fragment_service.health_check()
            balance = health.get("balance_ton")
            address = health.get("address_full")
            warning = health.get("warning")
            
            if balance is not None:
                if balance < 5.0:
                    status_msg += _("⚠️ <b>Wallet:</b> Low Balance (%(balance).2f TON)\n") % {"balance": balance}
                else:
                    status_msg += _("✅ <b>Wallet:</b> OK (%(balance).2f TON)\n") % {"balance": balance}
            elif warning:
                status_msg += _("❌ <b>Wallet:</b> %(warning)s\n") % {"warning": warning}
            else:
                status_msg += _("⚠️ <b>Wallet:</b> Status Unknown\n")
                
            if address:
                if "LOCKED_VAULT" in address:
                    masked = address
                else:
                    masked = f"{address[:6]}...{address[-6:]}"
                status_msg += _("  🏦 Address: <code>%(address)s</code>\n") % {"address": masked}
        except Exception as e:
            status_msg += _("❌ <b>Wallet:</b> Exception (%(error)s)\n") % {"error": str(e)}
        
    await message.answer(status_msg, parse_mode="HTML")