"""apps.py — AppConfig for the margin risk calculator application."""

from django.apps import AppConfig


class MarginConfig(AppConfig):
    """Margin app — margin call risk calculator, stateless stress testing."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.margin"
