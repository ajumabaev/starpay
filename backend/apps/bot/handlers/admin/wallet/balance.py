from aiogram import Router, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CopyTextButton
from django.utils.translation import gettext as _
from django.utils.translation import override
from apps.bot.utils.user import is_admin

router = Router()

@router.message(Command("balance"))
async def cmd_balance(message: types.Message, lang: str = 'en'):
    if not await is_admin(message.from_user.id):
        return
        
    from apps.automation.fragment.client import fragment_service
    try:
        health = await fragment_service.health_check()
        balance = health.get("balance_ton")
        address_full = health.get("address_full", "")
        warning = health.get("warning")
        
        with override(lang):
            if balance is not None:
                msg = _("💰 <b>Wallet Balance:</b> %(balance).2f TON\n") % {"balance": balance}
            else:
                msg = _("💰 <b>Wallet Balance:</b> Unknown\n")
                
            if address_full:
                if "LOCKED_VAULT" in address_full:
                    masked = address_full
                else:
                    masked = f"{address_full[:6]}...{address_full[-6:]}"
                msg += _("🏦 <b>Address:</b> <code>%(address)s</code>\n") % {"address": masked}
            
            if warning:
                msg += f"\n⚠️ <b>Warning:</b> {warning}"

            markup = None
            if address_full:
                buttons = [[
                    InlineKeyboardButton(text=_("💎 Top Up"), url=f"https://app.tonkeeper.com/transfer/{address_full}"),
                    InlineKeyboardButton(text=_("Copy"), copy_text=CopyTextButton(text=address_full))
                ]]
                markup = InlineKeyboardMarkup(inline_keyboard=buttons)
            
        await message.answer(msg, reply_markup=markup, parse_mode="HTML")
    except Exception as e:
        with override(lang):
            await message.answer(_("❌ Failed to fetch balance: %(error)s") % {"error": str(e)})