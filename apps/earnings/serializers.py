"""
serializers.py — DRF serializers for apps.earnings.

Serializers:
  EarningsReportFileSerializer    — read-only (id, file_name, file_format, file_size_kb, uploaded_at)
  EarningsReportSerializer        — read-only, nested files
  EarningsReportCreateSerializer  — write (ticker, company_name, period, report_type)
  EarningsAnalysisSerializer      — read-only
  EarningsChatMessageSerializer   — read-only
  EarningsChatSessionSerializer   — read-only, nested messages
  EarningsChatRequestSerializer   — write (message field only)
"""

from rest_framework import serializers

from apps.earnings.models import (
    EarningsAnalysis,
    EarningsChatMessage,
    EarningsChatSession,
    EarningsReport,
    EarningsReportFile,
)


class EarningsReportFileSerializer(serializers.ModelSerializer):
    """Read-only representation of a single uploaded file."""

    class Meta:
        model = EarningsReportFile
        fields = ["id", "file_name", "file_format", "file_size_kb", "uploaded_at"]
        read_only_fields = fields


class EarningsAnalysisSerializer(serializers.ModelSerializer):
    """Read-only representation of an earnings analysis result."""

    class Meta:
        model = EarningsAnalysis
        fields = ["id", "ai_summary", "key_metrics", "sentiment", "created_at", "updated_at"]
        read_only_fields = fields


class EarningsReportSerializer(serializers.ModelSerializer):
    """Full read-only representation of a report, including nested files and analysis."""

    files = EarningsReportFileSerializer(many=True, read_only=True)
    analysis = EarningsAnalysisSerializer(read_only=True)

    class Meta:
        model = EarningsReport
        fields = [
            "id",
            "ticker",
            "company_name",
            "period",
            "report_type",
            "uploaded_at",
            "status",
            "files",
            "analysis",
        ]
        read_only_fields = fields


class EarningsReportCreateSerializer(serializers.ModelSerializer):
    """Write serializer for creating a new EarningsReport.

    Files are handled separately at the view layer via request.FILES.getlist().
    """

    class Meta:
        model = EarningsReport
        fields = ["ticker", "company_name", "period", "report_type"]

    def validate_ticker(self, value: str) -> str:
        """Normalise ticker to uppercase.

        Args:
            value (str): Raw ticker input.

        Returns:
            str: Uppercase ticker.
        """
        return value.upper().strip()


class EarningsChatMessageSerializer(serializers.ModelSerializer):
    """Read-only representation of a single chat message."""

    class Meta:
        model = EarningsChatMessage
        fields = ["id", "role", "content", "created_at"]
        read_only_fields = fields


class EarningsChatSessionSerializer(serializers.ModelSerializer):
    """Read-only representation of a chat session with nested messages."""

    messages = EarningsChatMessageSerializer(many=True, read_only=True)

    class Meta:
        model = EarningsChatSession
        fields = ["id", "report_id", "created_at", "messages"]
        read_only_fields = fields


class EarningsChatRequestSerializer(serializers.Serializer):
    """Write serializer for a single chat turn request."""

    message = serializers.CharField(
        allow_blank=False,
        trim_whitespace=True,
        help_text="User's follow-up question about the earnings report.",
    )
