"""
admin.py — Django Admin registration for apps.accounts.
"""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """Admin interface for FlowRadar User accounts."""

    list_display = (
        "id",
        "email",
        "username",
        "plan_tier",
        "is_beta_tester",
        "is_staff",
        "is_active",
        "date_joined",
    )
    list_filter = ("plan_tier", "is_beta_tester", "is_staff", "is_active")
    search_fields = ("email", "username")
    ordering = ("-date_joined",)

    # Add FlowRadar fields to the standard UserAdmin fieldsets
    fieldsets = [
        *BaseUserAdmin.fieldsets,
        ("FlowRadar", {"fields": ("plan_tier", "is_beta_tester")}),
    ]
    add_fieldsets = [
        *BaseUserAdmin.add_fieldsets,
        ("FlowRadar", {"fields": ("plan_tier", "is_beta_tester")}),
    ]
