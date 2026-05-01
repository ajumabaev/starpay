import asyncio
import logging

from aiogram import Router, types
from aiogram.filters import CommandObject, CommandStart
from aiogram.utils.keyboard import InlineKeyboardBuilder
from constance import config
from django.utils.translation import gettext as _
from django.utils.translation import override

logger = logging.getLogger(__name__)

router = Router()


@router.message(CommandStart())
async def cmd_start(message: types.Message, command: CommandObject, lang: str = "en"):
    """
    Handle /start command in Telegram bot.

    - Handles referral code from command parameter (format: /start ref_XXXX)
    - Processes referral registration via ReferralService
    - Sends welcome message with web app link
    """
    # Process referral code if provided
    if command.args and command.args.startswith("ref_"):
        ref_code = command.args[4:]

        # Use ReferralService to handle the referral registration
        def process_referral():
            from apps.referrals.services import ReferralService

            result = ReferralService.process_referral_registration(
                telegram_id=message.from_user.id, referral_code=ref_code
            )
            return result

        try:
            result = await asyncio.to_thread(process_referral)
            if result["success"]:
                logger.info(
                    f"Referral registered: user={message.from_user.id}, "
                    f"referrer_id={result['referred_by_user_id']}"
                )
            else:
                logger.warning(f"Referral registration failed: {result['message']}")
        except Exception as e:
            logger.error(f"Error processing referral: {e}")

    # Sync telegram names
    def update_user_names():
        from django.contrib.auth import get_user_model
        User = get_user_model()
        user, _ = User.objects.get_or_create(telegram_id=message.from_user.id)
        
        needs_update = False
        update_fields = []
        if user.telegram_first_name != message.from_user.first_name:
            user.telegram_first_name = message.from_user.first_name
            update_fields.append("telegram_first_name")
            needs_update = True
        if user.telegram_last_name != message.from_user.last_name:
            user.telegram_last_name = message.from_user.last_name
            update_fields.append("telegram_last_name")
            needs_update = True
        if user.telegram_username != message.from_user.username:
            user.telegram_username = message.from_user.username
            update_fields.append("telegram_username")
            needs_update = True
            
        if needs_update:
            user.save(update_fields=update_fields)

        # Sync welcome bonus just in case
        from apps.users.services import ensure_welcome_bonus
        ensure_welcome_bonus(user)

    try:
        await asyncio.to_thread(update_user_names)
    except Exception as e:
        logger.error(f"Error updating user names: {e}")

    webapp_url = await asyncio.to_thread(lambda: config.WEBAPP_URL)

    # Use override() so that gettext() picks up the correct language
    # regardless of which thread the async event loop is currently on.
    with override(lang):
        open_app_text = _("Open App")
        welcome_msg = _("Welcome, %(name)s!") % {"name": message.from_user.first_name}

    builder = InlineKeyboardBuilder()
    builder.row(
        types.InlineKeyboardButton(
            text=open_app_text, web_app=types.WebAppInfo(url=webapp_url)
        )
    )

    await message.answer(welcome_msg, reply_markup=builder.as_markup())
