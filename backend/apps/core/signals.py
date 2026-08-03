from django.db.models.signals import post_save
from django.dispatch import receiver

from .bot_docker import BotDockerError, remove_bot
from .models import AppConfigSingleton


@receiver(post_save, sender=AppConfigSingleton)
def on_app_config_saved(sender, instance: AppConfigSingleton, **kwargs):
    if kwargs.get("raw"):
        return
    if instance.is_runnable():
        return
    try:
        remove_bot()
    except BotDockerError:
        return
