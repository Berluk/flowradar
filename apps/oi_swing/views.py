"""
views.py — DRF views for apps/oi_swing.

Endpoints:
    GET  /api/v1/swing/files           — list CSVs in chain_oi_feed/
    POST /api/v1/swing/scan            — upload OI chain CSV + run full scan pipeline
    POST /api/v1/swing/scan-from-disk  — scan existing file from chain_oi_feed/
    POST /api/v1/swing/analyze/batch   — SSE: Gemini batch scan overview
    POST /api/v1/swing/analyze/ticker  — SSE: Gemini single-setup deep-dive
    POST /api/v1/swing/search          — ticker lookup: all DTE 30-45 contracts
    POST /api/v1/swing/search/analyze  — SSE: Gemini comprehensive ticker analysis

Migrated from backend/routers/oi_swing.py — logic preserved identically.
Heavy Polars I/O runs via anyio.to_thread.run_sync() to avoid blocking the event loop.
"""

from __future__ import annotations

import csv
import datetime
import io
import json
import logging
import os
import re
import tempfile
from typing import Any

import anyio
from django.http import JsonResponse, StreamingHttpResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.analysis.models import AnalysisFeedback

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Repo root + directory constants
# ---------------------------------------------------------------------------

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_LAKE_PATH = os.path.join(_REPO_ROOT, "whale_pool_lake.parquet")
_OI_FEED_DIR = os.path.join(_REPO_ROOT, "chain_oi_feed")
_OI_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")

# ---------------------------------------------------------------------------
# OI feed persistence helpers (preserved from backend/routers/oi_swing.py)
# ---------------------------------------------------------------------------


def _resolve_oi_date(filename: str, content: bytes) -> str | None:
    """
    Extracts the scan date from an uploaded OI CSV filename or first data row.

    Strategy 1: parse YYYY-MM-DD from filename.
    Strategy 2: read ``curr_date`` column from the first CSV row.

    Args:
        filename (str): Original filename reported by the browser.
        content (bytes): Raw CSV bytes.

    Returns:
        str | None: ISO date string YYYY-MM-DD, or None if unresolvable.
    """
    m = _OI_DATE_RE.search(filename)
    if m:
        return m.group(1)

    try:
        snippet = content[:8192].decode("utf-8", errors="replace")
        reader = csv.DictReader(io.StringIO(snippet))
        for row in reader:
            raw = (row.get("curr_date") or "").strip()[:10]
            if re.match(r"\d{4}-\d{2}-\d{2}", raw):
                return raw
            break
    except Exception:
        pass
    return None


def _persist_oi_csv(filename: str, content: bytes) -> str | None:
    """
    Saves the uploaded OI CSV to ``chain_oi_feed/`` with canonical naming.

    Idempotent — skips if the target file already exists.

    Args:
        filename (str): Original filename reported by the browser.
        content (bytes): Raw CSV bytes.

    Returns:
        str | None: Absolute path of the saved file, or None on failure.
    """
    date_str = _resolve_oi_date(filename, content)
    if not date_str:
        return None
    try:
        os.makedirs(_OI_FEED_DIR, exist_ok=True)
        target = os.path.join(_OI_FEED_DIR, f"chain-oi-changes-{date_str}.csv")
        if not os.path.exists(target):
            with open(target, "wb") as fh:
                fh.write(content)
        return target
    except OSError:
        return None


# Columns that MUST be present in a valid OI chain CSV
_REQUIRED_OI_COLUMNS: frozenset[str] = frozenset(
    {
        "option_symbol",
        "underlying_symbol",
        "dte",
        "strike",
        "curr_oi",
        "last_oi",
        "oi_diff_plain",
    }
)

# Columns that identify a dark pool feed CSV (wrong file type)
_DP_FEED_SIGNATURE: frozenset[str] = frozenset({"executed_at", "nbbo_ask", "trade_code"})


def _validate_oi_chain_csv(csv_path: str) -> None:
    """
    Reads only the CSV header row and validates required OI chain columns.

    Raises ValueError with a user-friendly message on failure. Runs BEFORE
    the full Polars pipeline so wrong-file mistakes surface as a clean 400.

    Args:
        csv_path (str): Path to the CSV file to validate.

    Raises:
        ValueError: If required columns are missing or file looks like a DP feed file.
    """
    with open(csv_path, newline="", encoding="utf-8", errors="replace") as fh:
        reader = csv.reader(fh)
        try:
            header = next(reader)
        except StopIteration:
            raise ValueError("CSV file is empty.") from None

    columns = frozenset(c.strip() for c in header)

    if _DP_FEED_SIGNATURE & columns:
        raise ValueError(
            "Wrong file type — this looks like a Dark Pool EOD feed file "
            "(columns: executed_at, nbbo_ask…). "
            "Please upload chain-oi-changes-YYYY-MM-DD.csv from Unusual Whales, "
            "not the daily dark pool report."
        )

    missing = _REQUIRED_OI_COLUMNS - columns
    if missing:
        raise ValueError(
            f"Invalid OI chain CSV — missing required columns: {sorted(missing)}. "
            f"Expected a chain-oi-changes-YYYY-MM-DD.csv file."
        )


# ---------------------------------------------------------------------------
# Blocking pipeline helpers — run in anyio thread pool
# ---------------------------------------------------------------------------


def _run_scan_pipeline(
    csv_path: str,
    lake_path: str,
    top_n: int,
    lookback_sessions: int,
) -> dict[str, Any]:
    """
    Executes the full synchronous scan + confluence pipeline.

    Runs in anyio.to_thread.run_sync() to avoid blocking the event loop.

    Args:
        csv_path (str): Absolute path to the OI chain CSV.
        lake_path (str): Absolute path to whale_pool_lake.parquet.
        top_n (int): Maximum number of setups to enrich and return.
        lookback_sessions (int): DP lookback window size (sessions).

    Returns:
        dict[str, Any]: Response dict with ``scan_summary`` and ``setups`` keys.
    """
    import oi_confluence_service as confluence
    import oi_swing_scanner as scanner

    _validate_oi_chain_csv(csv_path)

    df = scanner.scan_oi_anomalies(csv_path)
    summary = scanner.scan_summary(df)
    setups = scanner.top_setups(df, n=top_n)
    enriched = confluence.enrich_with_dp_context(
        setups,
        lake_path=lake_path,
        lookback_sessions=lookback_sessions,
    )
    return {"scan_summary": summary, "setups": enriched}


def _run_ticker_search_pipeline(
    csv_path: str,
    ticker: str,
    lake_path: str,
    lookback_sessions: int,
) -> dict[str, Any]:
    """
    Executes the single-ticker OI lookup + DP enrichment pipeline.

    Runs in anyio.to_thread.run_sync() to avoid blocking the event loop.

    Args:
        csv_path (str): Absolute path to the OI chain CSV.
        ticker (str): Ticker to look up (will be uppercased internally).
        lake_path (str): Absolute path to whale_pool_lake.parquet.
        lookback_sessions (int): DP lookback window size (sessions).

    Returns:
        dict[str, Any]: Response dict with ticker, scan_date, found, setups_count,
            current_spot_price, dp_context, opex_context, setups.
    """
    import oi_confluence_service as confluence
    import oi_swing_scanner as scanner

    _validate_oi_chain_csv(csv_path)

    ticker_upper = ticker.strip().upper()
    scan_date = scanner._parse_scan_date(csv_path)

    df = scanner.scan_ticker_all(csv_path, ticker_upper, scan_date=scan_date)
    setups_raw = df.to_dicts()

    if not setups_raw:
        # No contracts in DTE 30–45 window — still fetch DP context via a dummy setup
        dummy: list[dict[str, Any]] = [
            {
                "underlying_symbol": ticker_upper,
                "directional_bias": None,
                "scan_date": scan_date,
            }
        ]
        enriched = confluence.enrich_with_dp_context(
            dummy,
            lake_path=lake_path,
            scan_date=scan_date,
            lookback_sessions=lookback_sessions,
        )
        return {
            "ticker": ticker_upper,
            "scan_date": scan_date,
            "found": False,
            "setups_count": 0,
            "current_spot_price": enriched[0].get("current_spot_price"),
            "dp_context": enriched[0].get("dark_pool_context"),
            "opex_context": enriched[0].get("opex_context"),
            "setups": [],
        }

    enriched = confluence.enrich_with_dp_context(
        setups_raw,
        lake_path=lake_path,
        scan_date=scan_date,
        lookback_sessions=lookback_sessions,
    )

    first = enriched[0] if enriched else {}
    return {
        "ticker": ticker_upper,
        "scan_date": scan_date,
        "found": True,
        "setups_count": len(enriched),
        "current_spot_price": first.get("current_spot_price"),
        "dp_context": first.get("dark_pool_context"),
        "opex_context": first.get("opex_context"),
        "setups": enriched,
    }


# ---------------------------------------------------------------------------
# SSE helper generators
# ---------------------------------------------------------------------------


async def _stream_batch(setups: list[dict[str, Any]], locale: str):
    """
    Wraps oi_swing_ai_service.stream_batch_summary() as SSE events.

    Args:
        setups (list[dict]): Enriched setups from /scan.
        locale (str): Response language ('en' or 'pl').

    Yields:
        str: SSE-formatted event strings.
    """
    from services import oi_swing_ai_service

    try:
        async for chunk in oi_swing_ai_service.stream_batch_summary(setups, locale=locale):
            yield f"event: chunk\ndata: {json.dumps(chunk)}\n\n"
        yield f"event: done\ndata: {json.dumps({'status': 'ok', 'total_setups': len(setups)})}\n\n"
    except RuntimeError as exc:
        yield f"event: error\ndata: {exc}\n\n"
    except Exception as exc:
        yield f"event: error\ndata: Unexpected error in batch analysis: {exc}\n\n"


async def _stream_ticker(setup: dict[str, Any], locale: str):
    """
    Wraps oi_swing_ai_service.stream_swing_interpretation() as SSE events.

    Args:
        setup (dict): Single enriched setup with dark_pool_context.
        locale (str): Response language ('en' or 'pl').

    Yields:
        str: SSE-formatted event strings.
    """
    from services import oi_swing_ai_service

    ticker = setup.get("underlying_symbol") or setup.get("ticker", "UNKNOWN")
    try:
        full_response: list[str] = []
        async for chunk in oi_swing_ai_service.stream_swing_interpretation(setup, locale=locale):
            full_response.append(chunk)
            yield f"event: chunk\ndata: {json.dumps(chunk)}\n\n"
        yield f"event: done\ndata: {json.dumps({'status': 'ok', 'ticker': ticker})}\n\n"

        # Save feedback record after stream completes (best-effort, non-blocking)
        await _save_oi_feedback(setup, ai_interpretation="".join(full_response))

    except RuntimeError as exc:
        yield f"event: error\ndata: {exc}\n\n"
    except Exception as exc:
        yield f"event: error\ndata: Unexpected error in ticker analysis: {exc}\n\n"


async def _stream_ticker_search(body: dict[str, Any]):
    """
    Wraps oi_swing_ai_service.stream_ticker_search_analysis() as SSE events.

    Args:
        body (dict): Validated request body.

    Yields:
        str: SSE-formatted event strings.
    """
    from services import oi_swing_ai_service

    ticker = (body.get("ticker") or "").strip().upper() or "UNKNOWN"
    try:
        async for chunk in oi_swing_ai_service.stream_ticker_search_analysis(
            ticker=ticker,
            setups=body.get("setups", []),
            dp_context=body.get("dp_context", {}),
            current_spot_price=body.get("current_spot_price"),
            scan_date=body.get("scan_date", ""),
            opex_context=body.get("opex_context"),
            locale=body.get("locale", "en"),
        ):
            yield f"event: chunk\ndata: {json.dumps(chunk)}\n\n"
        yield f"event: done\ndata: {json.dumps({'status': 'ok', 'ticker': ticker})}\n\n"
    except RuntimeError as exc:
        yield f"event: error\ndata: {exc}\n\n"
    except Exception as exc:
        yield f"event: error\ndata: Unexpected error in ticker search analysis: {exc}\n\n"


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


class SwingFilesView(APIView):
    """GET /api/v1/swing/files — list OI chain CSVs in chain_oi_feed/."""

    def get(self, request: Request) -> Response:
        """
        Returns all OI chain CSV files in chain_oi_feed/, sorted newest first.

        Returns:
            Response: List of {filename, date, size_kb} dicts.
        """
        if not os.path.isdir(_OI_FEED_DIR):
            return Response([])

        files: list[dict[str, Any]] = []
        for entry in os.scandir(_OI_FEED_DIR):
            if not entry.name.lower().endswith(".csv") or not entry.is_file():
                continue
            m = _OI_DATE_RE.search(entry.name)
            date_str = m.group(1) if m else ""
            size_kb = round(entry.stat().st_size / 1024, 1)
            files.append({"filename": entry.name, "date": date_str, "size_kb": size_kb})

        files.sort(key=lambda f: f["date"], reverse=True)
        return Response(files)


@method_decorator(csrf_exempt, name="dispatch")
class SwingScanView(View):
    """POST /api/v1/swing/scan — upload OI chain CSV and run full scan pipeline."""

    async def post(self, request) -> JsonResponse:
        """
        Accepts a daily OI chain CSV, runs the full scan + DP confluence pipeline.

        Args:
            request: Django request. Multipart with 'file' field and optional
                'top_n' and 'lookback_sessions' query params.

        Returns:
            JsonResponse: {scan_summary, setups} or error.
        """
        if "file" not in request.FILES:
            return JsonResponse(
                {"detail": "No file uploaded. Send as multipart/form-data with key 'file'."},
                status=400,
            )

        uploaded = request.FILES["file"]
        if not uploaded.name or not uploaded.name.lower().endswith(".csv"):
            return JsonResponse({"detail": "Only .csv files are accepted."}, status=400)

        try:
            top_n = max(1, min(200, int(request.GET.get("top_n", 50))))
        except (ValueError, TypeError):
            top_n = 50

        try:
            lookback_sessions = max(5, min(20, int(request.GET.get("lookback_sessions", 10))))
        except (ValueError, TypeError):
            lookback_sessions = 10

        content: bytes = uploaded.read()

        # Validate schema using a temp file BEFORE persisting to chain_oi_feed/
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
            tmp.write(content)
            tmp_path = tmp.name

        try:
            await anyio.to_thread.run_sync(lambda: _validate_oi_chain_csv(tmp_path))
        except ValueError as exc:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            return JsonResponse({"detail": str(exc)}, status=400)

        # Schema is valid — safe to persist permanently
        _persist_oi_csv(uploaded.name, content)

        try:
            result = await anyio.to_thread.run_sync(
                lambda: _run_scan_pipeline(tmp_path, _LAKE_PATH, top_n, lookback_sessions)
            )
            return JsonResponse(result)
        except Exception as exc:
            return JsonResponse({"detail": f"Scan pipeline failed: {exc}"}, status=422)
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


@method_decorator(csrf_exempt, name="dispatch")
class SwingScanFromDiskView(View):
    """POST /api/v1/swing/scan-from-disk — scan an existing file from chain_oi_feed/."""

    async def post(self, request) -> JsonResponse:
        """
        Runs the full scan + DP confluence pipeline on a CSV already in chain_oi_feed/.

        Args:
            request: Django request. JSON body with 'filename', 'top_n', 'lookback_sessions'.

        Returns:
            JsonResponse: {scan_summary, setups} or error.
        """
        try:
            body = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            body = {}

        filename: str = body.get("filename", "")
        if not filename:
            return JsonResponse({"detail": "filename is required."}, status=400)

        if os.sep in filename or "/" in filename or ".." in filename:
            return JsonResponse(
                {"detail": "filename must be a plain basename without path separators."}, status=400
            )
        if not filename.lower().endswith(".csv"):
            return JsonResponse({"detail": "Only .csv files are accepted."}, status=400)

        try:
            top_n = max(1, min(200, int(body.get("top_n", 50))))
        except (ValueError, TypeError):
            top_n = 50
        try:
            lookback_sessions = max(5, min(20, int(body.get("lookback_sessions", 10))))
        except (ValueError, TypeError):
            lookback_sessions = 10

        csv_path = os.path.join(_OI_FEED_DIR, filename)
        if not os.path.isfile(csv_path):
            return JsonResponse(
                {"detail": f"File not found in chain_oi_feed/: {filename}"}, status=404
            )

        try:
            result = await anyio.to_thread.run_sync(
                lambda: _run_scan_pipeline(csv_path, _LAKE_PATH, top_n, lookback_sessions)
            )
            return JsonResponse(result)
        except Exception as exc:
            return JsonResponse({"detail": f"Scan pipeline failed: {exc}"}, status=422)


@method_decorator(csrf_exempt, name="dispatch")
class SwingAnalyzeBatchView(View):
    """POST /api/v1/swing/analyze/batch — SSE: Gemini batch overview of scan results."""

    async def post(self, request) -> StreamingHttpResponse:
        """
        Streams a Gemini market-overview analysis for a list of setups.

        Args:
            request: Django request. JSON body with 'setups' and optional 'locale'.

        Returns:
            StreamingHttpResponse: SSE stream of Gemini analysis chunks.
        """
        try:
            body = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            body = {}

        setups: list[dict[str, Any]] = body.get("setups", [])
        locale: str = body.get("locale", "en")

        if not setups:

            async def _err():
                yield "event: error\ndata: setups list cannot be empty.\n\n"

            return _sse_response(_err())

        return _sse_response(_stream_batch(setups, locale=locale))


@method_decorator(csrf_exempt, name="dispatch")
class SwingAnalyzeTickerView(View):
    """POST /api/v1/swing/analyze/ticker — SSE: Gemini deep-dive for a single setup."""

    async def post(self, request) -> StreamingHttpResponse:
        """
        Streams a full Gemini deep-dive analysis for a single enriched setup.

        Args:
            request: Django request. JSON body with 'setup' and optional 'locale'.

        Returns:
            StreamingHttpResponse: SSE stream.
        """
        try:
            body = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            body = {}

        setup: dict[str, Any] = body.get("setup", {})
        locale: str = body.get("locale", "en")

        if not setup:

            async def _err():
                yield "event: error\ndata: setup cannot be empty.\n\n"

            return _sse_response(_err())

        if not setup.get("underlying_symbol") and not setup.get("ticker"):

            async def _err():
                yield "event: error\ndata: setup must contain 'underlying_symbol' or 'ticker' field.\n\n"

            return _sse_response(_err())

        if "dark_pool_context" not in setup:

            async def _err():
                yield "event: error\ndata: setup must contain 'dark_pool_context' node. Run /scan first.\n\n"

            return _sse_response(_err())

        return _sse_response(_stream_ticker(setup, locale=locale))


@method_decorator(csrf_exempt, name="dispatch")
class SwingSearchView(View):
    """POST /api/v1/swing/search — ticker lookup: all DTE 30-45 contracts."""

    async def post(self, request) -> JsonResponse:
        """
        Returns the complete DTE 30–45 OI picture for a single ticker from an
        existing OI chain CSV, enriched with Dark Pool context.

        Args:
            request: Django request. JSON body with 'ticker', optional 'filename',
                'lookback_sessions'.

        Returns:
            JsonResponse: result dict or error.
        """
        try:
            body = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            body = {}

        ticker_raw: str = body.get("ticker", "")
        ticker_clean = re.sub(r"[^A-Z]", "", ticker_raw.strip().upper())
        if not ticker_clean or len(ticker_clean) > 10:
            return JsonResponse(
                {
                    "detail": f"ticker must be 1–10 uppercase letters (e.g. 'NVDA'). Got: '{ticker_raw}'"
                },
                status=400,
            )

        try:
            lookback_sessions = max(5, min(20, int(body.get("lookback_sessions", 10))))
        except (ValueError, TypeError):
            lookback_sessions = 10

        filename: str | None = body.get("filename")

        if filename:
            if os.sep in filename or "/" in filename or ".." in filename:
                return JsonResponse(
                    {"detail": "filename must be a plain basename without path separators."},
                    status=400,
                )
            if not filename.lower().endswith(".csv"):
                return JsonResponse({"detail": "Only .csv files are accepted."}, status=400)
            csv_path = os.path.join(_OI_FEED_DIR, filename)
            if not os.path.isfile(csv_path):
                return JsonResponse(
                    {"detail": f"File not found in chain_oi_feed/: {filename}"}, status=404
                )
        else:
            if not os.path.isdir(_OI_FEED_DIR):
                return JsonResponse(
                    {"detail": "No OI chain files found. Upload a CSV first."}, status=404
                )
            candidates = sorted(
                [
                    e
                    for e in os.scandir(_OI_FEED_DIR)
                    if e.name.lower().endswith(".csv") and e.is_file()
                ],
                # Sort by extracted YYYY-MM-DD date — identical key to SwingFilesView —
                # so "Najnowszy" always resolves to the file with the highest calendar
                # date, not just the lexicographically last filename.
                key=lambda e: m.group(1) if (m := _OI_DATE_RE.search(e.name)) else "",
                reverse=True,
            )
            if not candidates:
                return JsonResponse(
                    {"detail": "No OI chain files found in chain_oi_feed/. Upload a CSV first."},
                    status=404,
                )
            csv_path = candidates[0].path

        try:
            result = await anyio.to_thread.run_sync(
                lambda: _run_ticker_search_pipeline(
                    csv_path, ticker_clean, _LAKE_PATH, lookback_sessions
                )
            )
            return JsonResponse(result)
        except Exception as exc:
            return JsonResponse({"detail": f"Ticker search failed: {exc}"}, status=422)


@method_decorator(csrf_exempt, name="dispatch")
class SwingSearchAnalyzeView(View):
    """POST /api/v1/swing/search/analyze — SSE: comprehensive ticker analysis."""

    async def post(self, request) -> StreamingHttpResponse:
        """
        Streams a comprehensive Gemini analysis for a single ticker's full OI picture.

        Args:
            request: Django request. JSON body with ticker, setups, dp_context,
                current_spot_price, scan_date, opex_context, locale.

        Returns:
            StreamingHttpResponse: SSE stream.
        """
        try:
            body = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            body = {}

        ticker: str = body.get("ticker", "").strip()
        if not ticker:

            async def _err():
                yield "event: error\ndata: ticker cannot be empty.\n\n"

            return _sse_response(_err())

        return _sse_response(_stream_ticker_search(body))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sse_response(generator) -> StreamingHttpResponse:
    """Wraps an async generator in a StreamingHttpResponse with SSE headers."""
    response = StreamingHttpResponse(generator, content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response


_OI_DP_BIAS_TO_REGIME: dict[str, str] = {
    "BULLISH": AnalysisFeedback.REGIME_ACCUMULATION,
    "BEARISH": AnalysisFeedback.REGIME_DISTRIBUTION,
    "NEUTRAL": AnalysisFeedback.REGIME_NEUTRAL,
}

_OI_DP_BIAS_TO_VERDICT: dict[str, str] = {
    "BULLISH": AnalysisFeedback.VERDICT_BULLISH,
    "BEARISH": AnalysisFeedback.VERDICT_BEARISH,
    "NEUTRAL": AnalysisFeedback.VERDICT_NEUTRAL,
}


async def _save_oi_feedback(setup: dict, ai_interpretation: str = "") -> None:
    """
    Creates an AnalysisFeedback record after an OI swing AI analysis completes.

    Extracts regime from dark_pool_context.dp_bias_label, regime_score from
    dp_computed_net_cvd, and scan_date from the setup dict. Stores the full
    setup as summary_json and the Gemini response text as ai_interpretation.
    Silently logs and returns on any error so that a persistence failure never
    breaks the SSE stream.

    Args:
        setup (dict): Enriched OI confluence setup dict with dark_pool_context.
        ai_interpretation (str): Full Gemini response text (joined chunks).
    """
    try:
        ticker: str = (setup.get("underlying_symbol") or setup.get("ticker", "UNKNOWN")).upper()
        dp_ctx: dict = setup.get("dark_pool_context") or {}
        bias: str = (dp_ctx.get("dp_bias_label") or "NEUTRAL").upper()

        regime = _OI_DP_BIAS_TO_REGIME.get(bias, AnalysisFeedback.REGIME_NEUTRAL)
        ai_verdict = _OI_DP_BIAS_TO_VERDICT.get(bias, AnalysisFeedback.VERDICT_NEUTRAL)

        # regime_score: normalised net CVD from dark pool context, capped at [-10, 10]
        regime_score: float | None = None
        raw_cvd = dp_ctx.get("dp_computed_net_cvd")
        if raw_cvd is not None:
            try:
                regime_score = max(-10.0, min(10.0, float(raw_cvd) / 1_000_000))
            except (TypeError, ValueError):
                pass

        scan_date_str: str | None = setup.get("scan_date")
        try:
            analysis_date = (
                datetime.date.fromisoformat(scan_date_str)
                if scan_date_str
                else datetime.date.today()
            )
        except ValueError:
            analysis_date = datetime.date.today()

        setup_json: str | None = None
        try:
            setup_json = json.dumps(setup)
        except (TypeError, ValueError):
            pass

        await AnalysisFeedback.objects.acreate(
            ticker=ticker,
            analysis_date=analysis_date,
            analysis_type=AnalysisFeedback.ANALYSIS_TYPE_OI,
            regime=regime,
            regime_score=regime_score,
            ai_verdict=ai_verdict,
            ai_model=AnalysisFeedback.MODEL_GEMINI,
            ai_interpretation=ai_interpretation or None,
            summary_json=setup_json,
        )
    except Exception as exc:
        logger.warning(
            "AnalysisFeedback (OI) save failed for %s: %s", setup.get("underlying_symbol"), exc
        )
