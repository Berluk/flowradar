"""
development.py — Development overrides for FlowRadar Django settings.

Active when: DJANGO_SETTINGS_MODULE=flowradar.settings.development
"""

from .base import *  # noqa: F403
from .base import env

# ── Debug ─────────────────────────────────────────────────────────────────────
DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "0.0.0.0"]

# ── Database — local PostgreSQL (flowradar_dev) ───────────────────────────────
DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default="postgresql://localhost/flowradar_dev",
    )
}

# ── Email — console backend in development ────────────────────────────────────
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# ── Logging — verbose in development ─────────────────────────────────────────
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{levelname}] {asctime} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "apps": {
            "handlers": ["console"],
            "level": "DEBUG",
            "propagate": False,
        },
    },
}
