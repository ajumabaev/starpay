from aiogram import Router, types
from aiogram.filters import Command
from apps.bot.utils.user import is_admin
from django.utils.translation import gettext as _
from django.utils.translation import override

router = Router()

@router.message(Command("commands"))
async def cmd_commands(message: types.Message, lang: str = 'en'):
    if not await is_admin(message.from_user.id):
        return
        
    with override(lang):
        msg = _("🛠 <b>Admin Commands Panel</b>\n\n")
        msg += _("<b>System & Monitoring:</b>\n")
        msg += _("• /health - <i>System health and connection status</i>\n")
        msg += _("• /metrics - <i>Quick executive dashboard summary</i>\n")
        msg += _("• /status - <i>Vault encryption and hardware lock status</i>\n\n")
        
        msg += _("<b>Wallet & Treasury:</b>\n")
        msg += _("• /balance - <i>Check Fragment Wallet balance</i>\n\n")
        
        msg += _("<b>Order Operations:</b>\n")
        msg += _("• /process &lt;id&gt; - <i>Manually process an order bypassing payment</i>\n")
        msg += _("• /retry &lt;id&gt; - <i>Retry a failed order</i>\n")
        msg += _("• /cancel &lt;id&gt; - <i>Cancel a pending or processing order</i>\n")
        
    await message.answer(msg, parse_mode="HTML")
