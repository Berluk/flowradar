"""
models.py — Custom User model for FlowRadar.

Extends Django's AbstractUser to add FlowRadar-specific fields:
  - plan_tier: subscription tier (free | pro | analyst)
  - is_beta_tester: flag for beta feature access

⚠️ AUTH_USER_MODEL = "accounts.User" MUST be set in settings BEFORE first migration.
"""

from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """FlowRadar user — extends AbstractUser with subscription and beta fields."""

    PLAN_FREE = "free"
    PLAN_PRO = "pro"
    PLAN_ANALYST = "analyst"
    PLAN_CHOICES = [
        (PLAN_FREE, "Free"),
        (PLAN_PRO, "Pro"),
        (PLAN_ANALYST, "Analyst"),
    ]

    plan_tier: models.CharField = models.CharField(
        max_length=32,
        choices=PLAN_CHOICES,
        default=PLAN_FREE,
        help_text="Subscription plan tier.",
    )
    is_beta_tester: models.BooleanField = models.BooleanField(
        default=False,
        help_text="Grants access to experimental beta features.",
    )

    class Meta:
        db_table = "accounts_users"
        verbose_name = "User"
        verbose_name_plural = "Users"

    def __str__(self) -> str:
        return f"{self.email} ({self.plan_tier})"
