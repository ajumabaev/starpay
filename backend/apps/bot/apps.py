from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _

class BotConfig(AppConfig):
    name = 'apps.bot'
    label = 'bot'
    verbose_name = _('Bot')

    def ready(self):
        from core.signals import vault_alert
        vault_alert.connect(self.handle_vault_alert)

    def handle_vault_alert(self, sender, error_type, message, **kwargs):
        from apps.bot.notifications import notify_staff
        import asyncio
        from asgiref.sync import async_to_sync

        alert_msg = f"🔒 <b>Vault Security Alert</b>\n\n"
        if error_type == 'locked':
            alert_msg += "Your Secure Vault has <b>LOCKED</b> due to inactivity or server restart. Background tasks (payments, automation) have been paused for your safety."
        else:
            alert_msg += "<b>Decryption Failed!</b> Some data in the database was encrypted with a different password or a different server salt (ENCRYPTED_FIELD_KEY)."
        
        alert_msg += f"\n\n<i>Error details: {message}</i>"

        try:
            # Detect running loop
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(notify_staff(alert_msg))
            except RuntimeError:
                # No running loop, use async_to_sync
                async_to_sync(notify_staff)(alert_msg)
        except Exception:
            # Silently fail if notification engine is not ready (e.g. during migration)
            pass
