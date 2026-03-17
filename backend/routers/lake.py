"""
lake.py — FastAPI router for CSV upload and Data Lake status.

Handles:
  - POST /api/lake/upload/main   → ingest CSV into ALL three lakes (main + legacy + beta)
  - POST /api/lake/upload/legacy → ingest CSV into ALL three lakes (main + legacy + beta)
  - GET  /api/lake/status        → session counts for all lakes

Both upload endpoints are now functionally identical — they trigger a universal
ingestion pipeline that keeps main, legacy, and beta lakes in sync automatically.
A CSV file is always persisted to dark_pool_feed/ so integrity checks never see
phantom dates.
"""

from __future__ import annotations

import csv
import io
import os
import re
import sys
import tempfile

import anyio
from fastapi import APIRouter, UploadFile, File, HTTPException
from sse_starlette.sse import EventSourceResponse

from backend.services import whale_main_service, whale_legacy_service, whale_beta_service
from backend.services.lake_ingestion import stream_all_lakes

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

router = APIRouter(prefix="/api/lake", tags=["lake"])

# ---------------------------------------------------------------------------
# Feed-directory persistence helpers
# ---------------------------------------------------------------------------
_FEED_DIR = os.path.join(_REPO_ROOT, "dark_pool_feed")
_FEED_DATE_RE = re.compile(r"dp-eod-report-(\d{4}-\d{2}-\d{2})\.csv$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
# Read only the first 8 KB to detect the date column — enough for any header + 1 row.
_SNIFF_BYTES = 8192


def _resolve_feed_date(filename: str, content: bytes) -> str | None:
    """
    Extracts the canonical trading date (YYYY-MM-DD) for an uploaded CSV.

    Strategy:
        1. Parse date from the original filename if it follows the
           ``dp-eod-report-YYYY-MM-DD.csv`` convention.
        2. Fall back to reading the ``date`` column from the first data row
           in the CSV body — handles arbitrarily named uploads.

    Args:
        filename (str): Original filename reported by the browser.
        content (bytes): Raw CSV bytes.

    Returns:
        str | None: ISO date string or None when the date cannot be determined.
    """
    # Strategy 1: filename convention
    m = _FEED_DATE_RE.search(filename)
    if m:
        return m.group(1)

    # Strategy 2: sniff the 'date' column from the CSV body
    try:
        snippet = content[:_SNIFF_BYTES].decode("utf-8", errors="replace")
        reader = csv.DictReader(io.StringIO(snippet))
        for row in reader:
            raw = (row.get("date") or "").strip()[:10]
            if _ISO_DATE_RE.match(raw):
                return raw
            break  # only inspect first data row
    except Exception:
        pass

    return None


def _persist_csv_to_feed_dir(filename: str, content: bytes) -> str | None:
    """
    Saves an uploaded CSV to ``dark_pool_feed/`` with canonical naming.

    Idempotent: skips if the target file already exists.

    Args:
        filename (str): Original filename reported by the browser.
        content (bytes): Raw CSV bytes.

    Returns:
        str | None: Absolute path of the saved file, or None on failure.
    """
    date_str = _resolve_feed_date(filename, content)
    if not date_str:
        return None
    try:
        os.makedirs(_FEED_DIR, exist_ok=True)
        target = os.path.join(_FEED_DIR, f"dp-eod-report-{date_str}.csv")
        if not os.path.exists(target):
            with open(target, "wb") as fh:
                fh.write(content)
        return target
    except OSError:
        return None


# ---------------------------------------------------------------------------
# Shared upload handler — used by both /upload/main and /upload/legacy
# ---------------------------------------------------------------------------
async def _handle_upload(file: UploadFile) -> EventSourceResponse:
    """
    Validates, persists, and universally ingests an uploaded CSV.

    Regardless of which endpoint triggered the upload, the CSV is always
    ingested into MAIN + LEGACY + BETA lakes via stream_all_lakes().

    Args:
        file (UploadFile): Uploaded .csv file.

    Returns:
        EventSourceResponse: SSE stream of ingestion + integrity check output.
    """
    if not file.filename or not file.filename.endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are accepted.")

    content = await file.read()

    # Persist to dark_pool_feed/ — idempotent, prevents phantom dates.
    _persist_csv_to_feed_dir(file.filename, content)

    with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    return EventSourceResponse(stream_all_lakes(tmp_path))


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@router.post("/upload/main")
async def upload_main_csv(file: UploadFile = File(...)) -> EventSourceResponse:
    """
    Accepts a CSV upload and ingests it into ALL three lakes (main + legacy + beta).

    Args:
        file (UploadFile): Dark pool EOD daily CSV file.
    """
    return await _handle_upload(file)


@router.post("/upload/legacy")
async def upload_legacy_csv(file: UploadFile = File(...)) -> EventSourceResponse:
    """
    Accepts a CSV upload and ingests it into ALL three lakes (main + legacy + beta).

    Args:
        file (UploadFile): Dark pool EOD daily CSV file.
    """
    return await _handle_upload(file)


@router.get("/status")
async def lake_status() -> dict:
    """
    Returns session counts for all three lakes.

    Returns:
        dict: Status of main, legacy, and beta lakes.
    """
    return {
        "main":   {"sessions": whale_main_service.get_lake_session_count()},
        "legacy": {"sessions": whale_legacy_service.get_lake_session_count()},
        "beta":   {"sessions": whale_beta_service.get_lake_session_count()},
    }
