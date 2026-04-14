from django.core.management.base import BaseCommand
from apps.automation.models import TelegramAccount
from apps.automation.telegram.client import start_monitoring_for_account
import logging
import signal
import atexit
import os
import time

logger = logging.getLogger(__name__)

class Command(BaseCommand):
    help = 'Run the Telegram payment monitoring client'

    def add_arguments(self, parser):
        parser.add_argument('--account_id', type=int, help='Specific account ID to use for monitoring')
        parser.add_argument('--force', action='store_true', help='Force start even if lock exists')

    def handle(self, *args, **options):
        account_id = options.get('account_id')
        
        if not account_id:
            # Find the first active monitor account (with retries for race conditions)
            account = None
            for attempt in range(5):
                account = TelegramAccount.objects.filter(
                    can_monitor_payments=True,
                    is_authorized=True,
                    is_active=True
                ).first()
                if account:
                    break
                logger.info(f"No monitor account found (attempt {attempt+1}/5). Waiting...")
                time.sleep(2)
            
            if not account:
                self.stdout.write(self.style.ERROR('No active authorized monitor account found after 5 attempts.'))
                return
            
            account_id = account.pk
            logger.info("Auto-selected monitoring account")
            
        logger.info("Starting monitoring")
        
        # Register graceful shutdown handler
        def cleanup():
            """Clean up lock file on shutdown."""
            from django.conf import settings
            lock_file = os.path.join(settings.BASE_DIR, 'sessions', 'monitor.lock')
            try:
                if os.path.exists(lock_file):
                    os.remove(lock_file)
                    logger.info("Cleaned up lock file on graceful shutdown")
            except Exception:
                logger.exception("Error cleaning up lock file")
        
        atexit.register(cleanup)
        
        def signal_handler(signum, frame):
            """Handle shutdown signals gracefully."""
            logger.info("Received monitoring shutdown signal")
            cleanup()
            raise SystemExit(0)
        
        signal.signal(signal.SIGTERM, signal_handler)
        signal.signal(signal.SIGINT, signal_handler)
        
        try:
            start_monitoring_for_account(account_id)
            logger.info("Monitoring session finished normally.")
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'Failed to start monitoring: {e}'))
            logger.exception("Failed to start monitoring command")
        finally:
            cleanup()
            logger.info("Monitor command process exited.")
