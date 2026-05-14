"""
apps.py — Django app configuration for apps.earnings.
"""

from django.apps import AppConfig


class EarningsConfig(AppConfig):
    """Application config for the Earnings Analyzer feature."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.earnings"
