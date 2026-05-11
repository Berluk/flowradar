"""admin.py — Django Admin registration for WatchlistItem."""

from django.contrib import admin

from .models import WatchlistItem


@admin.register(WatchlistItem)
class WatchlistItemAdmin(admin.ModelAdmin):
    list_display = ["user", "sym", "name", "sector", "added_at"]
    list_filter = ["sector"]
    search_fields = ["sym", "user__email", "user__username"]
    ordering = ["user", "added_at"]
