from pathlib import Path

from config import env as envcfg

BASE_DIR = Path(__file__).resolve().parent.parent

_secret = envcfg.env("SECRET_KEY")
if not _secret and envcfg.is_production():
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("SECRET_KEY is required in production")
SECRET_KEY = _secret or "unsafe-dev-secret-only-for-local"
FERNET_KEY = envcfg.env("FERNET_KEY")
DEBUG = envcfg.debug_enabled()
ALLOWED_HOSTS = envcfg.allowed_hosts()
CSRF_TRUSTED_ORIGINS = envcfg.csrf_trusted_origins()
TIME_ZONE = envcfg.TIME_ZONE
USE_TZ = True
LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("ru", "Русский"), ("uz", "Oʻzbekcha")]
USE_I18N = True
LOCALE_PATHS = [BASE_DIR / "locale"]
DEFAULT_CURRENCY = envcfg.DEFAULT_CURRENCY
TELEGRAM_INIT_DATA_TTL_SECONDS = envcfg.TELEGRAM_INIT_DATA_TTL_SECONDS
PUBLIC_ORIGIN = envcfg.public_origin()
WEBAPP_ENTRY_URL = envcfg.webapp_entry_url()
DJANGO_ADMIN_URL_PATH = envcfg.admin_url_path()
ADMIN_URL_PATH = DJANGO_ADMIN_URL_PATH

INSTALLED_APPS = [
    "unfold",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "axes",
    "apps.core.apps.CoreConfig",
]

MIDDLEWARE = [
    "apps.core.middleware.ApiJsonErrorMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "apps.core.middleware_admin.StaffLocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.core.middleware_admin.StaffTimezoneMiddleware",
    "axes.middleware.AxesMiddleware",
    "apps.core.middleware.ApiRateLimitMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

DATABASES = {"default": envcfg.database_settings()}

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
STATIC_ASSET_VERSION = envcfg.env("STATIC_ASSET_VERSION", "")
# Fragment Stars fulfillment uses Wallet mnemonic + cookies from admin (no MEXC).
# TonAPI key from https://tonconsole.com — without it wallet balances often read as 0.
TONAPI_KEY = envcfg.env("TONAPI_KEY", "")
# Binance Spot — auto top-up Fragment USDT on TON. Optional; threshold/amount live in Wallet admin.
BINANCE_API_KEY = envcfg.env("BINANCE_API_KEY", "")
BINANCE_API_SECRET = envcfg.env("BINANCE_API_SECRET", "")

# DataImpulse residential proxies (optional). Login+password enable both profiles
# unless FRAGMENT_PROXY_ENABLED / TELETHON_PROXY_ENABLED explicitly disable them.
# Fragment = rotating HTTP :823; Telethon = sticky SOCKS ports 10000–20000 per account.
DATAIMPULSE_LOGIN = envcfg.env("DATAIMPULSE_LOGIN", "")
DATAIMPULSE_PASSWORD = envcfg.env("DATAIMPULSE_PASSWORD", "")
DATAIMPULSE_HOST = envcfg.env("DATAIMPULSE_HOST", "gw.dataimpulse.com")
DATAIMPULSE_COUNTRY = envcfg.env("DATAIMPULSE_COUNTRY", "")
FRAGMENT_HTTP_PROXY = envcfg.env("FRAGMENT_HTTP_PROXY", "")
FRAGMENT_PROXY_ENABLED = envcfg.env("FRAGMENT_PROXY_ENABLED", "")
FRAGMENT_PROXY_PORT = envcfg.env("FRAGMENT_PROXY_PORT", "823")
FRAGMENT_PROXY_SESSTTL = envcfg.env("FRAGMENT_PROXY_SESSTTL", "60")
FRAGMENT_CURL_IMPERSONATE = envcfg.env("FRAGMENT_CURL_IMPERSONATE", "chrome120")
TELETHON_PROXY_ENABLED = envcfg.env("TELETHON_PROXY_ENABLED", "")
TELETHON_PROXY_PORT_BASE = envcfg.env("TELETHON_PROXY_PORT_BASE", "10000")
TELETHON_PROXY_SESSTTL = envcfg.env("TELETHON_PROXY_SESSTTL", "60")
TELETHON_PROXY_PROTOCOL = envcfg.env("TELETHON_PROXY_PROTOCOL", "socks5")
# nft_parse = sticky only for NFT catalog RPCs (no photos). gift_ops/monitor stay direct.
TELETHON_PROXY_ROLES = envcfg.env("TELETHON_PROXY_ROLES", "nft_parse")

# External fiat payment providers (optional — methods disabled when unset).
INPAY_MERCHANT_ID = envcfg.env("INPAY_MERCHANT_ID", "")
INPAY_MERCHANT_TOKEN = envcfg.env("INPAY_MERCHANT_TOKEN", "")
INPAY_WEBHOOK_SECRET = envcfg.env("INPAY_WEBHOOK_SECRET", "")
INPAY_BASE_URL = envcfg.env("INPAY_BASE_URL", "https://inpay.uz/api/v1").rstrip("/")
# Env flags default off — enable methods via AppConfig admin toggles (credentials still from env/AppConfig).
PAY_CLICK_ENABLED = envcfg.env("PAY_CLICK_ENABLED", "0")
PAY_PAYME_ENABLED = envcfg.env("PAY_PAYME_ENABLED", "0")

WHOP_API_KEY = envcfg.env("WHOP_API_KEY", "")
WHOP_COMPANY_ID = envcfg.env("WHOP_COMPANY_ID", "")
WHOP_API_BASE = envcfg.env("WHOP_API_BASE", "https://api.whop.com/api/v1").rstrip("/")
WHOP_WEBHOOK_SECRET = envcfg.env("WHOP_WEBHOOK_SECRET", "")
PAY_WHOP_ENABLED = envcfg.env("PAY_WHOP_ENABLED", "0")

PRIME_PROJECT_ID = envcfg.env("PRIME_PROJECT_ID", "")
PRIME_SECRET1 = envcfg.env("PRIME_SECRET1", "")
PRIME_SECRET2 = envcfg.env("PRIME_SECRET2", "")
PRIME_API_URL = envcfg.env("PRIME_API_URL", "https://pay.primepayments.io/API/v2/").rstrip("/") + "/"
PAY_PRIME_ENABLED = envcfg.env("PAY_PRIME_ENABLED", "0")

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": str(MEDIA_ROOT), "base_url": MEDIA_URL},
    },
    "staticfiles": {"BACKEND": "apps.core.staticfiles.VersionedStaticFilesStorage"},
}

# Cloudflare R2 (S3 API) — public CDN bucket + private bucket; gradual migration off VPS disk.
AWS_STORAGE_BUCKET_NAME = envcfg.env("AWS_STORAGE_BUCKET_NAME")
AWS_PUBLIC_BUCKET_NAME = envcfg.env("AWS_PUBLIC_BUCKET_NAME") or AWS_STORAGE_BUCKET_NAME
AWS_PRIVATE_BUCKET_NAME = envcfg.env("AWS_PRIVATE_BUCKET_NAME")
AWS_S3_ENDPOINT_URL = envcfg.env("AWS_S3_ENDPOINT_URL")
AWS_ACCESS_KEY_ID = envcfg.env("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = envcfg.env("AWS_SECRET_ACCESS_KEY")
AWS_S3_REGION_NAME = envcfg.env("AWS_S3_REGION_NAME", "auto")
AWS_S3_PUBLIC_CUSTOM_DOMAIN = envcfg.env("AWS_S3_PUBLIC_CUSTOM_DOMAIN")
_r2_credentials = bool(
    AWS_S3_ENDPOINT_URL and AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY
)
USE_R2_MEDIA = _r2_credentials and bool(AWS_PUBLIC_BUCKET_NAME and AWS_PRIVATE_BUCKET_NAME)
_raw_lib_origin = envcfg.env("LIBRARY_MEDIA_VIA_ORIGIN", "0").strip().lower()
LIBRARY_MEDIA_VIA_ORIGIN = _raw_lib_origin not in ("0", "false", "no", "off")

if USE_R2_MEDIA:
    STORAGES["default"] = {
        "BACKEND": "config.storage_backends.GradualPublicStorage",
    }
    STORAGES["private"] = {
        "BACKEND": "config.storage_backends.GradualPrivateStorage",
    }
# Django-served routes only (admin/static/API). Next.js frontend is proxied separately —
# see deploy/caddy/Caddyfile (no X-Frame-Options there; Telegram WebView embeds cross-origin).
X_FRAME_OPTIONS = "SAMEORIGIN"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "core.User"

REDIS_URL = envcfg.redis_url()
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
        "KEY_PREFIX": "starpay",
    }
}
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_BEAT_SCHEDULE = {
    "reconcile-treasury-every-5-min": {
        "task": "apps.core.tasks.reconcile_wallets",
        "schedule": 300.0,
    },
    "flush-analytics-every-10-sec": {
        "task": "apps.core.tasks.flush_analytics",
        "schedule": 10.0,
    },
    "retry-stale-fulfillments-every-90-sec": {
        "task": "apps.core.tasks.retry_stale_fulfillments",
        "schedule": 90.0,
    },
    "verify-ambiguous-payouts-every-2-min": {
        "task": "apps.core.tasks.verify_ambiguous_payouts_task",
        "schedule": 120.0,
    },
    "refresh-central-bank-fx-hourly": {
        "task": "apps.core.tasks.refresh_fx_rates",
        "schedule": 3600.0,
    },
    "refresh-partner-balances-every-30-sec": {
        "task": "apps.core.tasks.refresh_partner_balances_task",
        "schedule": 30.0,
    },
    "expire-subscriptions-hourly": {
        "task": "apps.core.tasks.expire_subscriptions_task",
        "schedule": 3600.0,
    },
    "expire-pending-buy-orders-every-minute": {
        "task": "apps.core.tasks.expire_pending_buy_orders_task",
        "schedule": 60.0,
    },
    "sync-telegram-gifts-hourly": {
        "task": "apps.core.tasks.sync_telegram_gifts_task",
        "schedule": 3600.0,
    },
    "reconcile-nft-custody-every-90-sec": {
        "task": "apps.core.tasks.reconcile_nft_custody_task",
        "schedule": 90.0,
    },
    "binance-usdt-pending-every-10-min": {
        "task": "apps.core.tasks.poll_binance_pending_topup_task",
        "schedule": 600.0,
    },
    "ensure-fragment-funded-every-3-min": {
        "task": "apps.core.tasks.ensure_fragment_funded_task",
        "schedule": 180.0,
    },
    "decay-risk-profiles-hourly": {
        "task": "apps.core.tasks.decay_risk_profiles_task",
        "schedule": 3600.0,
    },
    "reconcile-pending-inpay-every-60-sec": {
        "task": "apps.core.tasks.reconcile_pending_inpay_task",
        "schedule": 60.0,
    },
    "tick-broadcast-campaigns-every-30-sec": {
        "task": "apps.core.tasks.tick_broadcast_campaigns",
        "schedule": 30.0,
        "options": {"queue": "broadcasts"},
    },
    "payout-prize-leaderboard-every-5-min": {
        "task": "apps.core.tasks.payout_prize_leaderboard_task",
        "schedule": 300.0,
    },
    "prize-leaderboard-notifications-every-5-min": {
        "task": "apps.core.tasks.prize_leaderboard_notifications_task",
        "schedule": 300.0,
    },
    "draw-due-giveaways-every-30-sec": {
        "task": "apps.core.tasks.draw_due_giveaways_task",
        "schedule": 30.0,
    },
}
CELERY_TASK_ROUTES = {
    "apps.core.tasks.tick_broadcast_campaigns": {"queue": "broadcasts"},
    "apps.core.tasks.process_broadcast_run": {"queue": "broadcasts"},
    # Entry warm — optional isolated consumer: ``-Q celery,background,broadcasts``
    "apps.core.tasks.warm_fragment_recipient_for_user_task": {"queue": "background"},
    "apps.core.tasks.telethon_profile_photo_check_task": {"queue": "background"},
    "apps.core.tasks.warm_self_gift_recipient_task": {"queue": "background"},
    "apps.core.tasks.sync_user_profile_photo_task": {"queue": "background"},
    "apps.core.tasks.flush_debounced_profile_photo_sync_task": {"queue": "background"},
    "apps.core.tasks.upgrade_user_avatar_webp_task": {"queue": "background"},
}

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True

if envcfg.is_production():
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # TLS is terminated at Cloudflare / edge reverse proxy — avoid redirect loops.
    SECURE_SSL_REDIRECT = False

AXES_ENABLED = True
AXES_FAILURE_LIMIT = 10
AXES_COOLOFF_TIME = 1
AXES_CLIENT_IP_CALLABLE = "apps.core.client_ip.client_ip"

# Hardcoded Docker bot control (not configurable via .env).
BOT_DOCKER_CONTROL = True
BOT_DOCKER_CONTAINER = "starpay-bot-1"
BOT_DOCKER_SOCK = "/var/run/docker.sock"
BOT_DOCKER_IMAGE = envcfg.env("STARPAY_BOT_IMAGE", default="starpay-bot:local")
BOT_DOCKER_NETWORK = envcfg.env("BOT_DOCKER_NETWORK", default="")
TELETHON_SESSION_DIR = envcfg.env("TELETHON_SESSION_DIR", default="/app/sessions")
INTERNAL_SERVICE_TOKEN = envcfg.env("INTERNAL_SERVICE_TOKEN")
# Console ops panel only. Separate from the bot token.
OPS_INTERNAL_TOKEN = envcfg.env("OPS_INTERNAL_TOKEN")
# Partner accounts live in Console; calls use OPS_INTERNAL_TOKEN over admin_net.
CONSOLE_INTERNAL_URL = (envcfg.env("CONSOLE_INTERNAL_URL") or "http://console-api:8000").rstrip("/")

# Ticket must outlive a full stream plus the browser's native retry delay, so a
# fallback reconnect never lands on an expired ticket.
SSE_TICKET_TTL_SECONDS = 180
SSE_MAX_DURATION_SECONDS = 90

SENTRY_DSN = envcfg.env("SENTRY_DSN")
if SENTRY_DSN:
    import sentry_sdk

    sentry_sdk.init(dsn=SENTRY_DSN, traces_sample_rate=0.1, send_default_pii=False)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "redact_sensitive": {"()": "apps.core.logging_filters.RedactSensitiveFilter"},
    },
    "formatters": {"default": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "default",
            "filters": ["redact_sensitive"],
        }
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        # httpx logs full request URLs at INFO (Bot API embeds the token in the path).
        "httpx": {"level": "WARNING", "handlers": ["console"], "propagate": False},
        "httpcore": {"level": "WARNING", "handlers": ["console"], "propagate": False},
    },
}

from config.unfold import UNFOLD  # noqa: E402
