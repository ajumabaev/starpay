from aiogram import Router, types
from aiogram.filters import CommandStart
from aiogram.utils.keyboard import InlineKeyboardBuilder
from django.utils.translation import gettext as _
from constance import config
import asyncio

router = Router()

@router.message(CommandStart())
async def cmd_start(message: types.Message):
    builder = InlineKeyboardBuilder()
    webapp_url = await asyncio.to_thread(lambda: config.WEBAPP_URL)
    builder.row(types.InlineKeyboardButton(
        text=_("Open App"),
        web_app=types.WebAppInfo(url=webapp_url)
    ))

    welcome_msg = _("Welcome, %(name)s!") % {
        'name': message.from_user.first_name
    }

    await message.answer(
        welcome_msg,
        reply_markup=builder.as_markup()
    )