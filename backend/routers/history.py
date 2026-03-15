"""
history.py — FastAPI router for analysis run history (SQLite-backed).

Endpoints:
  GET    /api/history              → paginated list of runs
  GET    /api/history/{id}         → single run detail
  DELETE /api/history/{id}         → delete a run record
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.db.database import get_db
from backend.models.analysis_run import AnalysisRun

router = APIRouter(prefix="/api/history", tags=["history"])


class RunSchema(BaseModel):
    """Pydantic schema for serializing an AnalysisRun record."""

    id: int
    run_at: str
    ticker: str
    mode: str
    min_dom: float
    chart_path: Optional[str] = None
    status: str
    summary_json: Optional[str] = None

    model_config = {"from_attributes": True}


def _run_to_schema(run: AnalysisRun) -> RunSchema:
    return RunSchema(
        id=run.id,
        run_at=run.run_at.isoformat() if run.run_at else "",
        ticker=run.ticker,
        mode=run.mode,
        min_dom=run.min_dom,
        chart_path=run.chart_path,
        status=run.status,
        summary_json=run.summary_json,
    )


@router.get("", response_model=list[RunSchema])
def list_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    mode: Optional[str] = Query(None, description="Filter by mode: 'main' or 'legacy'"),
    ticker: Optional[str] = Query(None, description="Filter by ticker"),
    db: Session = Depends(get_db),
) -> list[RunSchema]:
    """
    Returns paginated analysis run history.

    Args:
        page (int): Page number (1-indexed).
        page_size (int): Items per page.
        mode (str, optional): Filter by 'main' or 'legacy'.
        ticker (str, optional): Filter by ticker symbol.
        db (Session): SQLAlchemy session.

    Returns:
        list[RunSchema]: List of run records.
    """
    query = db.query(AnalysisRun).order_by(AnalysisRun.run_at.desc())
    if mode:
        query = query.filter(AnalysisRun.mode == mode)
    if ticker:
        query = query.filter(AnalysisRun.ticker == ticker.upper())
    runs = query.offset((page - 1) * page_size).limit(page_size).all()
    return [_run_to_schema(r) for r in runs]


@router.get("/{run_id}", response_model=RunSchema)
def get_run(run_id: int, db: Session = Depends(get_db)) -> RunSchema:
    """
    Returns details of a single analysis run.

    Args:
        run_id (int): Run ID.
        db (Session): SQLAlchemy session.

    Returns:
        RunSchema: Run record detail.
    """
    run = db.query(AnalysisRun).filter(AnalysisRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found.")
    return _run_to_schema(run)


@router.delete("/{run_id}")
def delete_run(run_id: int, db: Session = Depends(get_db)) -> dict:
    """
    Deletes a single analysis run record from history.

    Args:
        run_id (int): Run ID.
        db (Session): SQLAlchemy session.

    Returns:
        dict: Confirmation message.
    """
    run = db.query(AnalysisRun).filter(AnalysisRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found.")
    db.delete(run)
    db.commit()
    return {"detail": f"Run {run_id} deleted."}

