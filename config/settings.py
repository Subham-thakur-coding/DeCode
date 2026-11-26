import math
import os
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import certifi
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    value = os.getenv(
        name,
        str(default),
    ).strip().lower()

    if value in {"true", "1", "yes", "on"}:
        return True

    if value in {"false", "0", "no", "off"}:
        return False

    raise ImproperlyConfigured(
        f"{name} must be a boolean value."
    )


def env_positive_float(
    name,
    default,
    maximum=120,
):
    raw_value = os.getenv(name, str(default)).strip()

    try:
        value = float(raw_value)
    except (TypeError, ValueError) as exc:
        raise ImproperlyConfigured(
            f"{name} must be a valid number."
        ) from exc

    if (
        not math.isfinite(value)
        or value <= 0
        or value > maximum
    ):
        raise ImproperlyConfigured(
            f"{name} must be greater than zero "
            f"and no greater than {maximum}."
        )

    return value


# ==========================================================
# SECURITY
# ==========================================================

DEBUG = env_bool("DJANGO_DEBUG", True)

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be configured."
    )

if not DEBUG and (
    len(SECRET_KEY) < 50
    or len(set(SECRET_KEY)) < 5
    or SECRET_KEY.startswith("django-insecure-")
):
    raise ImproperlyConfigured(
        "Production DJANGO_SECRET_KEY must be a strong, "
        "unique secret of at least 50 characters."
    )

# Production uploads must use durable Appwrite storage.
# Local filesystem storage is permitted only in development.
USE_APPWRITE_STORAGE = env_bool(
    "DECODE_USE_APPWRITE_STORAGE",
    False,
)

if not DEBUG and not USE_APPWRITE_STORAGE:
    raise ImproperlyConfigured(
        "Production requires "
        "DECODE_USE_APPWRITE_STORAGE=true."
    )

ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv(
        "DJANGO_ALLOWED_HOSTS",
        "127.0.0.1,localhost",
    ).split(",")
    if host.strip()
]

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "DJANGO_CSRF_TRUSTED_ORIGINS",
        "",
    ).split(",")
    if origin.strip()
]

TRUST_PROXY_SSL_HEADER = env_bool(
    "DJANGO_TRUST_PROXY_SSL_HEADER",
    False,
)

if TRUST_PROXY_SSL_HEADER:
    SECURE_PROXY_SSL_HEADER = (
        "HTTP_X_FORWARDED_PROTO",
        "https",
    )

SECURE_SSL_REDIRECT = not DEBUG
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

SECURE_CONTENT_TYPE_NOSNIFF = True

SECURE_HSTS_SECONDS = (
    0 if DEBUG else 31536000
)

SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False

SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

X_FRAME_OPTIONS = "DENY"


# ==========================================================
# APPLICATIONS
# ==========================================================

INSTALLED_APPS = [
    'security.apps.SecurityConfig',
    "daphne",

    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.github",

    "accounts",
    "core",
    "profiles.apps.ProfilesConfig",
    "connections.apps.ConnectionsConfig",
    "projects.apps.ProjectsConfig",
    "chat.apps.ChatConfig",
    "community.apps.CommunityConfig",
    "workspace.apps.WorkspaceConfig",

    "github_integration.apps.GithubIntegrationConfig",
    "notifications.apps.NotificationsConfig",
    "moderation.apps.ModerationConfig",
    "support.apps.SupportConfig",
    "newsletter.apps.NewsletterConfig",
]


AUTH_USER_MODEL = "accounts.User"


# ==========================================================
# MIDDLEWARE
# ==========================================================

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "config.security_headers.SecurityHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "security.media_request_limits.MediaRequestLimitsMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]


ROOT_URLCONF = "config.urls"

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"


# ==========================================================
# TEMPLATES
# ==========================================================

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            BASE_DIR / "templates",
        ],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "notifications.context_processors.notification_context",
            ],
        },
    },
]


# ==========================================================
# DATABASE
# ==========================================================

DATABASE_ENGINE = os.getenv(
    "DJANGO_DATABASE_ENGINE",
    "sqlite" if DEBUG else "",
).strip().lower()

if not DEBUG and DATABASE_ENGINE not in {"postgresql", "postgres"}:
    raise ImproperlyConfigured(
        "Production requires DJANGO_DATABASE_ENGINE=postgresql."
    )

if DATABASE_ENGINE in {"sqlite", "sqlite3"}:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

elif DATABASE_ENGINE in {"postgresql", "postgres"}:
    POSTGRES_DB = os.getenv(
        "POSTGRES_DB",
        "decode_concurrency_dev",
    ).strip()

    POSTGRES_USER = os.getenv(
        "POSTGRES_USER",
        "",
    ).strip()

    POSTGRES_PASSWORD = os.getenv(
        "POSTGRES_PASSWORD",
        "",
    )

    POSTGRES_HOST = os.getenv(
        "POSTGRES_HOST",
        "127.0.0.1",
    ).strip()

    POSTGRES_PORT = os.getenv(
        "POSTGRES_PORT",
        "5432",
    ).strip()

    if not all(
        (
            POSTGRES_DB,
            POSTGRES_USER,
            POSTGRES_PASSWORD,
            POSTGRES_HOST,
            POSTGRES_PORT,
        )
    ):
        raise ImproperlyConfigured(
            "PostgreSQL requires POSTGRES_DB, "
            "POSTGRES_USER, POSTGRES_PASSWORD, "
            "POSTGRES_HOST, and POSTGRES_PORT."
        )

    if not POSTGRES_PORT.isdecimal():
        raise ImproperlyConfigured(
            "POSTGRES_PORT must be a valid port number."
        )

    port_number = int(POSTGRES_PORT)

    if not 1 <= port_number <= 65535:
        raise ImproperlyConfigured(
            "POSTGRES_PORT must be between 1 and 65535."
        )

    POSTGRES_TEST_DB = "test_decode_concurrency_dev"

    if POSTGRES_DB == POSTGRES_TEST_DB:
        raise ImproperlyConfigured(
            "POSTGRES_DB cannot be the Django test "
            "database name."
        )

    # Enforce TLS certificate and hostname verification in production.
    # A custom CA bundle may be provided by the database provider.
    postgres_options = {}

    if not DEBUG:
        postgres_options["sslmode"] = "verify-full"
        postgres_sslrootcert = os.getenv(
            "POSTGRES_SSLROOTCERT", ""
        ).strip()
        postgres_options["sslrootcert"] = (
            postgres_sslrootcert or certifi.where()
        )

    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": POSTGRES_DB,
            "USER": POSTGRES_USER,
            "PASSWORD": POSTGRES_PASSWORD,
            "HOST": POSTGRES_HOST,
            "PORT": port_number,
            "CONN_MAX_AGE": 0,
            "OPTIONS": postgres_options,
            "TEST": {
                "NAME": POSTGRES_TEST_DB,
            },
        }
    }

else:
    raise ImproperlyConfigured(
        "DJANGO_DATABASE_ENGINE must be "
        "'sqlite' or 'postgresql'."
    )


# ==========================================================
# PASSWORD VALIDATION
# ==========================================================

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "UserAttributeSimilarityValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "MinimumLengthValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "CommonPasswordValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "NumericPasswordValidator"
        ),
    },
]


# ==========================================================
# INTERNATIONALIZATION
# ==========================================================

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True


# ==========================================================
# STATIC FILES
# ==========================================================

STATIC_URL = "static/"

STATICFILES_DIRS = [
    BASE_DIR / "static",
]

STATICFILES_FINDERS = [
    "config.staticfiles.DeCodeStaticFilesFinder",
    "django.contrib.staticfiles.finders.AppDirectoriesFinder",
]

STATIC_ROOT = BASE_DIR / "staticfiles"

# Local development keeps Django's standard static storage.
# Production uses WhiteNoise with compressed, hashed assets.
# Run collectstatic after building Tailwind CSS.

STORAGES = {
    "default": {
        "BACKEND": (
            "django.core.files.storage.FileSystemStorage"
        ),
    },
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else
            "whitenoise.storage.CompressedManifestStaticFilesStorage"
        ),
    },
}


# ==========================================================
# MEDIA
# ==========================================================

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"


# ==========================================================
# PRIVATE WORKSPACE FILES
# ==========================================================

WORKSPACE_PRIVATE_ROOT = (
    BASE_DIR / "private_workspace_files"
)

WORKSPACE_MAX_FILE_SIZE = 10 * 1024 * 1024


# ==========================================================
# CACHE
# ==========================================================

REDIS_URL = os.getenv(
    "REDIS_URL",
    "",
).strip()

if DEBUG:
    CACHES = {
        "default": {
            "BACKEND": (
                "django.core.cache.backends.locmem.LocMemCache"
            ),
            "LOCATION": "decode-development-cache",
        },
    }

else:
    if not REDIS_URL:
        raise ImproperlyConfigured(
            "REDIS_URL is required when "
            "DJANGO_DEBUG=False."
        )

    parsed_redis = urlsplit(REDIS_URL)

    if parsed_redis.scheme != "rediss" or not parsed_redis.hostname:
        raise ImproperlyConfigured(
            "Production REDIS_URL must use rediss:// with a host."
        )

    # redis-py consumes ssl_cert_reqs from the URL for both
    # synchronous cache and asynchronous Channels connections.
    redis_query = parse_qsl(parsed_redis.query, keep_blank_values=True)
    tls_options = [
        value for key, value in redis_query
        if key == "ssl_cert_reqs"
    ]
    if len(tls_options) > 1 or (
        tls_options and tls_options[0].lower() != "required"
    ):
        raise ImproperlyConfigured(
            "Production Redis TLS certificate verification "
            "must be required."
        )
    if not tls_options:
        redis_query.append(("ssl_cert_reqs", "required"))

    SECURE_REDIS_URL = urlunsplit(parsed_redis._replace(
        query=urlencode(redis_query)
    ))

    CACHES = {
        "default": {
            "BACKEND": (
                "django.core.cache.backends.redis.RedisCache"
            ),
            "LOCATION": SECURE_REDIS_URL,
            "KEY_PREFIX": "decode",
            "TIMEOUT": 300,
        },
    }


# ==========================================================
# EMAIL - DJANGO 6.1 MAILERS CONFIGURATION
# ==========================================================

EMAIL_MODE = os.getenv(
    "DJANGO_EMAIL_MODE",
    "console",
).strip().lower()

if EMAIL_MODE not in {"console", "smtp", "brevo_api"}:
    raise ImproperlyConfigured(
        "DJANGO_EMAIL_MODE must be "
        "'console', 'smtp', or 'brevo_api'."
    )

DEFAULT_FROM_EMAIL = os.getenv(
    "DJANGO_DEFAULT_FROM_EMAIL",
    "DeCode <noreply@decode.local>",
).strip()

if not DEFAULT_FROM_EMAIL:
    raise ImproperlyConfigured(
        "DJANGO_DEFAULT_FROM_EMAIL cannot be empty."
    )

# Custom application settings, not deprecated
# Django EMAIL_* configuration settings.
#
# SMTP timeout is passed exclusively through
# MAILERS["default"]["OPTIONS"]["timeout"].

SMTP_CONNECTION_TIMEOUT = env_positive_float(
    "DJANGO_EMAIL_TIMEOUT",
    30,
)

NEWSLETTER_EMAIL_TIMEOUT = env_positive_float(
    "NEWSLETTER_EMAIL_TIMEOUT",
    30,
)

if EMAIL_MODE == "console":
    MAILERS = {
        "default": {
            "BACKEND": (
                "django.core.mail.backends.console.EmailBackend"
            ),
        },
    }

elif EMAIL_MODE == "smtp":
    SMTP_HOST = os.getenv(
        "DJANGO_EMAIL_HOST",
        "",
    ).strip()

    SMTP_PORT_RAW = os.getenv(
        "DJANGO_EMAIL_PORT",
        "587",
    ).strip()

    SMTP_USERNAME = os.getenv(
        "DJANGO_EMAIL_HOST_USER",
        "",
    ).strip()

    SMTP_PASSWORD = os.getenv(
        "DJANGO_EMAIL_HOST_PASSWORD",
        "",
    )

    SMTP_USE_TLS = env_bool(
        "DJANGO_EMAIL_USE_TLS",
        True,
    )

    SMTP_USE_SSL = env_bool(
        "DJANGO_EMAIL_USE_SSL",
        False,
    )

    if not SMTP_HOST:
        raise ImproperlyConfigured(
            "DJANGO_EMAIL_HOST is required "
            "when DJANGO_EMAIL_MODE=smtp."
        )

    if not SMTP_USERNAME or not SMTP_PASSWORD:
        raise ImproperlyConfigured(
            "SMTP mode requires "
            "DJANGO_EMAIL_HOST_USER and "
            "DJANGO_EMAIL_HOST_PASSWORD."
        )

    if not SMTP_PORT_RAW.isdecimal():
        raise ImproperlyConfigured(
            "DJANGO_EMAIL_PORT must be a valid port."
        )

    SMTP_PORT = int(SMTP_PORT_RAW)

    if not 1 <= SMTP_PORT <= 65535:
        raise ImproperlyConfigured(
            "DJANGO_EMAIL_PORT must be "
            "between 1 and 65535."
        )

    if SMTP_USE_TLS == SMTP_USE_SSL:
        raise ImproperlyConfigured(
            "Exactly one of DJANGO_EMAIL_USE_TLS "
            "or DJANGO_EMAIL_USE_SSL must be enabled."
        )

    if "@decode.local" in DEFAULT_FROM_EMAIL.lower():
        raise ImproperlyConfigured(
            "SMTP mode requires a configured "
            "production sender address."
        )

    MAILERS = {
        "default": {
            "BACKEND": (
                "django.core.mail.backends.smtp.EmailBackend"
            ),
            "OPTIONS": {
                "host": SMTP_HOST,
                "port": SMTP_PORT,
                "username": SMTP_USERNAME,
                "password": SMTP_PASSWORD,
                "use_tls": SMTP_USE_TLS,
                "use_ssl": SMTP_USE_SSL,
                "timeout": SMTP_CONNECTION_TIMEOUT,
            },
        },
    }


elif EMAIL_MODE == "brevo_api":
    BREVO_API_KEY = os.getenv("BREVO_API_KEY", "").strip()

    if not BREVO_API_KEY:
        raise ImproperlyConfigured(
            "BREVO_API_KEY is required in brevo_api mode."
        )

    if "@decode.local" in DEFAULT_FROM_EMAIL.lower():
        raise ImproperlyConfigured(
            "Brevo API mode requires a production sender."
        )

    MAILERS = {
        "default": {
            "BACKEND": "config.brevo_email.BrevoEmailBackend",
            "OPTIONS": {
                "timeout": SMTP_CONNECTION_TIMEOUT,
            },
        },
    }

PASSWORD_RESET_TIMEOUT = 3600


# ==========================================================
# AUTHENTICATION
# ==========================================================

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "core:home"
LOGOUT_REDIRECT_URL = "accounts:login"


# ==========================================================
# DJANGO ALLAUTH
# ==========================================================

ACCOUNT_USER_MODEL_USERNAME_FIELD = None

ACCOUNT_LOGIN_METHODS = {"email"}

ACCOUNT_SIGNUP_FIELDS = [
    "email*",
    "password1*",
    "password2*",
]

ACCOUNT_UNIQUE_EMAIL = True

SOCIALACCOUNT_EMAIL_AUTHENTICATION = False

SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = False

SOCIALACCOUNT_AUTO_SIGNUP = True

SOCIALACCOUNT_LOGIN_ON_GET = False

SOCIALACCOUNT_ADAPTER = (
    "accounts.social_adapter.DeCodeSocialAccountAdapter"
)

SOCIALACCOUNT_STORE_TOKENS = False

SOCIALACCOUNT_PROVIDERS = {
    "github": {
        "APP": {
            "client_id": os.environ["GITHUB_CLIENT_ID"],
            "secret": os.environ["GITHUB_CLIENT_SECRET"],
            "key": "",
        },
        "SCOPE": [
            "read:user",
            "user:email",
        ],
    },
}


# ==========================================================
# GITHUB INTEGRATION - MODULE 9
# ==========================================================

GITHUB_API_BASE_URL = "https://api.github.com"

GITHUB_API_TIMEOUT = 10


# ==========================================================
# GITHUB API CACHE - MODULE 9
# ==========================================================

GITHUB_API_CACHE_TTL = {
    "repositories": 300,
    "details": 300,
    "branches": 120,
    "commits": 60,
    "issues": 120,
    "pull_requests": 120,
}


# ==========================================================
# UPLOAD LIMITS
# ==========================================================

DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024


# ==========================================================
# DJANGO CHANNELS
# ==========================================================

# Local development uses an in-memory channel layer.
# Production uses Redis for cross-process WebSocket messaging.

if DEBUG:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels.layers.InMemoryChannelLayer",
        },
    }

else:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {
                "hosts": [SECURE_REDIS_URL],
                "prefix": "decode:channels",
                "capacity": 1500,
                "expiry": 60,
                "group_expiry": 86400,
            },
        },
    }


# DeCode v1.2.0 independent media security.
INSTALLED_APPS += [
    "media_security.apps.MediaSecurityConfig",
]

# DeCode v1.2.0: prevent raw HTTP client logs from exposing
# provider credentials and signed media URLs.
from security.http_logging import build_http_logging_config

LOGGING = build_http_logging_config()
