from telethon.errors import FloodWaitError
from .rate_limiter import TelegramRateLimiter
from django.utils.translation import gettext_lazy as _
import logging
import time

logger = logging.getLogger(__name__)


def check_all_sessions():
    """
    Periodic task to check all Telegram sessions every 15 minutes.
    Updates is_authorized status and caches results with rate limiting.
    """
    from .models import TelegramAccount
    
    try:
        all_accounts = TelegramAccount.objects.filter(is_authorized=True, is_active=True)
        
        if not all_accounts.exists():
            logger.info("No active authorized accounts to check")
            stats = TelegramRateLimiter.get_stats()
            return {
                'status': 'completed',
                'total': 0,
                'valid': 0,
                'invalid': 0,
                'errors': 0,
                'flood_wait': 0,
                'rate_stats': stats,
            }
        
        results = {
            'total': all_accounts.count(),
            'valid': 0,
            'invalid': 0,
            'errors': 0,
            'flood_wait': 0,
        }
        
        for account in all_accounts:
            try:
                # Check global rate limit
                is_limited, min_req, hour_req = TelegramRateLimiter.check_global_limit()
                if is_limited:
                    logger.warning("Global rate limit hit — skipping remaining session checks, will retry next run")
                    break
                
                # Force fresh validation (bypass cache), which will then cache result for 15 min
                is_valid = account.check_session(use_cache=False)
                
                if is_valid:
                    results['valid'] += 1
                    logger.info("Session check passed")
                else:
                    results['invalid'] += 1
                    logger.warning("Session invalid")
                    
            except FloodWaitError as e:
                # Telegram rate limit - log and continue (task will retry on next scheduled run)
                wait_seconds = e.seconds
                logger.warning("Flood wait during session check; will retry on next scheduled run")
                results['flood_wait'] += 1
                
            except Exception as e:
                results['errors'] += 1
                logger.exception("Error checking session")
        
        # Get rate limit statistics
        stats = TelegramRateLimiter.get_stats()
        logger.info(f"Session check completed: {results['valid']} valid, {results['invalid']} invalid, "
                   f"{results['errors']} errors. Rate limit: {stats['requests_minute']}/{stats['limit_minute']} "
                   f"req/min ({stats['minute_percentage']:.1f}%)")
        
        return {
            'status': 'completed',
            **results,
            'rate_stats': stats,
        }
        
    except FloodWaitError as e:
        # If FloodWaitError occurs outside loop, log and return (will retry on next scheduled run)
        wait_seconds = e.seconds
        logger.warning(f"FloodWaitError in task initialization. Will retry on next scheduled run after {wait_seconds}s")
        return {
            'status': 'error',
            'error': str(e),
        }
        
    except Exception as e:
        logger.exception("Fatal error in check_all_sessions task")
        return {
            'status': 'error',
            'error': str(e),
        }

def rotate_sessions():
    """
    Periodic task to rotate Telegram sessions every 2 hours.
    Validates active sessions with rate limiting and recreates session files if needed.
    """
    from .models import TelegramAccount
    from telethon import TelegramClient
    from asgiref.sync import async_to_sync
    import os
    
    try:
        all_accounts = TelegramAccount.objects.filter(is_authorized=True, is_active=True)
        
        if not all_accounts.exists():
            logger.info("No active authorized accounts to rotate")
            stats = TelegramRateLimiter.get_stats()
            return {
                'status': 'completed',
                'total': 0,
                'rotated': 0,
                'failed': 0,
                'errors': 0,
                'rate_stats': stats,
            }
        
        results = {
            'total': all_accounts.count(),
            'rotated': 0,
            'failed': 0,
            'errors': 0,
        }
        
        for account in all_accounts:
            try:
                # Check global rate limit
                is_limited, min_req, hour_req = TelegramRateLimiter.check_global_limit()
                if is_limited:
                    logger.warning("Global rate limit hit — skipping remaining session rotations, will retry next run")
                    break
                
                if not account.session_file_path:
                    logger.warning("No session file available; skipping rotation")
                    results['failed'] += 1
                    continue
                
                from apps.automation.telegram.singleton import get_client
                
                async def rotate():
                    from apps.automation.telegram.singleton import get_account_locks
                    _, lock = get_account_locks(account.pk)
                    
                    try:
                        async with lock:
                            # Apply rate limiting
                            await TelegramRateLimiter.async_check_and_wait(account.pk, 'connect')
                            client = await get_client(account.id, account.session_file_path, account.api_id, account.api_hash)
                            TelegramRateLimiter.record_request()
                            
                            # Get current user to validate session
                            me = await client.get_me()
                            TelegramRateLimiter.record_request()
                            
                            if me is None:
                                logger.warning("Session validation failed during rotation")
                                return False
                            
                            logger.info("Session validated during rotation")
                            return True
                    except Exception:
                        logger.exception("Error during session rotation")
                        return False
                
                from .telegram.runner import run_coro_on_shared_loop
                is_valid = run_coro_on_shared_loop(rotate())
                
                if is_valid:
                    results['rotated'] += 1
                    # Clear cache to force fresh check on next validation
                    account.clear_session_cache()
                    logger.info("Session rotated and cache cleared")
                else:
                    results['failed'] += 1
                    account.is_authorized = False
                    account.save(update_fields=['is_authorized'])
                    logger.warning("Session rotation failed; account marked unauthorized")
                    
            except FloodWaitError as e:
                wait_seconds = e.seconds
                logger.warning("Flood wait during session rotation; will retry on next scheduled run")
                results['errors'] += 1
                
            except Exception:
                results['errors'] += 1
                logger.exception("Error rotating session")
        
        # Get rate limit statistics
        stats = TelegramRateLimiter.get_stats()
        logger.info(f"Session rotation completed: {results['rotated']} rotated, {results['failed']} failed, "
                   f"{results['errors']} errors. Rate limit: {stats['requests_minute']}/{stats['limit_minute']} "
                   f"req/min ({stats['minute_percentage']:.1f}%)")
        
        return {
            'status': 'completed',
            **results,
            'rate_stats': stats,
        }
        
    except FloodWaitError as e:
        wait_seconds = e.seconds
        logger.warning(f"FloodWaitError during session rotation initialization. Will retry on next scheduled run after {wait_seconds}s")
        return {
            'status': 'error',
            'error': str(e),
        }
        
    except Exception as e:
        logger.exception("Fatal error in rotate_sessions task")
        return {
            'status': 'error',
            'error': str(e),
        }
