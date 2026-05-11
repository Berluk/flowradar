"""apps.py — AppConfig for the watchlist application."""

from django.apps import AppConfig


class WatchlistConfig(AppConfig):
    """Watchlist app — per-user saved ticker list, persisted in PostgreSQL."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.watchlist"
