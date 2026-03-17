"""
analysis_run.py — SQLAlchemy model for analysis run history.

Stores only metadata — the actual DP data stays in Parquet lakes.
"""

import datetime
from sqlalchemy import Column, Integer, String, Float, DateTime, Text
from backend.db.database import Base


class AnalysisRun(Base):
    """Metadata record for a single analysis execution."""

    __tablename__ = "analysis_runs"

    id = Column(Integer, primary_key=True, index=True)
    run_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    ticker = Column(String(16), nullable=False, index=True)
    mode = Column(String(16), nullable=False)          # "main" | "legacy"
    min_dom = Column(Float, default=15.0, nullable=False)
    chart_path = Column(String(512), nullable=True)    # relative path served by /api/charts/
    status = Column(String(16), default="pending")     # "pending" | "done" | "error"
    summary_json = Column(Text, nullable=True)         # JSON blob of 20D summary metrics
    ai_interpretation = Column(Text, nullable=True)    # Gemini AI analysis text

