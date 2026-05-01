import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramNetworkError, TelegramServerError
from apps.bot.handlers.admin.orders.cancel import router as admin_orders_cancel_router
from apps.bot.handlers.admin.orders.process import router as admin_orders_process_router
from apps.bot.handlers.admin.orders.retry import router as admin_orders_retry_router
from apps.bot.handlers.admin.system.commands_list import (
    router as admin_system_commands_router,
)
from apps.bot.handlers.admin.system.health import router as admin_system_health_router
from apps.bot.handlers.admin.system.metrics import router as admin_system_metrics_router
from apps.bot.handlers.admin.system.vault import router as admin_system_vault_router
from apps.bot.handlers.admin.wallet.balance import router as admin_wallet_balance_router
from apps.bot.handlers.client.base.start import router as client_base_start_router
from apps.bot.middleware import LanguageMiddleware
from apps.bot.notifications import get_notification_manager
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils.autoreload import run_with_reloader

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Starting Telegram bot with auto-recovery"

    def handle(self, *args, **options):
        if getattr(settings, "DEBUG", False):
            run_with_reloader(self.run)
        else:
            try:
                asyncio.run(self.start_bot())
            except KeyboardInterrupt:
                self.stdout.write(self.style.WARNING("\n[!] Bot stopped by user"))

    def run(self):
        try:
            asyncio.run(self.start_bot())
        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING("\n[!] Bot stopped by user"))

    async def start_bot(self):
        proxy_url = getattr(settings, "FRAGMENT_PROXY", None)
        session = AiohttpSession(proxy=proxy_url) if proxy_url else None

        bot = Bot(token=settings.BOT_TOKEN, session=session)

        try:
            # Inject bot instance into notification manager
            notification_manager = get_notification_manager(bot=bot)

            dp = Dispatcher()
            dp.message.middleware(LanguageMiddleware())
            dp.callback_query.middleware(LanguageMiddleware())

            dp.include_router(admin_wallet_balance_router)
            dp.include_router(admin_orders_process_router)
            dp.include_router(admin_orders_retry_router)
            dp.include_router(admin_orders_cancel_router)
            dp.include_router(admin_system_health_router)
            dp.include_router(admin_system_vault_router)
            dp.include_router(admin_system_metrics_router)
            dp.include_router(admin_system_commands_router)
            dp.include_router(client_base_start_router)

            self.stdout.write(
                self.style.SUCCESS("--- Bot is starting infrastructure ---")
            )

            if proxy_url:
                self.stdout.write(f"Using proxy: {proxy_url}")

            retry_delay = 5
            import aiohttp

            while True:
                try:
                    # Try to establish identity first
                    me = await bot.get_me()
                    # Save bot username to constance if it changed or is not set
                    if me.username:
                        import json

                        from constance.models import Constance
                        
                        def update_bot_username():
                            Constance.objects.update_or_create(
                                key="TG_BOT_USERNAME",
                                defaults={"value": json.dumps(me.username)}
                            )
                        
                        await asyncio.to_thread(update_bot_username)
                        logger.info(f"Telegram bot username set to: {me.username}")
                    else:
                        logger.warning("Telegram bot username is empty")

                    await bot.delete_webhook(drop_pending_updates=True)

                    from aiogram.types import BotCommand
                    from aiogram.types.bot_command_scope_default import (
                        BotCommandScopeDefault,
                    )

                    # Default (fallback)
                    await bot.set_my_commands(
                        [BotCommand(command="start", description="Hello")],
                        scope=BotCommandScopeDefault(),
                    )

                    # Language-specific Overrides
                    await bot.set_my_commands(
                        [BotCommand(command="start", description="Hello")],
                        scope=BotCommandScopeDefault(),
                        language_code="en",
                    )

                    await bot.set_my_commands(
                        [BotCommand(command="start", description="Привет")],
                        scope=BotCommandScopeDefault(),
                        language_code="ru",
                    )

                    await bot.set_my_commands(
                        [BotCommand(command="start", description="Salom")],
                        scope=BotCommandScopeDefault(),
                        language_code="uz",
                    )

                    logger.info("Connection established. Polling started...")
                    await dp.start_polling(bot, handle_signals=False)
                except (
                    TelegramNetworkError,
                    TelegramServerError,
                    aiohttp.ClientError,
                ) as e:
                    self.stdout.write(
                        self.style.WARNING(
                            f"Connection failed: {e}. Retrying in {retry_delay}s..."
                        )
                    )
                    if not proxy_url:
                        self.stdout.write(
                            self.style.NOTICE(
                                "TIP: No FRAGMENT_PROXY is configured. Check your network!"
                            )
                        )
                    await asyncio.sleep(retry_delay)
                except Exception:
                    logger.exception("Critical bot polling error; restarting")
                    await asyncio.sleep(10)
        finally:
            await bot.session.close()
            logger.info("Bot session closed")
