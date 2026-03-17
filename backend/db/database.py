"""
database.py — SQLite connection for analysis run history metadata.

Only stores run metadata — Parquet lakes remain the source of truth for DP data.
"""

import os
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

DB_URL = os.getenv("DB_URL", "sqlite:///./whale_history.db")

engine = create_engine(DB_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI dependency: yields a SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """
    Creates all tables on startup and applies lightweight SQLite migrations.

    SQLAlchemy's create_all() only creates tables that don't exist yet — it
    never adds columns to existing tables. Any new column added to a model
    must be handled here with an explicit ALTER TABLE ... ADD COLUMN statement.
    The statement is guarded by a try/except so it's safe to run on every startup
    (SQLite raises OperationalError: 'duplicate column name' if the column exists).
    """
    from backend.models.analysis_run import AnalysisRun  # noqa: F401 — needed for metadata
    Base.metadata.create_all(bind=engine)

    # ── Schema migrations (idempotent) ──────────────────────────────────────
    with engine.connect() as conn:
        migrations = [
            "ALTER TABLE analysis_runs ADD COLUMN ai_interpretation TEXT",
        ]
        for sql in migrations:
            try:
                conn.execute(__import__("sqlalchemy").text(sql))
                conn.commit()
            except Exception:
                # Column already exists — safe to ignore
                pass

