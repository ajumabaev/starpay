import asyncio
from aiogram import Router, types
from aiogram.filters import Command
from django.utils.translation import gettext as _
from apps.bot.utils.user import is_admin
from core.vault import vault

router = Router()

@router.message(Command("vaultstatus"))
@router.message(Command("status"))
async def cmd_vault_status(message: types.Message):
    if not await is_admin(message.from_user.id):
        return
        
    is_ok = vault.is_unlocked()
    
    if is_ok:
        status_text = _("✅ <b>Vault: Operational</b>\n\nEncryption system is active and hardware-bound. Critical operations are running normally.")
    else:
        status_text = _("❌ <b>Vault: Locked</b>\n\nThe automated vault could not be initialized. Check /root/.secrets/ and run 'initvault' in the container.")
        
    await message.answer(status_text, parse_mode="HTML")

# Note: /unlock and /lock are now obsolete as the vault is fully automated and hardware-bound.
