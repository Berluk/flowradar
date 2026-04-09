"""apps.py — Django AppConfig for the accounts application."""

from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Configuration for the accounts Django app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounts"
    verbose_name = "Accounts"
