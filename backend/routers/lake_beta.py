"""
lake_beta.py — FastAPI router for Beta CSV upload and lake status.

Endpoints:
  POST /api/lake/beta/upload  → ingest CSV into ALL three lakes (main + legacy + beta)
  GET  /api/lake/beta/status  → session count for beta lake

The upload endpoint is functionally identical to /api/lake/upload/main and
/api/lake/upload/legacy — all three trigger the universal ingestion pipeline.
"""

from __future__ import annotations

from fastapi import APIRouter, UploadFile, File
from sse_starlette.sse import EventSourceResponse

from backend.services import whale_beta_service
from backend.routers.lake import _handle_upload  # universal ingestion + feed persistence

router = APIRouter(prefix="/api/lake/beta", tags=["lake-beta"])


@router.post("/upload")
async def upload_beta_csv(file: UploadFile = File(...)) -> EventSourceResponse:
    """
    Accepts a CSV upload and ingests it into ALL three lakes (main + legacy + beta).

    Args:
        file (UploadFile): Dark pool EOD daily CSV file.
    """
    return await _handle_upload(file)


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
