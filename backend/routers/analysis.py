"""
analysis.py — FastAPI router for running whale analysis (Main + Legacy) via SSE.

SSE event schema:
  event: "log"    → data: plain text line from stdout
  event: "done"   → data: JSON { chart_url, run_id, status }
  event: "error"  → data: error message string
"""

from __future__ import annotations

import datetime
import json
import os
from collections.abc import AsyncGenerator

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from backend.db.database import get_db
from backend.models.analysis_run import AnalysisRun
from backend.services import whale_legacy_service, whale_main_service

router = APIRouter(prefix="/api/analysis", tags=["analysis"])


async def _stream_analysis(
    ticker: str,
    min_dom: float,
    mode: str,
    db: Session,
) -> AsyncGenerator[dict, None]:
    """
    Internal generator that streams analysis output and saves metadata to SQLite.

    Args:
        ticker (str): Stock ticker symbol.
        min_dom (float): Dominance threshold.
        mode (str): 'main' or 'legacy'.
        db (Session): SQLAlchemy session.

    Yields:
        dict: SSE event dicts with 'event' and 'data' keys.
    """
    service = whale_main_service if mode == "main" else whale_legacy_service

    # Create pending DB record
    run = AnalysisRun(
        ticker=ticker.upper(),
        mode=mode,
        min_dom=min_dom,
        status="pending",
        run_at=datetime.datetime.now(datetime.UTC),
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    error_occurred = False
    try:
        async for line in service.run_analysis_stream(ticker, min_dom=min_dom):
            yield {"event": "log", "data": line}
    except Exception as exc:
        yield {"event": "error", "data": str(exc)}
        error_occurred = True

    # Resolve chart path
    chart_rel = service.get_latest_chart(ticker)
    chart_url = f"/api/charts/{mode}/{os.path.basename(chart_rel)}" if chart_rel else None

    # Finalize DB record
    run.status = "error" if error_occurred else "done"
    run.chart_path = chart_url
    summary_json: str | None = None
    if not error_occurred and mode == "main":
        summary_json = whale_main_service.build_summary_json(ticker, min_dom)
        run.summary_json = summary_json
    db.commit()

    yield {
        "event": "done",
        "data": json.dumps(
            {
                "run_id": run.id,
                "ticker": ticker.upper(),
                "chart_url": chart_url,
                "status": run.status,
                "summary_json": summary_json,
            }
        ),
    }


@router.get("/run/main")
async def run_main_analysis(
    ticker: str = Query(..., description="Stock ticker symbol, e.g. NVDA"),
    min_dom: float = Query(15.0, ge=0.0, le=100.0, description="Min DP dominance % threshold"),
    db: Session = Depends(get_db),
) -> EventSourceResponse:
    """
    SSE endpoint: runs whale_pool_feed.analyze_quantamental_flow().

    Streams stdout line-by-line, then emits a 'done' event with chart URL.
    """
    return EventSourceResponse(_stream_analysis(ticker, min_dom, mode="main", db=db))


@router.get("/run/legacy")
async def run_legacy_analysis(
    ticker: str = Query(..., description="Stock ticker symbol, e.g. NVDA"),
    min_dom: float = Query(15.0, ge=0.0, le=100.0, description="Min DP dominance % threshold"),
    db: Session = Depends(get_db),
) -> EventSourceResponse:
    """
    SSE endpoint: runs whale_pool_feed_legacy.analyze_quantamental_flow().

    Streams stdout line-by-line, then emits a 'done' event with chart URL.
    """
    return EventSourceResponse(_stream_analysis(ticker, min_dom, mode="legacy", db=db))
