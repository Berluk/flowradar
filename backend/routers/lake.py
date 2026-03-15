"""
lake.py — FastAPI router for CSV upload and Data Lake status.

Handles:
  - POST /api/lake/upload/main   → ingest CSV into whale_pool_lake.parquet
  - POST /api/lake/upload/legacy → ingest CSV into whale_pool_lake_legacy.parquet
  - GET  /api/lake/status        → session counts for both lakes

After every successful upload, lake_integrity checks are run automatically
and their results are streamed back to the frontend as SSE events.
"""

from __future__ import annotations

import os
import sys
import tempfile
from typing import AsyncGenerator

import anyio
from fastapi import APIRouter, UploadFile, File, HTTPException
from sse_starlette.sse import EventSourceResponse

from backend.services import whale_main_service, whale_legacy_service

# Resolve repo root so lake_integrity can be imported regardless of CWD
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from lake_integrity import run_integrity_checks_silent  # noqa: E402

router = APIRouter(prefix="/api/lake", tags=["lake"])


async def _run_integrity_async() -> tuple[bool, list[str]]:
    """
    Runs lake integrity checks in a thread pool to avoid blocking the event loop.

    Returns:
        tuple[bool, list[str]]: (passed, list of result messages)
    """
    return await anyio.to_thread.run_sync(
        lambda: run_integrity_checks_silent()
    )


async def _stream_upload(csv_path: str, mode: str) -> AsyncGenerator[dict, None]:
    """
    Internal SSE generator that streams lake update output,
    then automatically runs integrity checks and streams their results.

    Args:
        csv_path (str): Absolute path to the temporary uploaded CSV.
        mode (str): 'main' or 'legacy'.

    Yields:
        dict: SSE event dicts with events: 'log', 'integrity', 'done', 'error'.
    """
    service = whale_main_service if mode == "main" else whale_legacy_service
    ingestion_ok = True

    try:
        async for line in service.run_lake_update_stream(csv_path):
            yield {"event": "log", "data": line}
    except Exception as exc:
        yield {"event": "error", "data": str(exc)}
        ingestion_ok = False
        return
    finally:
        # Cleanup temp file regardless of outcome
        try:
            os.remove(csv_path)
        except OSError:
            pass

    if not ingestion_ok:
        return

    # --- Integrity checks run automatically after every successful upload ---
    yield {"event": "integrity", "data": "🔬 Running post-ingest integrity checks..."}

    try:
        passed, messages = await _run_integrity_async()
        for msg in messages:
            yield {"event": "integrity", "data": msg}

        if passed:
            yield {"event": "integrity", "data": "✅ Integrity: ALL checks passed — data is clean."}
        else:
            yield {"event": "integrity", "data": "❌ Integrity: SOME checks failed — see messages above."}
    except Exception as exc:
        yield {"event": "integrity", "data": f"⚠️ Integrity checks error: {exc}"}

    count = service.get_lake_session_count()
    yield {
        "event": "done",
        "data": f"✅ Lake updated. Total sessions: {count}",
    }


@router.post("/upload/main")
async def upload_main_csv(file: UploadFile = File(...)) -> EventSourceResponse:
    """
    Accepts a CSV upload and streams ingestion into whale_pool_lake.parquet.

    Args:
        file (UploadFile): Unusual Whales daily CSV file.
    """
    if not file.filename or not file.filename.endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are accepted.")

    content = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    return EventSourceResponse(_stream_upload(tmp_path, mode="main"))


@router.post("/upload/legacy")
async def upload_legacy_csv(file: UploadFile = File(...)) -> EventSourceResponse:
    """
    Accepts a CSV upload and streams ingestion into whale_pool_lake_legacy.parquet.

    Args:
        file (UploadFile): Unusual Whales daily CSV file.
    """
    if not file.filename or not file.filename.endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are accepted.")

    content = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    return EventSourceResponse(_stream_upload(tmp_path, mode="legacy"))


@router.get("/status")
async def lake_status() -> dict:
    """
    Returns session counts and existence status for both Parquet lakes.

    Returns:
        dict: Status of main and legacy lakes.
    """
    return {
        "main": {
            "sessions": whale_main_service.get_lake_session_count(),
        },
        "legacy": {
            "sessions": whale_legacy_service.get_lake_session_count(),
        },
    }

