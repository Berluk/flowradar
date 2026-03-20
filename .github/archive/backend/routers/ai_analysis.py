"""
ai_analysis.py — FastAPI router for streaming Gemini AI interpretation.

Endpoints:
    POST /api/ai/interpret  — streams AI analysis via SSE
    PATCH /api/ai/save/{run_id} — persists finished interpretation to DB
"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from backend.db.database import get_db
from backend.models.analysis_run import AnalysisRun
from backend.services import gemini_service

router = APIRouter(prefix="/api/ai", tags=["ai"])


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------


class AiInterpretRequest(BaseModel):
    """Payload for AI interpretation request."""

    ticker: str = Field(..., description="Stock ticker symbol, e.g. NVDA")
    summary_json: str = Field(..., description="Full JSON summary from whale_pool_feed analysis")
    raw_logs: list[str] = Field(default_factory=list, description="Raw terminal output lines")
    locale: str = Field(
        default="en", description="Response language: 'en' (English) or 'pl' (Polish)"
    )


class AiSaveRequest(BaseModel):
    """Payload for saving finished AI interpretation to DB."""

    ai_interpretation: str = Field(..., description="Full AI-generated text to persist")


# ---------------------------------------------------------------------------
# SSE stream generator
# ---------------------------------------------------------------------------


async def _stream_interpretation(
    ticker: str,
    summary_json: str,
    raw_logs: list[str],
    locale: str = "en",
) -> AsyncGenerator[dict, None]:
    """
    Async generator that wraps gemini_service and maps chunks to SSE events.

    Args:
        ticker (str): Stock ticker symbol.
        summary_json (str): Full analysis summary JSON string.
        raw_logs (list[str]): Raw terminal log lines to filter and send.
        locale (str): Response language — 'en' or 'pl'.

    Yields:
        dict: SSE event dicts — event='chunk' during streaming,
              event='done' on completion, event='error' on failure.
    """
    try:
        async for chunk in gemini_service.stream_ai_interpretation(
            ticker=ticker,
            summary_json=summary_json,
            raw_logs=raw_logs,
            locale=locale,
        ):
            # JSON-encode the chunk so that embedded newlines are safely
            # transported as \\n within a single SSE data: line.
            yield {"event": "chunk", "data": json.dumps(chunk)}

        yield {"event": "done", "data": json.dumps({"status": "ok", "ticker": ticker.upper()})}

    except RuntimeError as exc:
        yield {"event": "error", "data": str(exc)}
    except Exception as exc:
        yield {"event": "error", "data": f"Unexpected error: {exc}"}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post("/interpret")
async def interpret_analysis(body: AiInterpretRequest) -> EventSourceResponse:
    """
    SSE endpoint: streams Gemini Flash interpretation of dark pool analysis.

    The client should listen for:
      - event='chunk' → append data to displayed text
      - event='done'  → interpretation complete
      - event='error' → display error message

    Args:
        body (AiInterpretRequest): Request payload with ticker, summary, logs.

    Returns:
        EventSourceResponse: Server-sent events stream.
    """
    return EventSourceResponse(
        _stream_interpretation(
            ticker=body.ticker,
            summary_json=body.summary_json,
            raw_logs=body.raw_logs,
            locale=body.locale,
        )
    )


@router.patch("/save/{run_id}")
async def save_interpretation(
    run_id: int,
    body: AiSaveRequest,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """
    Persists finished AI interpretation text to the analysis_runs record.

    Args:
        run_id (int): Primary key of the AnalysisRun record.
        body (AiSaveRequest): Payload containing the AI interpretation text.
        db (Session): SQLAlchemy session.

    Returns:
        dict: Confirmation with status and run_id.

    Raises:
        HTTPException 404: If run_id does not exist in DB.
    """
    run = db.get(AnalysisRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")

    run.ai_interpretation = body.ai_interpretation
    db.commit()
    return {"status": "saved", "run_id": str(run_id)}
