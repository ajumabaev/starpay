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
# MEXC Spot: USDT custody + JIT market buy TONUSDT + TON withdraw to user.
MEXC_BASE_URL = envcfg.env("MEXC_BASE_URL", "https://api.mexc.com")
MEXC_API_KEY = envcfg.env("MEXC_API_KEY", "")
MEXC_API_SECRET = envcfg.env("MEXC_API_SECRET", "")
# Spot taker fee rate (JIT always crosses the book), e.g. 0.0005 = 0.05%.
MEXC_TAKER_FEE = envcfg.env("MEXC_TAKER_FEE", "0.0005")
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "apps.core.staticfiles.VersionedStaticFilesStorage"},
}
# Telegram WebApp runs inside an iframe — DENY would break the UI.
X_FRAME_OPTIONS = "SAMEORIGIN"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "core.User"

REDIS_URL = envcfg.redis_url()
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
        "KEY_PREFIX": "bitz",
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
    "refresh-cbu-usd-uzs-every-6h": {
        "task": "apps.core.tasks.refresh_fx_rates",
        "schedule": 6 * 60 * 60,
    },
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
BOT_DOCKER_CONTAINER = "bitz-bot-1"
BOT_DOCKER_SOCK = "/var/run/docker.sock"
BOT_DOCKER_IMAGE = envcfg.env("BITZ_BOT_IMAGE", default="bitz-bot:local")
BOT_DOCKER_NETWORK = envcfg.env("BOT_DOCKER_NETWORK", default="bitz_default")
TELETHON_SESSION_DIR = envcfg.env("TELETHON_SESSION_DIR", default="/app/sessions")
INTERNAL_SERVICE_TOKEN = envcfg.env("INTERNAL_SERVICE_TOKEN")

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
}

from config.unfold import UNFOLD  # noqa: E402
