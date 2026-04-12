"""
models.py — Django ORM models for analysis run history and AI feedback loop.

Migrated from backend/models/analysis_run.py (SQLAlchemy).
Stores only run metadata — the actual DP data stays in Parquet lakes.

Schema is backward-compatible with the SQLite `analysis_runs` table so that
scripts/migrate_sqlite_to_pg.py can copy rows without column renaming.

AnalysisFeedback is the labeled dataset for future ML training.
Every AI analysis call is recorded here; forward returns are backfilled
automatically by the backfill_forward_returns management command.
"""

from django.db import models


class AnalysisRun(models.Model):
    """Metadata record for a single analysis execution."""

    MODE_MAIN = "main"
    MODE_BETA = "beta"
    MODE_CHOICES = [
        (MODE_MAIN, "Main"),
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


class AnalysisFeedback(models.Model):
    """
    Labeled record for every AI analysis call — the future ML training dataset.

    Created automatically when Gemini (or any LLM) produces an interpretation.
    Forward returns (forward_5d, forward_10d, forward_20d) and was_correct
    are backfilled by the backfill_forward_returns management command.
    """

    REGIME_ACCUMULATION = "ACCUMULATION"
    REGIME_DISTRIBUTION = "DISTRIBUTION"
    REGIME_NEUTRAL = "NEUTRAL"
    REGIME_CHOICES = [
        (REGIME_ACCUMULATION, "Accumulation"),
        (REGIME_DISTRIBUTION, "Distribution"),
        (REGIME_NEUTRAL, "Neutral"),
    ]

    VERDICT_BULLISH = "bullish"
    VERDICT_BEARISH = "bearish"
    VERDICT_NEUTRAL = "neutral"
    VERDICT_CHOICES = [
        (VERDICT_BULLISH, "Bullish"),
        (VERDICT_BEARISH, "Bearish"),
        (VERDICT_NEUTRAL, "Neutral"),
    ]

    MODEL_GEMINI = "gemini"
    MODEL_LOCAL = "local-llm"
    MODEL_CLAUDE = "claude"
    MODEL_CHOICES = [
        (MODEL_GEMINI, "Gemini"),
        (MODEL_LOCAL, "Local LLM"),
        (MODEL_CLAUDE, "Claude"),
    ]

    ANALYSIS_TYPE_DP = "dark_pool"
    ANALYSIS_TYPE_OI = "oi_swing"
    ANALYSIS_TYPE_ASSISTANT = "assistant"
    ANALYSIS_TYPE_CHOICES = [
        (ANALYSIS_TYPE_DP, "Dark Pool"),
        (ANALYSIS_TYPE_OI, "OI Swing"),
        (ANALYSIS_TYPE_ASSISTANT, "Assistant"),
    ]

    # Core identification
    ticker = models.CharField(max_length=16, db_index=True)
    analysis_date = models.DateField(db_index=True)
    analysis_type = models.CharField(
        max_length=16,
        choices=ANALYSIS_TYPE_CHOICES,
        default=ANALYSIS_TYPE_DP,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    # Signal context at the time of analysis
    regime = models.CharField(max_length=16, choices=REGIME_CHOICES, db_index=True)
    # Normalised signal strength: e.g. cvd_block_20d / dynamic_noise_floor,
    # capped at [-10, 10]. Positive = accumulation bias, negative = distribution.
    regime_score = models.FloatField(null=True, blank=True)
    # Consecutive sessions the current regime has held (from summary_json)
    regime_streak = models.IntegerField(null=True, blank=True)

    # AI output
    ai_verdict = models.CharField(max_length=16, choices=VERDICT_CHOICES)
    ai_model = models.CharField(max_length=32, choices=MODEL_CHOICES, default=MODEL_GEMINI)
    # Full Gemini interpretation text — stored for training signal sentiment / quality
    ai_interpretation = models.TextField(null=True, blank=True)
    # Optional link to the AnalysisRun that triggered this feedback record
    analysis_run = models.ForeignKey(
        AnalysisRun,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="feedback_records",
    )

    # Raw feature snapshot at time of analysis — the ML feature vector
    # JSON blob of whale_pool_feed summary metrics (CVD, block vol, noise floor, etc.)
    summary_json = models.TextField(null=True, blank=True)
    # JSON blob of VolumeProfilePayload (POC, bars, date_range) if VP was sent with the request
    volume_profile_json = models.TextField(null=True, blank=True)

    # Forward returns — backfilled by management command (null until available)
    forward_5d = models.FloatField(null=True, blank=True)
    forward_10d = models.FloatField(null=True, blank=True)
    forward_20d = models.FloatField(null=True, blank=True)

    # Ground truth — set after forward_10d is filled
    # True  = regime direction matched forward_10d price direction
    # False = regime direction was wrong
    # None  = not yet evaluated
    was_correct = models.BooleanField(null=True, blank=True, db_index=True)

    class Meta:
        db_table = "analysis_feedback"
        ordering = ["-created_at"]
        verbose_name = "Analysis Feedback"
        verbose_name_plural = "Analysis Feedback"
        indexes = [
            models.Index(fields=["ticker", "analysis_date"]),
            models.Index(fields=["regime", "was_correct"]),
        ]

    def __str__(self) -> str:
        correct = {True: "✓", False: "✗", None: "?"}[self.was_correct]
        return (
            f"{correct} [{self.analysis_type}] {self.ticker} "
            f"@ {self.analysis_date} | {self.regime} | {self.ai_model}"
        )
