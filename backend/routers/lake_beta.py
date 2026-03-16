"""
lake_beta.py — FastAPI router for Beta CSV upload and lake status.

Endpoints:
  POST /api/lake/beta/upload  → ingest CSV into whale_pool_lake_beta.parquet
  GET  /api/lake/beta/status  → session count for beta lake
"""

from __future__ import annotations

import os
import tempfile
from typing import AsyncGenerator

from fastapi import APIRouter, UploadFile, File, HTTPException
from sse_starlette.sse import EventSourceResponse

from backend.services import whale_beta_service

router = APIRouter(prefix="/api/lake/beta", tags=["lake-beta"])


async def _stream_beta_upload(csv_path: str) -> AsyncGenerator[dict, None]:
    """
    Internal SSE generator that streams beta lake update output.

    Args:
        csv_path (str): Absolute path to the temporary uploaded CSV.

    Yields:
        dict: SSE event dicts with events: 'log', 'done', 'error'.
    """
    ingestion_ok = True

    try:
        async for line in whale_beta_service.run_lake_update_stream(csv_path):
            yield {"event": "log", "data": line}
    except Exception as exc:
        yield {"event": "error", "data": str(exc)}
        ingestion_ok = False
        return
    finally:
        try:
            os.remove(csv_path)
        except OSError:
            pass

    if not ingestion_ok:
        return

    count = whale_beta_service.get_lake_session_count()
    yield {
        "event": "done",
        "data": f"✅ Beta lake updated. Total sessions: {count}",
    }


@router.post("/upload")
async def upload_beta_csv(file: UploadFile = File(...)) -> EventSourceResponse:
    """
    Accepts a CSV upload and streams ingestion into whale_pool_lake_beta.parquet.

    Args:
        file (UploadFile): Unusual Whales daily CSV file.
    """
    if not file.filename or not file.filename.endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are accepted.")

    content = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    return EventSourceResponse(_stream_beta_upload(tmp_path))


@router.get("/status")
async def beta_lake_status() -> dict:
    """
    Returns session count and existence status for the beta lake.

    Returns:
        dict: Beta lake status.
    """
    return {
        "beta": {
            "sessions": whale_beta_service.get_lake_session_count(),
        }
    }

