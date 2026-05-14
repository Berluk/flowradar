"""
admin.py — Django Admin registrations for apps.earnings.
"""

from django.contrib import admin

from apps.earnings.models import EarningsAnalysis, EarningsReport, EarningsReportFile


@admin.register(EarningsReport)
class EarningsReportAdmin(admin.ModelAdmin):
    """Admin view for EarningsReport."""

    list_display = (
        "ticker",
        "company_name",
        "period",
        "report_type",
        "status",
        "user",
        "uploaded_at",
    )
    list_filter = ("status", "report_type")
    search_fields = ("ticker", "company_name", "user__email")
    ordering = ("-uploaded_at",)


@admin.register(EarningsReportFile)
class EarningsReportFileAdmin(admin.ModelAdmin):
    """Admin view for EarningsReportFile."""

    list_display = ("file_name", "file_format", "file_size_kb", "report", "uploaded_at")
    list_filter = ("file_format",)
    search_fields = ("file_name",)
    ordering = ("uploaded_at",)


@admin.register(EarningsAnalysis)
class EarningsAnalysisAdmin(admin.ModelAdmin):
    """Admin view for EarningsAnalysis."""

    list_display = ("report", "sentiment", "created_at", "updated_at")
    list_filter = ("sentiment",)
    ordering = ("-created_at",)
