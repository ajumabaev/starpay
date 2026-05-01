from corsheaders.defaults import default_headers
import os
import sys
from pathlib import Path
from django.utils.translation import gettext_lazy as _
from urllib.parse import urlparse
from apps.bot.constants import BOT_CONFIG
from apps.products.constants import PRODUCTS_CONFIG
from apps.automation.constants import AUTOMATION_CONFIG
from apps.orders.constants import ORDERS_CONFIG
from core.validators import env

BASE_DIR = Path(__file__).resolve().parent.parent

sys.path.append(os.path.join(BASE_DIR, 'apps'))

SECRET_KEY = env.SECRET_KEY
JWT_SECRET = env.JWT_SECRET
DEBUG = env.DEV

WEBAPP_URL = env.WEBAPP_URL

ALLOWED_HOSTS = env.ALLOWED_HOSTS

if DEBUG:
    ALLOWED_HOSTS += ['localhost']

CORS_ALLOW_HEADERS = list(default_headers) + [
    "x-telegram-init-data",
]

CORS_ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:5173",
    "http://localhost:8000",
] if DEBUG else []

CORS_ALLOW_CREDENTIALS = True

CSRF_TRUSTED_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:8000",
] if DEBUG else []

if WEBAPP_URL:
    _webapp_origin = WEBAPP_URL.rstrip('/')
    if _webapp_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_webapp_origin)
    if _webapp_origin not in CORS_ALLOWED_ORIGINS:
        CORS_ALLOWED_ORIGINS.append(_webapp_origin)

BOT_TOKEN = env.BOT_TOKEN
WALLET_API_KEY = env.WALLET_API_KEY
FRAGMENT_PROXY = env.FRAGMENT_PROXY
BROWSERLESS_URL = env.BROWSERLESS_URL
BROWSERLESS_TOKEN = env.BROWSERLESS_TOKEN

# ============================================================================
# ENCRYPTION - For sensitive field storage
# ============================================================================
# Auto-generated encryption key - in production, use KMS
ENCRYPTED_FIELD_KEY = env.ENCRYPTED_FIELD_KEY
VAULT_SECRET_PATH = '/vault/secret.key'
VAULT_STORE_PATH = '/vault/vault.json'

INSTALLED_APPS = [
    'daphne',
    'django.contrib.admin',
    
    # Local Apps - must come before django.contrib.auth to override its commands
    'users.apps.UsersConfig',
    
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Third-party
    'channels',
    'corsheaders',
    'csp',
    'constance',
    'constance.backends.database',

    'core.apps.CoreConfig',

    # Local Apps
    'automation.apps.AutomationConfig',
    'bot.apps.BotConfig',
    'products.apps.ProductsConfig',
    'orders.apps.OrdersConfig',
    'wallet.apps.WalletConfig',
    'referrals.apps.ReferralsConfig',
    'notify.apps.NotifyConfig',
    'axes',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'core.middleware.JWTAuthMiddleware',
    'core.middleware.TelegramAuthMiddleware',
    'core.middleware.UserLanguageMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'axes.middleware.AxesMiddleware',
]

ROOT_URLCONF = 'core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [os.path.join(BASE_DIR, 'templates')],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'
ASGI_APPLICATION = 'core.asgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': env.DB_NAME,
        'USER': env.DB_USER,
        'PASSWORD': env.DB_PASSWORD,
        'HOST': env.DB_HOST,
        'PORT': env.DB_PORT,

        'CONN_MAX_AGE': 600,
        'ATOMIC_REQUESTS': False,

        'OPTIONS': {
            'connect_timeout': 10,
            'options': r'-c default_transaction_isolation=read\ committed'
        }
    }
}

AUTHENTICATION_BACKENDS = [
    'axes.backends.AxesStandaloneBackend',
    'django.contrib.auth.backends.ModelBackend',
]

if DEBUG:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        }
    }
    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'channels.layers.InMemoryChannelLayer',
        }
    }
else:
    # Authenticated Redis URL shared by cache and channel layers
    _redis_base = f"redis://:{env.REDIS_PASSWORD}@{env.REDIS_HOST}:{env.REDIS_PORT}"
    CACHES = {
        'default': {
            'BACKEND': 'django_redis.cache.RedisCache',
            'LOCATION': f"{_redis_base}/1",
            'OPTIONS': {
                'CLIENT_CLASS': 'django_redis.client.DefaultClient',
            },
            'KEY_PREFIX': 'premium_service',
            'TIMEOUT': 300,
        }
    }
    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'channels_redis.core.RedisChannelLayer',
            'CONFIG': {
                'hosts': [f"{_redis_base}/0"],
                'capacity': 1500,
                'expiry': 10,
            },
        }
    }

PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
    'django.contrib.auth.hashers.BCryptSHA256PasswordHasher',
]

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

CONSTANCE_BACKEND = 'constance.backends.database.DatabaseBackend'

from core.constants import CORE_CONFIG, CORE_CONFIG_FIELDSETS

CONSTANCE_CONFIG = {
    **CORE_CONFIG,
    **BOT_CONFIG,
    **PRODUCTS_CONFIG,
    **AUTOMATION_CONFIG,
    **ORDERS_CONFIG,
}

CONSTANCE_CONFIG_FIELDSETS = {
    **CORE_CONFIG_FIELDSETS,
}

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'filters': {
        'mask_sensitive': {
            '()': 'core.logging_filters.SensitiveDataFilter',
        },
    },
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {process:d} {thread:d} {message}',
            'style': '{',
        },
        'json': {
            'format': '{"timestamp": "%(asctime)s", "level": "%(levelname)s", "module": "%(module)s", "message": "%(message)s"}',
            'class': 'pythonjsonlogger.jsonlogger.JsonFormatter',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
            'filters': ['mask_sensitive'],
            'level': 'DEBUG' if DEBUG else 'INFO',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
        'core': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
        'apps': {
            'handlers': ['console'],
            'level': 'DEBUG' if DEBUG else 'INFO',
            'propagate': False,
        },
        'telethon': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
        'aiogram': {
            'handlers': ['console'],
            'level': 'WARNING' if not DEBUG else 'INFO',
            'propagate': False,
        },
        'apscheduler': {
            'handlers': ['console'],
            'level': 'WARNING' if not DEBUG else 'INFO',
            'propagate': False,
        },
        'daphne': {
            'handlers': ['console'],
            'level': 'WARNING' if not DEBUG else 'INFO',
            'propagate': False,
        },
        'django.request': {
            'handlers': ['console'],
            'level': 'ERROR',
            'propagate': False,
        },
        'django.server': {
            'handlers': ['console'],
            'level': 'WARNING' if not DEBUG else 'INFO',
            'propagate': False,
        },
        'axes': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
    },
}

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    USE_X_FORWARDED_HOST = True
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_BROWSER_XSS_FILTER = True
    SECURE_REDIRECT_EXEMPT = [r'^health/$', r'^$']

X_FRAME_OPTIONS = 'DENY'

# Axes Configuration
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 1  # Hour
AXES_LOCKOUT_CACHE = 'default'  # Use Redis
AXES_LOCKOUT_TEMPLATE = None # Use default lockout message
AXES_RESET_ON_SUCCESS = True
AXES_IP_WHITELIST = ['127.0.0.1']
AXES_VERBOSE = False

# Authenticated Loggers for Auth Audit
LOGGING['loggers']['core.auth'] = {
    'handlers': ['console'],
    'level': 'INFO',
    'propagate': False,
}

LANGUAGE_CODE = 'en'

LANGUAGES = [
    ('en', _("English")),
    ('ru', _("Russian")),
    ('uz', _("Uzbek")),
]

TIME_ZONE = 'Asia/Tashkent'

# APScheduler Configuration - Replaces Celery Beat
# The scheduler runs in-process and doesn't require external services
SCHEDULER_CONFIG = {
    'apscheduler.schedulers.background.BackgroundScheduler': {
        'daemon': True,
    },
}

USE_I18N = True

USE_TZ = True

LOCALE_PATHS = [BASE_DIR / 'locales']


STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static']

AUTH_USER_MODEL = 'users.User'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'