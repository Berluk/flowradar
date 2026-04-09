"""
production.py — Production overrides for FlowRadar Django settings.

Active when: DJANGO_SETTINGS_MODULE=flowradar.settings.production
All secrets MUST be supplied via environment variables — never hardcoded.
"""

from .base import *  # noqa: F403
from .base import env

# ── Debug — NEVER True in production ─────────────────────────────────────────
DEBUG = False

# ── Hosts ─────────────────────────────────────────────────────────────────────
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS")

# ── Database — PostgreSQL via DATABASE_URL ────────────────────────────────────
DATABASES = {
    "default": env.db("DATABASE_URL"),
}

# ── Security ──────────────────────────────────────────────────────────────────
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# ── Static files — WhiteNoise with compression + caching ─────────────────────
STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"

# ── Logging — structured JSON for production log aggregators ─────────────────
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {
            "()": "django.utils.log.ServerFormatter",
            "format": '{"time": "%(asctime)s", "level": "%(levelname)s", "message": "%(message)s"}',
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "WARNING",
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}
