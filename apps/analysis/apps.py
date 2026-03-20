"""
apps.py — AppConfig for apps.analysis.

Registers the analysis app under the apps/ namespace so Django resolves it
as `apps.analysis` rather than just `analysis`.
"""

from django.apps import AppConfig


class AnalysisConfig(AppConfig):
    """Django app config for the analysis domain."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.analysis"
    verbose_name = "Analysis"
