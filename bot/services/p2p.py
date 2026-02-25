import logging
import re
import asyncio
from typing import Optional
from aiogram import Bot
from bot.config import config
from sqlalchemy.ext.asyncio import AsyncSession
from bot.database.core import async_session_factory
from bot.database.models import PaymentReservation, Order, User
from sqlalchemy import select, update
from bot.services.queue import enqueue_order
from bot.locales.texts import get_text
from bot.services.admin import notify_admins

logger = logging.getLogger(__name__)

try:
    from pyrogram import Client, filters
    from pyrogram.types import Message as PyroMessage
except Exception as e:  # pragma: no cover
    logger.exception(f"Pyrogram import failed: {e}")
    Client = None  # type: ignore
    filters = None  # type: ignore
    PyroMessage = None  # type: ignore
    StringSession = None  # type: ignore

HUMO_BOT_USERNAME = "HUMOcardbot"

import random
from datetime import datetime, timedelta
from sqlalchemy import and_, func
from datetime import time as dtime
from bot.services.config_store import get_config_value, set_config_value
from typing import Dict, Any

# Global holder for the running listener and temporary auth sessions
HUMO_LISTENER: "HumoListener | None" = None
TEMP_AUTH: Dict[str, Dict[str, Any]] = {}

def set_humo_listener(instance: "HumoListener"):
    global HUMO_LISTENER
    HUMO_LISTENER = instance

def get_humo_listener() -> "HumoListener | None":
    return HUMO_LISTENER

async def reserve_unique_amount(order_id: int, base_amount_uzs: int) -> int:
    async with async_session_factory() as session:
        # Find all currently reserved offsets for this base
        res = await session.execute(
            select(PaymentReservation.assigned_amount_uzs).where(
                and_(
                    PaymentReservation.base_amount_uzs == base_amount_uzs,
                    PaymentReservation.status == "reserved",
                )
            )
        )
        reserved = [row[0] for row in res.fetchall()]
        used_offsets = {amt - base_amount_uzs for amt in reserved if amt > base_amount_uzs}
        # Build a dynamic pool of candidate offsets and shuffle for stealth
        N = max(10, len(used_offsets) + 10)
        pool = [k for k in range(1, N + 1) if k not in used_offsets]
        random.shuffle(pool)
        for k in pool:
            candidate = base_amount_uzs + k
            pr = PaymentReservation(
                order_id=order_id,
                base_amount_uzs=base_amount_uzs,
                assigned_amount_uzs=candidate,
                status="reserved",
            )
            session.add(pr)
            try:
                await session.commit()
                return candidate
            except Exception:
                await session.rollback()
                continue
        # If all candidates raced out, append the next available offset
        k = (max(used_offsets) + 1) if used_offsets else 1
        while True:
            candidate = base_amount_uzs + k
            pr = PaymentReservation(
                order_id=order_id,
                base_amount_uzs=base_amount_uzs,
                assigned_amount_uzs=candidate,
                status="reserved",
            )
            session.add(pr)
            try:
                await session.commit()
                return candidate
            except Exception:
                await session.rollback()
                k += 1

class HumoListener:
    def __init__(self, bot: Bot, redis_client):
        self.bot = bot
        self.redis = redis_client
        self._app: Optional["Client"] = None
        self._started = False

    async def start(self):
        if self._started:
            return
        if Client is None:
            logger.warning("Pyrogram not installed; HUMO listener disabled")
            return
        last4 = await get_config_value("HUMO_CARD_LAST_DIGITS")
        if not last4:
            number = await get_config_value("HUMO_CARD_NUMBER")
            if number:
                import re
                digits = re.sub(r"\D", "", str(number))
                if len(digits) >= 4:
                    last4 = digits[-4:]
        if not (config.HUMO_API_ID and config.HUMO_API_HASH and last4):
            logger.warning("HUMO credentials not configured; listener disabled")
            return
        session_string = await get_config_value("HUMO_SESSION_STRING")
        if not session_string:
            logger.warning("No HUMO session string in DB; listener not started")
            await notify_admins(self.bot, "admin.userbot_unauthorized")
            return
        try:
            self._app = Client(
                name="humo_listener",
                api_id=int(config.HUMO_API_ID),
                api_hash=str(config.HUMO_API_HASH),
                workdir="/app/.humo_session",
                session_string=session_string,
                sleep_threshold=60,
                max_concurrent_transmissions=3
            )
            self._app.add_handler(self._app.on_message(filters.chat(HUMO_BOT_USERNAME))(self._on_humo_message))  # type: ignore
            await self._app.start()
            
            # Populate peer cache more aggressively to avoid "Peer id invalid" errors on unrelated updates
            try:
                # We fetch many dialogs to ensure all chats the userbot is in are cached
                async for _ in self._app.get_dialogs(limit=200):  # type: ignore
                    pass
                # Specifically cache the Humo bot
                await self._app.resolve_peer(HUMO_BOT_USERNAME)  # type: ignore
            except Exception as w:
                logger.warning(f"HUMO listener peer cache warm-up warning: {w}")
            self._started = True
            logger.info("HUMO listener started")
        except Exception as e:
            logger.exception(f"Failed to start HUMO listener: {e}")
            msg_key = "admin.userbot_logged_out"
            try:
                from pyrogram.errors import AuthKeyDuplicated as _AuthKeyDuplicated  # type: ignore
            except Exception:
                _AuthKeyDuplicated = None  # type: ignore
            if (_AuthKeyDuplicated and isinstance(e, _AuthKeyDuplicated)) or ("AUTH_KEY_DUPLICATED" in str(e)):
                msg_key = "admin.userbot_auth_key_duplicated"
            await notify_admins(self.bot, msg_key)

    async def stop(self):
        if self._app and self._started:
            await self._app.stop()
            self._started = False
            logger.info("HUMO listener stopped")

    async def _notify_admins(self, text: str):
        try:
            for admin_id in config.ADMIN_IDS:
                try:
                    await self.bot.send_message(admin_id, text)
                except Exception as e:
                    logger.exception(f"Failed to notify admin {admin_id}: {e}")
        except Exception as e:
            logger.exception(f"_notify_admins broadcast failure: {e}")

    async def authorize_new_session(self, phone_number: str) -> str:
        if Client is None:
            raise RuntimeError("error.pyrogram_not_installed")
        temp_app = Client(
            ":memory:",
            api_id=int(config.HUMO_API_ID),
            api_hash=str(config.HUMO_API_HASH)
        )
        await temp_app.connect()
        sent_code = await temp_app.send_code(phone_number)
        TEMP_AUTH[phone_number] = {
            "app": temp_app,
            "code_hash": sent_code.phone_code_hash,
            "stage": "code_sent"
        }
        return phone_number

    async def complete_auth_code(self, phone_number: str, user_code: str) -> str:
        if phone_number not in TEMP_AUTH:
            raise RuntimeError("error.no_pending_auth")
        temp_app: "Client" = TEMP_AUTH[phone_number]["app"]
        code_hash: str = TEMP_AUTH[phone_number]["code_hash"]
        try:
            await temp_app.sign_in(phone_number, code_hash, user_code)
        except Exception as e:
            # Detect 2FA requirement
            if "SESSION_PASSWORD_NEEDED" in str(e) or "password is required" in str(e):
                TEMP_AUTH[phone_number]["stage"] = "password_needed"
                return "PASSWORD_REQUIRED"
            raise
        # Signed in without password
        new_session = await temp_app.export_session_string()
        await set_config_value("HUMO_SESSION_STRING", new_session)
        await temp_app.disconnect()
        TEMP_AUTH.pop(phone_number, None)
        await self.stop()
        await self.start()
        return new_session

    async def complete_auth_password(self, phone_number: str, password: str) -> str:
        if phone_number not in TEMP_AUTH:
            raise RuntimeError("error.no_pending_auth")
        temp_app: "Client" = TEMP_AUTH[phone_number]["app"]
        try:
            # Pyrogram v2 method to pass 2FA password
            await temp_app.check_password(password)
            new_session = await temp_app.export_session_string()
            await set_config_value("HUMO_SESSION_STRING", new_session)
            await temp_app.disconnect()
            TEMP_AUTH.pop(phone_number, None)
            await self.stop()
            await self.start()
            return new_session
        except Exception:
            await temp_app.disconnect()
            TEMP_AUTH.pop(phone_number, None)
            raise
    async def _on_humo_message(self, client: "Client", message: "PyroMessage"):
        try:
            text = message.text or ""
            if not text:
                return
            if "Пополнение" not in text and "➕" not in text:
                return
            last = (await get_config_value("HUMO_CARD_LAST_DIGITS")) or ""
            if not last:
                number = await get_config_value("HUMO_CARD_NUMBER")
                if number:
                    digits = re.sub(r"\D", "", str(number))
                    if len(digits) >= 4:
                        last = digits[-4:]
            last = str(last).strip()
            if not last or f"*{last}" not in text:
                return
            m = re.search(r"(?:➕|Пополнение)\s*([0-9\.\s]+),00\s*UZS", text)
            if not m:
                m = re.search(r"([0-9\.\s]+),00\s*UZS", text)
            if m:
                amount_str = m.group(1).replace(".", "").replace(" ", "").strip()
                amount = int(amount_str)
                logger.info(f"✅ The amount was successfully distributed: {amount} UZS")
                await self._confirm_payment(amount)
        except Exception as e:
            logger.exception(f"HUMO listener parse error: {e}")

    async def _confirm_payment(self, amount_uzs: int):
        async with async_session_factory() as session:
            res = await session.execute(
                select(PaymentReservation).where(
                    PaymentReservation.assigned_amount_uzs == amount_uzs,
                    PaymentReservation.status == "reserved",
                ).order_by(PaymentReservation.created_at.asc())
            )
            pr = res.scalars().first()
            if not pr:
                # Try to detect lost payments against cancelled orders
                alt_res = await session.execute(
                    select(PaymentReservation, Order).join(Order, PaymentReservation.order_id == Order.id).where(
                        PaymentReservation.assigned_amount_uzs == amount_uzs
                    ).order_by(PaymentReservation.created_at.desc())
                )
                row = alt_res.first()
                if row:
                    alt_pr, alt_order = row
                    if alt_order and alt_order.status == "cancelled":
                        try:
                            amt_str = f"{amount_uzs:,}"
                            await notify_admins(self.bot, "admin.payment_cancelled_order", amount=amt_str, id=alt_order.id)
                        except Exception as e:
                            logger.exception(f"Failed to notify admins about cancelled order payment: {e}")
                    else:
                        try:
                            amt_str = f"{amount_uzs:,}"
                            await notify_admins(self.bot, "admin.payment_no_order", amount=amt_str)
                        except Exception as e:
                            logger.exception(f"Failed to notify admins about unmatched payment: {e}")
                else:
                    try:
                        amt_str = f"{amount_uzs:,}"
                        await notify_admins(self.bot, "admin.payment_no_order", amount=amt_str)
                    except Exception as e:
                        logger.exception(f"Failed to notify admins about unmatched payment (no reservation): {e}")
                logger.warning(f"No reservation found for amount {amount_uzs}")
                return
            order = await session.get(Order, pr.order_id)
            if not order:
                logger.warning(f"No order for reservation {pr.id}")
                return
            # If artificial technical work is enabled, do not accept payment into the system
            try:
                tw = await get_config_value("TECHNICAL_WORK_ENABLED", session=session)
                tech_block = str(tw).strip().lower() in ("1", "true", "yes", "on") if tw is not None else False
            except Exception:
                tech_block = False
            if tech_block:
                try:
                    amt_str = f"{amount_uzs:,}"
                    await notify_admins(self.bot, "admin.payment_tech_work", amount=amt_str, id=order.id)
                except Exception as e:
                    logger.exception(f"Failed to notify admins about payment during tech work: {e}")
                try:
                    user = await session.get(User, order.user_id)
                    if user:
                        u_lang = user.language_code or "en"
                        await self.bot.send_message(
                            chat_id=user.id,
                            text=get_text(u_lang, "p2p.tech_work_user", amount=amount_uzs, order_id=order.id),
                            parse_mode="HTML"
                        )
                except Exception as e:
                    logger.exception(f"Failed to notify user {order.user_id} about payment during tech work: {e}")
                return
            order.status = "paid"
            pr.status = "confirmed"
            pr.confirmed_at = datetime.utcnow()
            await session.commit()
            try:
                await enqueue_order(self.redis, order.id)
            except Exception as e:
                logger.error(f"Failed to enqueue order {order.id}: {e}")
            # Notify user
            try:
                user = await session.get(User, order.user_id)
                if user:
                    u_lang = user.language_code or "en"
                    await self.bot.send_message(
                        chat_id=user.id,
                        text=get_text(u_lang, "p2p.payment_received", amount=amount_uzs, id=order.id),
                        parse_mode="HTML"
                    )
            except Exception as e:
                logger.error(f"Failed to notify user for order {order.id}: {e}")

async def expire_old_reservations():
    ttl_str = await get_config_value("P2P_TTL_SECONDS")
    ttl = int(ttl_str) if ttl_str and ttl_str.isdigit() else int(config.P2P_TTL_SECONDS)
    cutoff = datetime.utcnow() - timedelta(seconds=ttl)
    async with async_session_factory() as session:
        res = await session.execute(
            select(PaymentReservation).where(
                and_(PaymentReservation.status == "reserved", PaymentReservation.created_at < cutoff)
            )
        )
        rows = res.scalars().all()
        if not rows:
            return 0
        for pr in rows:
            pr.status = "expired"
        await session.commit()
        logger.info(f"Expired {len(rows)} old reservations")
        return len(rows)

def _parse_bool(s: str) -> bool:
    return str(s).strip().lower() in ("1", "true", "yes", "on")

async def is_night_silence_now(session: AsyncSession | None = None) -> bool:
    try:
        from bot.services.config_store import get_config_value
        en = await get_config_value("P2P_NIGHT_SILENCE_ENABLED", session=session)
        if en is None:
            if not bool(config.P2P_NIGHT_SILENCE_ENABLED):
                return False
        elif not _parse_bool(en):
            return False
        start_s = (await get_config_value("P2P_NIGHT_SILENCE_FROM", session=session)) or str(config.P2P_NIGHT_SILENCE_FROM)
        end_s = (await get_config_value("P2P_NIGHT_SILENCE_TO", session=session)) or str(config.P2P_NIGHT_SILENCE_TO)
        sh, sm = [int(x) for x in start_s.split(":")]
        eh, em = [int(x) for x in end_s.split(":")]
        start_t = dtime(sh, sm)
        end_t = dtime(eh, em)
        now_t = datetime.now().time()
        if start_t <= end_t:
            return start_t <= now_t < end_t
        else:
            return now_t >= start_t or now_t < end_t
    except Exception:
        return False
