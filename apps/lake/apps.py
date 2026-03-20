"""
apps.py — AppConfig for apps/lake.
"""

from django.apps import AppConfig


class LakeConfig(AppConfig):
    """Lake app — CSV upload and data lake status endpoints."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.lake"
