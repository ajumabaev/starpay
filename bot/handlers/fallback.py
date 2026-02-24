
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
import logging

logger = logging.getLogger(__name__)

router = Router()

@router.message(F.chat.type == "private")
async def unhandled_message_handler(message: Message):
    """
    Catch any message that hasn't been handled by previous routers.
    We don't delete it immediately. It's already tracked by MessageTrackerMiddleware
    and will be cleaned up the next time the bot sends a new section (e.g. on menu click).
    Crucially, this handler does NOT call purge, so sending a random message
    won't delete the current bot interface.
    """
    logger.debug(f"Captured unhandled message {message.message_id} from {message.from_user.id}")
    # Do nothing, let it stay until the next valid interaction
    pass

@router.callback_query(F.message.chat.type == "private")
async def unhandled_callback_handler(callback: CallbackQuery):
    """
    Catch any callback that hasn't been handled by previous routers.
    Just answer it to avoid the spinning icon.
    """
    try:
        await callback.answer()
        logger.debug(f"Answered unhandled callback {callback.id} from {callback.from_user.id}")
    except Exception as e:
        logger.debug(f"Failed to answer unhandled callback {callback.id}: {e}")
