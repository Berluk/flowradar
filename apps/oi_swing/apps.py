"""
apps.py — AppConfig for apps/oi_swing.
"""

from django.apps import AppConfig


class OiSwingConfig(AppConfig):
    """OI Swing app — OI scanner + Gemini analysis endpoints."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.oi_swing"
