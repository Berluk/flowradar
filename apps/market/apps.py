"""
apps.py — AppConfig for apps/market.
"""

from django.apps import AppConfig


class MarketConfig(AppConfig):
    """Market app — real-time market index quotes."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.market"
