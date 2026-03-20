"""
analysis_beta.py — FastAPI router for Beta analysis via SSE.

Endpoints:
  GET /api/analysis/beta/run      — stream analyze_quantamental_flow_beta()
  GET /api/analysis/beta/validate — stream validate_cvd_predictiveness()
  GET /api/analysis/beta/compare  — JSON diff Main vs Beta metrics for a ticker

SSE event schema (identical to main):
  event: "log"       → data: plain text line from stdout
  event: "done"      → data: JSON { chart_url, run_id, status, audit_json }
  event: "error"     → data: error message string
  event: "validator" → data: JSON array of correlation results (validate endpoint)
"""

from __future__ import annotations

import datetime
import json
import os
from collections.abc import AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from backend.db.database import get_db
from backend.models.analysis_run import AnalysisRun
from backend.services import whale_beta_service

router = APIRouter(prefix="/api/analysis/beta", tags=["analysis-beta"])


async def _stream_beta_analysis(
    ticker: str,
    min_dom: float,
    lang: str,
    db: Session,
) -> AsyncGenerator[dict, None]:
    """
    Internal SSE generator for beta analysis.

    Args:
        ticker (str): Stock ticker symbol.
        min_dom (float): Dominance threshold.
        lang (str): Output language for interpretation lines ('en' or 'pl').
        db (Session): SQLAlchemy session.

    Yields:
        dict: SSE event dicts.
    """
    run = AnalysisRun(
        ticker=ticker.upper(),
        mode="beta",
        min_dom=min_dom,
        status="pending",
        run_at=datetime.datetime.now(datetime.UTC),
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    error_occurred = False
    try:
        async for line in whale_beta_service.run_analysis_stream(
            ticker, min_dom=min_dom, lang=lang
        ):
            yield {"event": "log", "data": line}
    except Exception as exc:
        yield {"event": "error", "data": str(exc)}
        error_occurred = True

    chart_rel = whale_beta_service.get_latest_chart(ticker)
    chart_url = f"/api/charts/beta/{os.path.basename(chart_rel)}" if chart_rel else None
    audit_json = whale_beta_service.get_last_audit_json()

    run.status = "error" if error_occurred else "done"
    run.chart_path = chart_url
    if not error_occurred:
        run.summary_json = whale_beta_service.build_summary_json(ticker, min_dom)
    db.commit()

    yield {
        "event": "done",
        "data": json.dumps(
            {
                "run_id": run.id,
                "ticker": ticker.upper(),
                "chart_url": chart_url,
                "status": run.status,
                "audit_json": audit_json,
                "mode": "beta",
            }
        ),
    }


@router.get("/run")
async def run_beta_analysis(
    ticker: str = Query(..., description="Stock ticker symbol, e.g. NVDA"),
    min_dom: float = Query(15.0, ge=0.0, le=100.0, description="Min DP dominance % threshold"),
    lang: str = Query("en", description="Output language for interpretation lines ('en' or 'pl')"),
    db: Session = Depends(get_db),
) -> EventSourceResponse:
    """
    SSE endpoint: runs whale_pool_feed_beta.analyze_quantamental_flow_beta().

    Streams stdout line-by-line, then emits a 'done' event with chart URL
    and data quality audit JSON.
    """
    return EventSourceResponse(_stream_beta_analysis(ticker, min_dom, lang=lang, db=db))


@router.get("/validate")
async def run_beta_validator(
    min_sessions: int = Query(10, ge=3, le=100, description="Min sessions per ticker"),
    min_adv_usd: float = Query(
        1_000_000.0, ge=0.0, description="Min avg daily DP value USD (filters penny stocks)"
    ),
    top_n: int = Query(50, ge=5, le=200, description="Top N tickers to return"),
) -> EventSourceResponse:
    """
    SSE endpoint: runs validate_cvd_predictiveness() cross-sectional validator.

    Zero external API calls — uses VWAP proxy from lake (T+1 already in parquet).
    Streams stdout progress, then emits 'validator' event with correlation
    results as a JSON array for the Beta UI table.
    """

    async def _stream() -> AsyncGenerator[dict, None]:
        async for line in whale_beta_service.run_validator_stream(
            min_sessions=min_sessions,
            min_adv_usd=min_adv_usd,
            top_n=top_n,
        ):
            if line.startswith("__VALIDATOR_RESULT__"):
                payload = line.replace("__VALIDATOR_RESULT__", "")
                yield {"event": "validator", "data": payload}
            else:
                yield {"event": "log", "data": line}
        yield {"event": "done", "data": json.dumps({"status": "done"})}

    return EventSourceResponse(_stream())


@router.get("/compare")
async def compare_main_vs_beta(
    ticker: str = Query(..., description="Stock ticker symbol, e.g. NVDA"),
) -> dict:
    """
    Returns a JSON comparison of Main vs Beta key metrics for a ticker.

    Computes without charts/stdout — fast synchronous response.
    Shows exactly WHERE and HOW MUCH Beta differs from Main for this ticker.

    Returns:
        dict: { ticker, adv_usd, main_floor, beta_floor, floor_ratio,
                main_cvd_intraday, beta_cvd_intraday, cvd_diff_pct,
                affected: bool, reason: str }
    """
    try:
        result = await whale_beta_service.compute_compare_metrics(ticker.upper())
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
