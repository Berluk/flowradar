"""
apps.py — AppConfig for apps/ai.
"""

from django.apps import AppConfig


class AiConfig(AppConfig):
    """AI app — Gemini streaming interpretation endpoints."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.ai"
