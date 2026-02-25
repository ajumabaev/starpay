import asyncio
from aiogram import Bot
from aiogram.types import Message, ReplyKeyboardMarkup, InlineKeyboardMarkup, ReplyKeyboardRemove
from bot.services.cleaner import MessageCleaner

def format_number(n: int | float) -> str:
    """Formats numbers for Uzbek audience: space as thousand separator, no decimals."""
    if n is None:
        return "0"
    try:
        # Round to nearest integer and format with spaces as thousand separators
        return f"{int(round(float(n))):,}".replace(",", " ")
    except (ValueError, TypeError):
        return str(n)

def generate_steps(min_val: int, max_val: int) -> list[int]:
    """
    Generate a human-friendly list of star amounts between min_val and max_val.
    Uses multipliers [1, 1.5, 2.5, 3.5, 5, 7.5] across successive powers of 10
    so the list scales naturally for any (min, max) range.
    """
    import math
    multipliers = [1, 1.5, 2.5, 3.5, 5, 7.5]
    exponent = int(math.floor(math.log10(min_val))) if min_val > 0 else 0
    magnitude = 10 ** exponent
    result = []
    while True:
        for m in multipliers:
            val = int(m * magnitude)
            if val > max_val:
                if not result or result[-1] < max_val:
                    result.append(max_val)
                return [x for x in result if x >= min_val]
            if val >= min_val:
                if not result or val > result[-1]:
                    result.append(val)
        magnitude *= 10

async def send_section(
    message: Message, 
    cleaner: MessageCleaner, 
    text: str, 
    reply_markup: ReplyKeyboardMarkup | InlineKeyboardMarkup | ReplyKeyboardRemove | None = None,
    parse_mode: str | None = None,
    keep_source_message: bool = True,
    section: str = "main",
    force_purge: bool = False,
    defer_purge: bool = False
):
    """
    Sends a new message.
    Smart Cleaning: Only purges history if the section changes (e.g. Orders -> FAQ).
    Uses Redis pipeline for maximum performance.
    """
    chat_id = message.chat.id
    
    # 1. Fetch current section and protected ID in one round-trip
    section_key = f"chat_history:{chat_id}:section"
    protected_key = f"chat_history:{chat_id}:protected"
    
    async with cleaner.redis.pipeline(transaction=False) as pipe:
        pipe.get(section_key)
        pipe.get(protected_key)
        results = await pipe.execute()
        
    current_section = results[0].decode('utf-8') if results[0] else None
    protected_id = int(results[1]) if results[1] else None
    
    # 2. Determine if we should purge
    should_purge = force_purge or (current_section != section)
    
    # 3. Send new message
    pm = parse_mode or "HTML"
    sent_msg = await message.answer(text, reply_markup=reply_markup, parse_mode=pm)
    
    # 4. Update state and track in one round-trip (fire and forget)
    async def update_state_and_track():
        try:
            async with cleaner.redis.pipeline(transaction=False) as pipe:
                # Track bot response
                history_key = f"chat_history:{chat_id}"
                pipe.rpush(history_key, sent_msg.message_id)
                pipe.expire(history_key, 86400)
                
                # Update current section
                if section:
                    pipe.set(section_key, section)
                
                # Update protected ID
                if should_purge:
                    if current_section != section:
                        if keep_source_message:
                            pipe.set(protected_key, message.message_id)
                        else:
                            pipe.delete(protected_key)
                
                await pipe.execute()
        except Exception:
            pass

    asyncio.create_task(update_state_and_track())
    
    # 5. Handle Purging (fire and forget) unless deferred
    if should_purge and not defer_purge:
        exclude = [sent_msg.message_id]
        if current_section != section:
            if keep_source_message:
                exclude.append(message.message_id)
        else:
            if protected_id:
                exclude.append(protected_id)
        
        asyncio.create_task(cleaner.purge(message.bot, chat_id, exclude_ids=exclude))
    
    return sent_msg

async def purge_after_batch(
    message: Message,
    cleaner: MessageCleaner,
    sent_msg_id: int,
    keep_source_message: bool = True,
    extra_exclude_ids: list[int] | None = None
):
    """
    Purge previously tracked history after sending additional messages in the same section change.
    Excludes:
      - The section header message (sent_msg_id)
      - The user's source message if keep_source_message is True
      - Any extra_exclude_ids (e.g., a paginated inline list you sent right after)
    """
    exclude = [sent_msg_id]
    if keep_source_message and message and message.message_id:
        exclude.append(message.message_id)
    if extra_exclude_ids:
        exclude.extend([mid for mid in extra_exclude_ids if mid])
    await cleaner.purge(message.bot, message.chat.id, exclude_ids=exclude)

async def send_transient(
    message: Message,
    cleaner: MessageCleaner,
    text: str,
    reply_markup: ReplyKeyboardMarkup | InlineKeyboardMarkup | ReplyKeyboardRemove | None = None,
    parse_mode: str | None = None
):
    pm = parse_mode or "HTML"
    sent = await message.answer(text, reply_markup=reply_markup, parse_mode=pm)
    try:
        await cleaner.add(message.chat.id, sent.message_id)
    except Exception:
        pass
    return sent
