"""
models.py — Django ORM model for analysis run history.

Migrated from backend/models/analysis_run.py (SQLAlchemy).
Stores only run metadata — the actual DP data stays in Parquet lakes.

Schema is backward-compatible with the SQLite `analysis_runs` table so that
scripts/migrate_sqlite_to_pg.py can copy rows without column renaming.
"""

from django.db import models


class AnalysisRun(models.Model):
    """Metadata record for a single analysis execution."""

    MODE_MAIN = "main"
    MODE_LEGACY = "legacy"
    MODE_BETA = "beta"
    MODE_CHOICES = [
        (MODE_MAIN, "Main"),
        (MODE_LEGACY, "Legacy"),
        (MODE_BETA, "Beta"),
    ]

    STATUS_PENDING = "pending"
    STATUS_DONE = "done"
    STATUS_ERROR = "error"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_DONE, "Done"),
        (STATUS_ERROR, "Error"),
    ]

    run_at = models.DateTimeField(auto_now_add=True, db_index=True)
    ticker = models.CharField(max_length=16, db_index=True)
    mode = models.CharField(max_length=16, choices=MODE_CHOICES, default=MODE_MAIN)
    min_dom = models.FloatField(default=15.0)
    # Relative path served at /api/charts/<mode>/<filename>
    chart_path = models.CharField(max_length=512, blank=True, null=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING)
    # JSON blob of 20-day summary metrics produced by whale_pool_feed.py
    summary_json = models.TextField(blank=True, null=True)
    # Gemini AI analysis text (populated by /api/ai/save/<id>)
    ai_interpretation = models.TextField(blank=True, null=True)

    class Meta:
        db_table = "analysis_runs"
        ordering = ["-run_at"]
        verbose_name = "Analysis Run"
        verbose_name_plural = "Analysis Runs"

    def __str__(self) -> str:
        return f"[{self.mode}] {self.ticker} @ {self.run_at:%Y-%m-%d %H:%M} ({self.status})"
