"""
admin.py — Django Admin registration for apps.analysis.
"""

from django.contrib import admin

from .models import AnalysisRun


@admin.register(AnalysisRun)
class AnalysisRunAdmin(admin.ModelAdmin):
    """Admin interface for AnalysisRun records."""

    list_display = ("id", "ticker", "mode", "status", "min_dom", "run_at")
    list_filter = ("mode", "status", "ticker")
    search_fields = ("ticker", "summary_json", "ai_interpretation")
    ordering = ("-run_at",)
    readonly_fields = ("run_at",)

    fieldsets = (
        (
            "Run Info",
            {
                "fields": ("ticker", "mode", "min_dom", "status", "run_at"),
            },
        ),
        (
            "Output",
            {
                "fields": ("chart_path", "summary_json"),
                "classes": ("collapse",),
            },
        ),
        (
            "AI Analysis",
            {
                "fields": ("ai_interpretation",),
                "classes": ("collapse",),
            },
        ),
    )
