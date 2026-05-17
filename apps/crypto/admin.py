"""
admin.py — Django Admin registration for apps.crypto.

Registers CryptoSession, CryptoSessionFile, and CryptoMessage so they
can be inspected from /admin/.
"""

from django.contrib import admin

from .models import CryptoMessage, CryptoSession, CryptoSessionFile


@admin.register(CryptoSession)
class CryptoSessionAdmin(admin.ModelAdmin):
    """Admin interface for crypto conversation sessions."""

    list_display = ("id", "user", "title", "created_at", "updated_at")
    list_filter = ("created_at",)
    search_fields = ("title", "user__email", "user__username")
    ordering = ("-updated_at",)
    readonly_fields = ("created_at", "updated_at", "market_snapshot")


@admin.register(CryptoSessionFile)
class CryptoSessionFileAdmin(admin.ModelAdmin):
    """Admin interface for uploaded documents."""

    list_display = ("id", "session", "file_name", "file_format", "file_size_kb", "uploaded_at")
    list_filter = ("file_format",)
    search_fields = ("file_name",)
    ordering = ("-uploaded_at",)


@admin.register(CryptoMessage)
class CryptoMessageAdmin(admin.ModelAdmin):
    """Admin interface for individual conversation turns."""

    list_display = ("id", "session", "role", "model_used", "created_at")
    list_filter = ("role", "model_used")
    search_fields = ("content",)
    ordering = ("-created_at",)
