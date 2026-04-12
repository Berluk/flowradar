"""
admin.py — Django Admin registration for apps.assistant.

Registers PortfolioPosition, ChatSession, and ChatMessage so they
can be inspected and managed from /admin/.
"""

from django.contrib import admin

from .models import ChatMessage, ChatSession, PortfolioPosition


@admin.register(PortfolioPosition)
class PortfolioPositionAdmin(admin.ModelAdmin):
    """Admin interface for user portfolio positions."""

    list_display = ("id", "user", "ticker", "position_type", "quantity", "avg_cost", "opened_at")
    list_filter = ("position_type",)
    search_fields = ("ticker", "user__email", "user__username")
    ordering = ("user", "ticker")


@admin.register(ChatSession)
class ChatSessionAdmin(admin.ModelAdmin):
    """Admin interface for chat sessions."""

    list_display = ("id", "user", "title", "created_at")
    search_fields = ("user__email", "user__username", "title")
    ordering = ("-created_at",)
    readonly_fields = ("created_at",)


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    """Admin interface for individual chat messages."""

    list_display = ("id", "session", "role", "model_used", "created_at")
    list_filter = ("role", "model_used")
    search_fields = ("content", "session__user__email")
    ordering = ("-created_at",)
    readonly_fields = ("created_at",)
