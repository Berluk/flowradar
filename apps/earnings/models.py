"""
models.py — Django ORM models for the Earnings Analyzer feature.

Five models:
  EarningsReport       — container (one per ticker/period analysis session)
  EarningsReportFile   — one row per uploaded file (FK to EarningsReport)
  EarningsAnalysis     — extracted text + AI summary + key metrics
  EarningsChatSession  — groups messages from a single conversation
  EarningsChatMessage  — individual turns (user / assistant) within a session
"""

from django.conf import settings
from django.db import models


class EarningsReport(models.Model):
    """Container for a single earnings analysis session (one ticker/period).

    Multiple files can be attached to a single report via EarningsReportFile.
    """

    QUARTERLY = "quarterly"
    ANNUAL = "annual"
    OTHER = "other"
    REPORT_TYPE_CHOICES = [
        (QUARTERLY, "Quarterly"),
        (ANNUAL, "Annual"),
        (OTHER, "Other"),
    ]

    PENDING = "pending"
    PROCESSING = "processing"
    DONE = "done"
    ERROR = "error"
    STATUS_CHOICES = [
        (PENDING, "Pending"),
        (PROCESSING, "Processing"),
        (DONE, "Done"),
        (ERROR, "Error"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="earnings_reports",
    )
    ticker = models.CharField(max_length=10, db_index=True)
    company_name = models.CharField(max_length=255)
    period = models.CharField(max_length=20)
    report_type = models.CharField(
        max_length=10,
        choices=REPORT_TYPE_CHOICES,
        default=QUARTERLY,
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default=PENDING,
    )

    class Meta:
        db_table = "earnings_reports"
        ordering = ["-uploaded_at"]

    def __str__(self) -> str:
        return f"{self.ticker} {self.period} ({self.report_type})"


class EarningsReportFile(models.Model):
    """A single uploaded file attached to an EarningsReport.

    One EarningsReport may have multiple EarningsReportFile rows
    (e.g. press release PDF + supplemental XLSX + transcript TXT).
    """

    PDF = "pdf"
    XLSX = "xlsx"
    CSV = "csv"
    DOCX = "docx"
    TXT = "txt"
    FILE_FORMAT_CHOICES = [
        (PDF, "PDF"),
        (XLSX, "XLSX"),
        (CSV, "CSV"),
        (DOCX, "DOCX"),
        (TXT, "TXT"),
    ]

    report = models.ForeignKey(
        EarningsReport,
        on_delete=models.CASCADE,
        related_name="files",
    )
    file_name = models.CharField(max_length=255)
    file_path = models.CharField(max_length=512)
    file_format = models.CharField(max_length=4, choices=FILE_FORMAT_CHOICES)
    file_size_kb = models.IntegerField()
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "earnings_report_files"
        ordering = ["uploaded_at"]

    def __str__(self) -> str:
        return f"{self.file_name} ({self.file_format})"


class EarningsAnalysis(models.Model):
    """AI analysis result for a single EarningsReport.

    One-to-one with EarningsReport. Created when the user triggers analysis.
    Holds the raw extracted text, AI narrative summary, structured key metrics,
    and the overall sentiment verdict.
    """

    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"
    UNKNOWN = "unknown"
    SENTIMENT_CHOICES = [
        (BULLISH, "Bullish"),
        (BEARISH, "Bearish"),
        (NEUTRAL, "Neutral"),
        (UNKNOWN, "Unknown"),
    ]

    report = models.OneToOneField(
        EarningsReport,
        on_delete=models.CASCADE,
        related_name="analysis",
    )
    raw_text = models.TextField()
    ai_summary = models.TextField(blank=True, default="")
    key_metrics = models.JSONField(default=dict)
    token_usage = models.JSONField(default=dict, blank=True)
    sentiment = models.CharField(
        max_length=10,
        choices=SENTIMENT_CHOICES,
        default=UNKNOWN,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "earnings_analyses"

    def __str__(self) -> str:
        return f"Analysis for {self.report} — {self.sentiment}"


class EarningsChatSession(models.Model):
    """A single multi-turn conversation about an EarningsReport.

    One report may have multiple sessions (e.g. across different days).
    The active session is the most recently created one.
    """

    report = models.ForeignKey(
        EarningsReport,
        on_delete=models.CASCADE,
        related_name="chat_sessions",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="earnings_chat_sessions",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "earnings_chat_sessions"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Session {self.pk} for {self.report}"


class EarningsChatMessage(models.Model):
    """A single turn within an EarningsChatSession.

    Role is either 'user' or 'assistant' — mirrors the Anthropic SDK convention.
    """

    USER = "user"
    ASSISTANT = "assistant"
    ROLE_CHOICES = [
        (USER, "User"),
        (ASSISTANT, "Assistant"),
    ]

    session = models.ForeignKey(
        EarningsChatSession,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    role = models.CharField(max_length=9, choices=ROLE_CHOICES)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "earnings_chat_messages"
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"{self.role}: {self.content[:60]}"
