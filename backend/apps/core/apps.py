from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    verbose_name = "StarPay"

    def ready(self) -> None:
        from . import signals  # noqa: F401
        from .admin_setup import configure_admin_site
        from .security import validate_production_secrets

        validate_production_secrets()
        # Import admin registrations before sidebar curation.
        from . import admin as _admin  # noqa: F401
        from . import admin_broadcasts as _admin_broadcasts  # noqa: F401
        from . import admin_promocodes as _admin_promocodes  # noqa: F401
        from . import admin_giveaways as _admin_giveaways  # noqa: F401

        configure_admin_site()
