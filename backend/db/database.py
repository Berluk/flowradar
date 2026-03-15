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
    """Creates all tables on startup."""
    from backend.models.analysis_run import AnalysisRun  # noqa: F401 — import needed for metadata
    Base.metadata.create_all(bind=engine)

