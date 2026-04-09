"""
admin.py — Django Admin registration for apps.analysis.
"""

from django.contrib import admin

from .models import AnalysisFeedback, AnalysisRun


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


@admin.register(AnalysisFeedback)
class AnalysisFeedbackAdmin(admin.ModelAdmin):
    """Admin interface for AnalysisFeedback — the ML training dataset."""

    list_display = (
        "id",
        "ticker",
        "analysis_date",
        "analysis_type",
        "regime",
        "regime_streak",
        "ai_verdict",
        "ai_model",
        "forward_5d",
        "forward_10d",
        "was_correct",
        "created_at",
    )
    list_filter = ("analysis_type", "regime", "ai_verdict", "ai_model", "was_correct")
    search_fields = ("ticker",)
    ordering = ("-created_at",)
    readonly_fields = ("created_at",)
    date_hierarchy = "analysis_date"

    fieldsets = (
        (
            "Identification",
            {
                "fields": (
                    "ticker",
                    "analysis_date",
                    "analysis_type",
                    "analysis_run",
                    "created_at",
                ),
            },
        ),
        (
            "Signal Context",
            {
                "fields": ("regime", "regime_score", "regime_streak"),
            },
        ),
        (
            "AI Output",
            {
                "fields": ("ai_verdict", "ai_model"),
            },
        ),
        (
            "Forward Returns (backfilled)",
            {
                "fields": ("forward_5d", "forward_10d", "forward_20d", "was_correct"),
            },
        ),
    )
