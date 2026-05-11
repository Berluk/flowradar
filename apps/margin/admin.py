"""admin.py — Django Admin registration for margin models."""

from django.contrib import admin

from .models import MarginAccount, MarginPosition


class MarginPositionInline(admin.TabularInline):
    model = MarginPosition
    extra = 0
    fields = ["ticker", "position_type", "quantity", "current_price", "mm_rate", "notes"]


@admin.register(MarginAccount)
class MarginAccountAdmin(admin.ModelAdmin):
    list_display = ["user", "name", "elv", "cash", "updated_at"]
    search_fields = ["user__email", "user__username", "name"]
    ordering = ["-updated_at"]
    inlines = [MarginPositionInline]


@admin.register(MarginPosition)
class MarginPositionAdmin(admin.ModelAdmin):
    list_display = ["account", "ticker", "position_type", "quantity", "current_price", "mm_rate"]
    list_filter = ["position_type"]
    search_fields = ["ticker", "account__user__email"]
    ordering = ["account", "ticker"]
