"""
apps.py — AppConfig for apps.crypto.

Registers the crypto tokenization assistant app under the apps/ namespace.
"""

from django.apps import AppConfig


class CryptoConfig(AppConfig):
    """Django app config for the RWA / tokenization assistant domain."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.crypto"
    verbose_name = "Crypto Tokenization Assistant"
