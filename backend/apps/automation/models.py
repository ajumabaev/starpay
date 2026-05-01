from django.db import models
from django.utils.translation import gettext_lazy as _
from django.core.cache import cache
from django.utils import timezone
from datetime import timedelta
from .validators import phone_regex
from .rate_limiter import TelegramRateLimiter
from constance import config
from asgiref.sync import async_to_sync
import logging
import os
import time
import hashlib
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from django.db import transaction
from core.models import EncryptedCharField, EncryptedJSONField

logger = logging.getLogger(__name__)


class TelegramAccount(models.Model):
    phone = EncryptedCharField(validators=[phone_regex], max_length=255, blank=True, null=True, verbose_name=_("Phone number"))
    phone_hash = models.CharField(max_length=64, unique=True, editable=False, blank=True, null=True, verbose_name=_("Phone Hash"))
    
    api_id = EncryptedCharField(max_length=255, verbose_name=_("API ID"))
    api_hash = EncryptedCharField(max_length=255, verbose_name=_("API Hash"))
    
    session_file_path = models.CharField(max_length=255, blank=True, verbose_name=_("Session File Path"))
    
    can_buy_fragment = models.BooleanField(default=False, verbose_name=_("Fragment access"))
    can_monitor_payments = models.BooleanField(default=False, verbose_name=_("Monitor payments"))

    is_authorized = models.BooleanField(default=False, verbose_name=_("Authorized"))
    is_active = models.BooleanField(default=False, verbose_name=_("Active"))
    
    # When True the system will never automatically enable is_active.
    # Set by the admin override logic; cleared when admin explicitly enables.
    admin_disabled = models.BooleanField(default=False, verbose_name=_("Admin Disabled"))
    
    last_used = models.DateTimeField(auto_now=True, verbose_name=_("Last used"))

    class Meta:
        db_table = 'telegram_accounts'
        verbose_name = _("Telegram Account")
        verbose_name_plural = _("Telegram Accounts")

    def _get_cache_key(self):
        """Get cache key for session check"""
        return f"session_check_{self.pk}"
    
    def get_cached_session_status(self):
        """
        Get session status from cache if available (15-minute timeout).
        Returns cached value or None if not cached.
        """
        return cache.get(self._get_cache_key())
    
    def set_cached_session_status(self, is_valid):
        """
        Cache session status for 15 minutes.
        Returns the status that was cached.
        """
        cache.set(self._get_cache_key(), is_valid, config.SESSION_CHECK_CACHE_TIMEOUT)
        return is_valid

    def check_session(self, use_cache=True):
        """
        Check if Telegram session is valid with rate limiting.
        
        Args:
            use_cache: If True, use cached result if available (15-minute timeout).
                      If False, validate directly with Telegram.
        
        Returns:
            bool: True if session is valid, False otherwise
        """
        # Try cache first if enabled
        if use_cache:
            cached_status = self.get_cached_session_status()
            if cached_status is not None:
                logger.info("Session check: using cached status")
                return cached_status
        
        if not self.session_file_path:
            logger.warning("Session check failed: missing session file path")
            self.set_cached_session_status(False)
            return False
        
        # Apply rate limiting - wait if necessary
        TelegramRateLimiter.check_and_wait(self.pk, 'get_me')
        
        # Ensure directory exists
        session_dir = os.path.dirname(self.session_file_path)
        if session_dir:
            os.makedirs(session_dir, exist_ok=True)
        
        from apps.automation.telegram.singleton import get_client
        
        try:
            async def validate():
                try:
                    from apps.automation.telegram.singleton import get_account_locks
                    _, lock = get_account_locks(self.id)
                    
                    async with lock:
                        # Apply connection rate limit
                        await TelegramRateLimiter.async_check_and_wait(self.pk, 'connect')
                        client = await get_client(self.id, self.session_file_path, self.api_id, self.api_hash)
                        # Record this API request
                        TelegramRateLimiter.record_request()
                        
                        me = await client.get_me()
                        # Record this API request
                        TelegramRateLimiter.record_request()
                        
                        return me is not None
                except Exception:
                    logger.exception("Failed inside validate()")
                    return False
            
            from .telegram.runner import run_coro_on_shared_loop
            is_valid = run_coro_on_shared_loop(validate())
            logger.info("Session check completed")
            
            # Update is_authorized if status changed
            if self.is_authorized != is_valid:
                self.is_authorized = is_valid
                self.save(update_fields=['is_authorized'])
            
            # Cache the result for 15 minutes
            self.set_cached_session_status(is_valid)
            
            return is_valid
        except Exception as e:
            logger.exception("Session check failed")
            self.is_authorized = False
            self.save(update_fields=['is_authorized'])
            
            # Cache the failed status for 15 minutes
            self.set_cached_session_status(False)
            
            return False
    
    def clear_session_cache(self):
        """Clear cached session status (useful after reauth)"""
        cache.delete(self._get_cache_key())
        logger.info("Session cache cleared")
            
    def has_all_credentials(self) -> bool:
        """True only when the account is actually usable."""
        return bool(self.is_authorized)

    def save(self, *args, **kwargs):
        # ── Phone hash ────────────────────────────────────────────────────
        if self.phone:
            normalized = str(self.phone).strip()
            self.phone_hash = hashlib.sha256(normalized.encode('utf-8')).hexdigest()
        else:
            self.phone_hash = None

        # ── Auto-manage is_active ─────────────────────────────────────────
        # update_fields hint: only touch is_active when the caller explicitly
        # updates is_authorized or is_active itself (avoids recursion).
        update_fields = kwargs.get('update_fields')
        affects_active = update_fields is None or (
            'is_authorized' in (update_fields or []) or
            'is_active'     in (update_fields or [])
        )
        if affects_active:
            if not self.is_authorized:
                # Always deactivate when session is invalid.
                self.is_active = False
            elif not self.admin_disabled:
                # Auto-enable only when admin hasn't manually disabled.
                self.is_active = True
            # else: admin_disabled=True and is_authorized=True → keep whatever
            # the admin set (could be True if they re-enabled it manually).

        super().save(*args, **kwargs)

    def __str__(self):
        if not self.phone:
            return _('Telegram Account')
        value = str(self.phone)
        if "🔒" in value:
            return value
        if len(value) <= 4:
            return '****'
        return value[:3] + '****' + value[-4:]
    
class FragmentAccount(models.Model):
    telegram_account = models.OneToOneField(
        TelegramAccount, on_delete=models.CASCADE,
        related_name='fragment_account', verbose_name=_("Telegram Account")
    )

    stel_token     = EncryptedCharField(max_length=255, blank=True, null=True, verbose_name=_("Token"))
    stel_ssid      = EncryptedCharField(max_length=255, blank=True, null=True, verbose_name=_("SSID"))
    stel_dt        = EncryptedCharField(max_length=255, blank=True, null=True, verbose_name=_("DT"))
    stel_ton_token = EncryptedCharField(max_length=1024, blank=True, null=True, verbose_name=_("Ton Token"))
    hash           = EncryptedCharField(max_length=255, blank=True, null=True, verbose_name=_("Hash"))

    browser_state = EncryptedJSONField(blank=True, null=True, verbose_name=_("Browser State"))

    connect_link = models.CharField(max_length=500, blank=True, verbose_name=_("TON Connect Link"))
    qr_code      = models.TextField(blank=True, verbose_name=_("QR Code Data"))

    is_authorized = models.BooleanField(default=False, verbose_name=_("Authorized"))
    is_active     = models.BooleanField(default=False, verbose_name=_("Active"))

    # When True the system will never automatically enable is_active.
    # Cleared when admin explicitly enables; set when admin explicitly disables.
    admin_disabled = models.BooleanField(default=False, verbose_name=_("Admin Disabled"))

    # Timestamps
    last_used    = models.DateTimeField(auto_now=True, verbose_name=_("Last used"))
    last_auth_at = models.DateTimeField(null=True, blank=True, verbose_name=_("Last Auth"))
    expires_at   = models.DateTimeField(null=True, blank=True, verbose_name=_("Expires At"))

    class Meta:
        db_table = 'fragment_accounts'
        verbose_name = _("Fragment Account")
        verbose_name_plural = _("Fragment Accounts")

    def has_all_credentials(self) -> bool:
        """All five required credentials are present."""
        return all([
            self.stel_token,
            self.stel_ssid,
            self.stel_dt,
            self.stel_ton_token,
            self.hash,
        ])

    def is_expired(self):
        """Check if Fragment session is expired"""
        if not self.expires_at:
            return True
        return timezone.now() > self.expires_at

    def save(self, *args, **kwargs):
        # ── Auto-manage is_active ─────────────────────────────────────────
        update_fields = kwargs.get('update_fields')
        credential_fields = {'stel_token', 'stel_ssid', 'stel_dt', 'stel_ton_token', 'hash', 'is_active'}
        affects_active = update_fields is None or bool(
            credential_fields & set(update_fields or [])
        )
        if affects_active:
            if not self.has_all_credentials():
                # Always deactivate when any credential is missing.
                self.is_active = False
            elif not self.admin_disabled:
                # All creds present and admin hasn't locked it off → enable.
                self.is_active = True
            # else: admin_disabled=True and all creds present →
            # keep whatever admin last set.

        # ── Auto-clear temporary connect data ─────────────────────────────
        if self.stel_ton_token:
            self.connect_link = ''
            self.qr_code = ''
            # Ensure they actually get saved if update_fields was provided
            if update_fields is not None:
                new_update_fields = set(update_fields)
                new_update_fields.add('connect_link')
                new_update_fields.add('qr_code')
                kwargs['update_fields'] = list(new_update_fields)

        super().save(*args, **kwargs)

    def __str__(self):
        return f"Fragment {self.id}"
    
@receiver(post_save, sender=TelegramAccount)
def create_fragment_account(sender, instance, created, **kwargs):
    if created:
        FragmentAccount.objects.get_or_create(telegram_account=instance)
        
@receiver(post_delete, sender=TelegramAccount)
def delete_telegram_account_cleanup(sender, instance, **kwargs):
    from apps.automation.telegram.singleton import release_client
    from apps.automation.telegram.runner import run_coro_on_shared_loop
    run_coro_on_shared_loop(release_client(instance.id))
    if instance.session_file_path:
        possible_file = f"{instance.session_file_path}.session"
        
        try:
            if os.path.exists(possible_file):
                os.remove(possible_file)
                logger.info(_("Session file deleted"))
            else:
                logger.warning(_("Session file not found for deletion"))
        except Exception:
            logger.exception(_("Error deleting session file"))

@receiver(post_save, sender=TelegramAccount)
def start_monitoring_trigger(sender, instance, **kwargs):
    """Trigger monitoring startup when an account is updated to be a monitor."""
    if instance.is_active and instance.can_monitor_payments and instance.is_authorized:
        from .telegram.runner import ensure_monitor_running
        
        def _check_and_start():
            logger.info(f"Signal caught: Account {instance.id} is authorized for monitoring. Checking monitor status...")
            ensure_monitor_running(instance)
            logger.info("Checked monitoring status from signal (post-commit)")
        
        transaction.on_commit(_check_and_start)
