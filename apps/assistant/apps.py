"""
apps.py — AppConfig for apps.assistant.

Registers the portfolio assistant app under the apps/ namespace so Django
resolves it as `apps.assistant` rather than just `assistant`.
"""

from django.apps import AppConfig


class AssistantConfig(AppConfig):
    """Django app config for the AI portfolio assistant domain."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.assistant"
    verbose_name = "Portfolio Assistant"
