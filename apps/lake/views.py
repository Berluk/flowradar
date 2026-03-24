"""
views.py — Views for apps/lake.

Sync views (status) use DRF APIView.
Async views (upload SSE) use Django native View — DRF's APIView.dispatch() is sync-only.
"""

from __future__ import annotations

import csv
import io
import os
import re
import tempfile

from django.http import StreamingHttpResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.lake.readiness import check_readiness
from services import whale_beta_service, whale_legacy_service, whale_main_service
from services.lake_ingestion import stream_all_lakes

# ---------------------------------------------------------------------------
# Feed-directory persistence helpers (preserved from backend/routers/lake.py)
# ---------------------------------------------------------------------------

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_FEED_DIR = os.path.join(_REPO_ROOT, "dark_pool_feed")
_FEED_DATE_RE = re.compile(r"dp-eod-report-(\d{4}-\d{2}-\d{2})\.csv$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
_SNIFF_BYTES = 8192


def _resolve_feed_date(filename: str, content: bytes) -> str | None:
    """
    Extracts the canonical trading date (YYYY-MM-DD) from an uploaded CSV.

    Strategy 1: parse date from the dp-eod-report-YYYY-MM-DD.csv filename.
    Strategy 2: sniff the ``date`` column from the first CSV data row.

    Args:
        filename (str): Original filename reported by the browser.
        content (bytes): Raw CSV bytes.

    Returns:
        str | None: ISO date string or None.
    """
    m = _FEED_DATE_RE.search(filename)
    if m:
        return m.group(1)

    try:
        snippet = content[:_SNIFF_BYTES].decode("utf-8", errors="replace")
        reader = csv.DictReader(io.StringIO(snippet))
        for row in reader:
            raw = (row.get("date") or "").strip()[:10]
            if _ISO_DATE_RE.match(raw):
                return raw
            break
    except Exception:
        pass

    return None


def _persist_csv_to_feed_dir(filename: str, content: bytes) -> str | None:
    """
    Saves an uploaded CSV to ``dark_pool_feed/`` with canonical naming.

    Idempotent — skips if the target file already exists.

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
# Shared upload handler
# ---------------------------------------------------------------------------


async def _handle_upload(request) -> StreamingHttpResponse:
    """
    Validates, persists, and universally ingests an uploaded CSV.

    Regardless of which endpoint triggered the upload, the CSV is always
    ingested into MAIN + LEGACY + BETA lakes via stream_all_lakes().

    Args:
        request: Django request with FILES['file'].

    Returns:
        StreamingHttpResponse: SSE ingestion stream.
    """
    if "file" not in request.FILES:

        async def _err():
            yield "event: error\ndata: No file uploaded. Send as multipart/form-data with key 'file'.\n\n"

        return _sse_response(_err())

    uploaded = request.FILES["file"]
    if not uploaded.name or not uploaded.name.lower().endswith(".csv"):

        async def _err():
            yield "event: error\ndata: Only .csv files are accepted.\n\n"

        return _sse_response(_err())

    content: bytes = uploaded.read()

    # Persist to dark_pool_feed/ — idempotent, prevents phantom dates.
    _persist_csv_to_feed_dir(uploaded.name, content)

    # Write temp file for the ingestion pipeline
    with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    async def event_generator():
        async for event in stream_all_lakes(tmp_path):
            yield f"event: {event['event']}\ndata: {event['data']}\n\n"

    return _sse_response(event_generator())


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


class LakeStatusView(APIView):
    """GET /api/lake/status — session counts for all three lakes."""

    def get(self, request: Request) -> Response:
        """
        Returns session counts for main, legacy, and beta lakes.

        Returns:
            Response: Dict with main, legacy, beta session counts.
        """
        return Response(
            {
                "main": {
                    "sessions": whale_main_service.get_lake_session_count(),
                    "latest_date": whale_main_service.get_lake_latest_date(),
                },
                "legacy": {"sessions": whale_legacy_service.get_lake_session_count()},
                "beta": {"sessions": whale_beta_service.get_lake_session_count()},
            }
        )


@method_decorator(csrf_exempt, name="dispatch")
class LakeUploadView(View):
    """POST /api/lake/upload/main|legacy — universal CSV ingestion SSE."""

    async def post(self, request, mode: str = "main") -> StreamingHttpResponse:
        """
        Accepts a CSV upload and ingests it into ALL three lakes.

        Args:
            request: Django request with 'file' in FILES.
            mode (str): Ignored — both main and legacy trigger universal ingestion.

        Returns:
            StreamingHttpResponse: SSE ingestion stream.
        """
        return await _handle_upload(request)


class BetaLakeStatusView(APIView):
    """GET /api/lake/beta/status — session count for beta lake."""

    def get(self, request: Request) -> Response:
        """
        Returns session count for the beta lake.

        Returns:
            Response: Dict with beta session count.
        """
        return Response(
            {
                "beta": {
                    "sessions": whale_beta_service.get_lake_session_count(),
                }
            }
        )


class ReadinessView(APIView):
    """GET /api/readiness — NYSE-calendar-aware data readiness check.

    Returns whether all data components (DP feed, OI feed, whale lake) cover
    the last expected NYSE trading session, computed from today's date.

    Called on every app startup and after every CSV upload so the UI can
    immediately reflect whether the analyst is operating on current data.
    """

    def get(self, request: Request) -> Response:
        """
        Computes and returns the current data readiness status.

        Returns:
            Response: ReadinessResult dict — ready flag, last_expected_session,
                and per-component status (ok + latest date).
        """
        return Response(check_readiness())


@method_decorator(csrf_exempt, name="dispatch")
class BetaLakeUploadView(View):
    """POST /api/lake/beta/upload — universal CSV ingestion SSE (alias)."""

    async def post(self, request) -> StreamingHttpResponse:
        """
        Accepts a CSV upload and ingests it into ALL three lakes.

        Args:
            request: Django request with 'file' in FILES.

        Returns:
            StreamingHttpResponse: SSE ingestion stream.
        """
        return await _handle_upload(request)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sse_response(generator) -> StreamingHttpResponse:
    """
    Wraps an async generator in a StreamingHttpResponse with SSE headers.

    Args:
        generator: Async generator yielding SSE-formatted strings.

    Returns:
        StreamingHttpResponse: Ready-to-return SSE response.
    """
    response = StreamingHttpResponse(generator, content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response
