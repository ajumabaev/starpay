from django.core.management.base import BaseCommand
from apps.automation.rate_limiter import TelegramRateLimiter
import logging

logger = logging.getLogger(__name__)

class Command(BaseCommand):
    help = 'Telegram Rate Limiter status and control'

    def add_arguments(self, parser):
        parser.add_argument('--clear', action='store_true', help='Clear all rate limits')
        parser.add_argument('--status', action='store_true', help='Show current rate limit status')
        parser.add_argument('--account_id', type=int, help='Specific account to clear limits for')

    def handle(self, *args, **options):
        if options['clear']:
            account_id = options.get('account_id')
            if account_id:
                TelegramRateLimiter.clear_account_limits(account_id)
                self.stdout.write(self.style.SUCCESS(f'Rate limits cleared for account {account_id}.'))
            else:
                # Basic clear for global if implemented, or just a placeholder
                self.stdout.write(self.style.WARNING('Global clear not implemented. use --account_id'))
        
        if options['status']:
            stats = TelegramRateLimiter.get_stats()
            self.stdout.write(self.style.SUCCESS('--- Rate Limit Stats ---'))
            for key, value in stats.items():
                self.stdout.write(f'{key}: {value}')
