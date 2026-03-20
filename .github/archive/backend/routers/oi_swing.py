"""
oi_swing.py — FastAPI router for OI Swing Scanner pipeline.

Endpoints:
    GET  /api/v1/swing/files            — list CSVs already in chain_oi_feed/
    POST /api/v1/swing/scan             — upload new OI chain CSV → full enriched JSON
    POST /api/v1/swing/scan-from-disk   — scan an existing file from chain_oi_feed/
    POST /api/v1/swing/analyze/batch    — SSE stream: batch Gemini scan overview
    POST /api/v1/swing/analyze/ticker   — SSE stream: single-setup deep-dive

Pipeline per request:
    scan / scan-from-disk:
        oi_swing_scanner → oi_confluence_service → JSON
    batch:
        list[setup] → gemini_oi_service.stream_batch_summary → SSE
    ticker:
        single setup → gemini_oi_service.stream_swing_interpretation → SSE

CORS:
    Handled globally in main.py via CORSMiddleware (localhost:5173 + localhost:3000).
    No router-level CORS configuration required.

Thread pool usage:
    All blocking Polars I/O (CSV parsing, Parquet reads, aggregations) runs via
    anyio.to_thread.run_sync() to avoid blocking the FastAPI event loop.
    Gemini SSE generators are native async — they run directly on the event loop.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from collections.abc import AsyncGenerator
from typing import Any

import anyio
from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

# ---------------------------------------------------------------------------
# Path setup — resolve project root so root-level modules are importable
# ---------------------------------------------------------------------------

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

# Lake path used by confluence service — can be overridden via env var
_LAKE_PATH = os.path.join(_REPO_ROOT, "whale_pool_lake.parquet")

# OI feed directory — mirrors the dark_pool_feed/ pattern for source CSVs
_OI_FEED_DIR = os.path.join(_REPO_ROOT, "chain_oi_feed")
_OI_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")

router = APIRouter(prefix="/api/v1/swing", tags=["oi-swing"])


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------


class ScanFromDiskRequest(BaseModel):
    """Payload for scanning an existing file from chain_oi_feed/."""

    filename: str = Field(
        ...,
        description="Filename to scan, e.g. 'chain-oi-changes-2026-03-16.csv'. "
        "Must already exist in chain_oi_feed/.",
    )
    top_n: int = Field(default=50, ge=1, le=200)
    lookback_sessions: int = Field(default=10, ge=5, le=20)


class SwingAnalyzeBatchRequest(BaseModel):
    """Payload for the batch Gemini scan overview endpoint."""

    setups: list[dict[str, Any]] = Field(
        ...,
        description=(
            "List of enriched setup dicts from /scan. "
            "May be the full list or a user-selected subset."
        ),
    )
    locale: str = Field(
        default="en",
        description="Response language: 'en' (English) or 'pl' (Polish).",
    )


class SwingAnalyzeTickerRequest(BaseModel):
    """Payload for the single-setup deep-dive Gemini endpoint."""

    setup: dict[str, Any] = Field(
        ...,
        description=(
            "A single fully-enriched setup dict from /scan (must contain dark_pool_context node)."
        ),
    )
    locale: str = Field(
        default="en",
        description="Response language: 'en' (English) or 'pl' (Polish).",
    )


class TickerSearchRequest(BaseModel):
    """Payload for the ticker lookup endpoint."""

    ticker: str = Field(
        ...,
        description=(
            "Ticker symbol to look up (case-insensitive), e.g. 'NVDA'. "
            "Returns all DTE 30–45 contracts from the specified OI chain file."
        ),
    )
    filename: str | None = Field(
        default=None,
        description=(
            "OI chain CSV basename from chain_oi_feed/ to search in. "
            "When None, the most recent file in chain_oi_feed/ is used."
        ),
    )
    lookback_sessions: int = Field(default=10, ge=5, le=20)


class TickerSearchAnalyzeRequest(BaseModel):
    """Payload for streaming AI analysis of a ticker search result."""

    ticker: str = Field(..., description="Ticker symbol returned by /search.")
    setups: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Setups list from /search response (may be empty).",
    )
    dp_context: dict[str, Any] = Field(
        default_factory=dict,
        description="dp_context node from /search response.",
    )
    current_spot_price: float | None = None
    scan_date: str = ""
    opex_context: dict[str, Any] | None = None
    locale: str = Field(
        default="en",
        description="Response language: 'en' (English) or 'pl' (Polish).",
    )


# ---------------------------------------------------------------------------
# OI feed persistence helpers
# ---------------------------------------------------------------------------


def _resolve_oi_date(filename: str, content: bytes) -> str | None:
    """
    Extracts the scan date from the uploaded OI CSV filename or first data row.

    Strategy 1: parse YYYY-MM-DD from filename
        (e.g. chain-oi-changes-2026-03-16.csv → 2026-03-16).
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

    # Fallback: sniff curr_date column from first row
    import csv
    import io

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

    Idempotent: skips if the target file already exists (same date already
    uploaded). Returns the path regardless of whether a write was performed.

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


# Minimum set of columns that MUST be present in a valid OI chain CSV.
# Dark pool feed CSVs have completely different columns (ticker, executed_at, etc.)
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

# Columns that identify a dark pool feed CSV — used for a targeted error message.
_DP_FEED_SIGNATURE: frozenset[str] = frozenset({"executed_at", "nbbo_ask", "trade_code"})


def _validate_oi_chain_csv(csv_path: str) -> None:
    """
    Reads only the CSV header row and checks that required OI chain columns
    are present.  Raises ValueError with a user-friendly message on failure.

    This guard runs BEFORE the full Polars pipeline so that wrong-file mistakes
    surface as a clean 400 / 422 instead of a cryptic Polars SchemaError.

    Args:
        csv_path (str): Path to the CSV file to validate (can be temp path).

    Raises:
        ValueError: If required columns are missing or the file looks like a
                    dark pool feed file.
    """
    import csv as _csv

    with open(csv_path, newline="", encoding="utf-8", errors="replace") as fh:
        reader = _csv.reader(fh)
        try:
            header = next(reader)
        except StopIteration:
            raise ValueError("CSV file is empty.")

    columns = frozenset(c.strip() for c in header)

    # Detect dark pool feed file by signature columns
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
# Blocking pipeline — runs in anyio thread pool
# ---------------------------------------------------------------------------


def _run_scan_pipeline(
    csv_path: str,
    lake_path: str,
    top_n: int,
    lookback_sessions: int,
) -> dict[str, Any]:
    """
    Executes the full synchronous scan + confluence pipeline in a thread.

    Runs in anyio.to_thread.run_sync() to avoid blocking the FastAPI event loop.

    Stages:
        1. oi_swing_scanner.scan_oi_anomalies()   — CSV parsing + filter pipeline
        2. oi_swing_scanner.scan_summary()         — aggregate stats for response header
        3. oi_swing_scanner.top_setups()           — slice top N as list[dict]
        4. oi_confluence_service.enrich_with_dp_context() — LEFT JOIN with DP lake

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

    # Validate schema first — fast header-only read, no Polars involved.
    # Raises ValueError with a clear message if the file is wrong type.
    _validate_oi_chain_csv(csv_path)

    df = scanner.scan_oi_anomalies(csv_path)
    summary = scanner.scan_summary(df)
    setups = scanner.top_setups(df, n=top_n)
    enriched = confluence.enrich_with_dp_context(
        setups,
        lake_path=lake_path,
        lookback_sessions=lookback_sessions,
    )
    return {
        "scan_summary": summary,
        "setups": enriched,
    }


def _run_ticker_search_pipeline(
    csv_path: str,
    ticker: str,
    lake_path: str,
    lookback_sessions: int,
) -> dict[str, Any]:
    """
    Executes the single-ticker OI lookup + DP enrichment pipeline.

    Runs scan_ticker_all() — no spike-qualification thresholds — so the
    complete DTE 30–45 picture for the ticker is returned regardless of
    whether any individual contract qualified as an anomaly spike.

    Runs in anyio.to_thread.run_sync() to avoid blocking the FastAPI event loop.

    Stages:
        1. oi_swing_scanner.scan_ticker_all()      — CSV parse, base filters only
        2. oi_confluence_service.enrich_with_dp_context() — LEFT JOIN with DP lake
        3. If no contracts found, enrich a dummy setup to still return DP context

    Args:
        csv_path (str): Absolute path to the OI chain CSV.
        ticker (str): Ticker to look up (will be uppercased internally).
        lake_path (str): Absolute path to whale_pool_lake.parquet.
        lookback_sessions (int): DP lookback window size (sessions).

    Returns:
        dict[str, Any]: Response dict with keys:
            ticker, scan_date, found, setups_count,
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
        # No contracts in the DTE 30–45 window — still fetch DP context + spot price
        # via a dummy setup so the AI can still run a DP-only analysis.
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

    # DP context and spot price are identical for every row of the same ticker
    # (aggregated at ticker level by enrich_with_dp_context).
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
# SSE generator helpers
# ---------------------------------------------------------------------------


async def _stream_batch(
    setups: list[dict[str, Any]],
    locale: str,
) -> AsyncGenerator[dict, None]:
    """
    Wraps gemini_oi_service.stream_batch_summary() as an SSE event generator.

    SSE event schema:
        event='chunk'  → data: JSON-encoded text chunk (append to display buffer)
        event='done'   → data: JSON { status, total_setups }
        event='error'  → data: error message string

    Args:
        setups (list[dict[str, Any]]): Enriched setups from /scan.
        locale (str): Response language ('en' or 'pl').

    Yields:
        dict: SSE event dicts.
    """
    from backend.services import gemini_oi_service

    try:
        async for chunk in gemini_oi_service.stream_batch_summary(setups, locale=locale):
            yield {"event": "chunk", "data": json.dumps(chunk)}

        yield {
            "event": "done",
            "data": json.dumps({"status": "ok", "total_setups": len(setups)}),
        }

    except RuntimeError as exc:
        yield {"event": "error", "data": str(exc)}
    except Exception as exc:
        yield {"event": "error", "data": f"Unexpected error in batch analysis: {exc}"}


async def _stream_ticker(
    setup: dict[str, Any],
    locale: str,
) -> AsyncGenerator[dict, None]:
    """
    Wraps gemini_oi_service.stream_swing_interpretation() as an SSE event generator.

    SSE event schema:
        event='chunk'  → data: JSON-encoded text chunk
        event='done'   → data: JSON { status, ticker }
        event='error'  → data: error message string

    Args:
        setup (dict[str, Any]): Single enriched setup dict with dark_pool_context.
        locale (str): Response language ('en' or 'pl').

    Yields:
        dict: SSE event dicts.
    """
    from backend.services import gemini_oi_service

    ticker = setup.get("underlying_symbol") or setup.get("ticker", "UNKNOWN")

    try:
        async for chunk in gemini_oi_service.stream_swing_interpretation(setup, locale=locale):
            yield {"event": "chunk", "data": json.dumps(chunk)}

        yield {
            "event": "done",
            "data": json.dumps({"status": "ok", "ticker": ticker}),
        }

    except RuntimeError as exc:
        yield {"event": "error", "data": str(exc)}
    except Exception as exc:
        yield {"event": "error", "data": f"Unexpected error in ticker analysis: {exc}"}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/files", summary="List OI chain CSVs available in chain_oi_feed/")
async def list_oi_files() -> list[dict[str, Any]]:
    """
    Returns all OI chain CSV files already on disk in ``chain_oi_feed/``,
    sorted by date descending (newest first).

    Each entry contains:
        filename  — basename only (e.g. chain-oi-changes-2026-03-16.csv)
        date      — ISO date string extracted from the filename (YYYY-MM-DD)
        size_kb   — file size in kilobytes (rounded to 1 decimal)

    Returns:
        list[dict]: Sorted list of available file descriptors.
    """
    if not os.path.isdir(_OI_FEED_DIR):
        return []

    files: list[dict[str, Any]] = []
    for entry in os.scandir(_OI_FEED_DIR):
        if not entry.name.lower().endswith(".csv") or not entry.is_file():
            continue
        m = _OI_DATE_RE.search(entry.name)
        date_str = m.group(1) if m else ""
        size_kb = round(entry.stat().st_size / 1024, 1)
        files.append({"filename": entry.name, "date": date_str, "size_kb": size_kb})

    # Sort newest first (ISO date strings sort lexicographically = chronologically)
    files.sort(key=lambda f: f["date"], reverse=True)
    return files


@router.post("/scan", summary="Upload OI chain CSV and run full scan pipeline")
async def scan_oi(
    file: UploadFile = File(..., description="chain-oi-changes-YYYY-MM-DD.csv"),
    top_n: int = Query(
        default=50,
        ge=1,
        le=200,
        description="Maximum number of qualified setups to enrich and return.",
    ),
    lookback_sessions: int = Query(
        default=10,
        ge=5,
        le=20,
        description="Dark Pool lookback window in trading sessions (5–20).",
    ),
) -> dict[str, Any]:
    """
    Accepts a daily OI chain CSV, runs the full scan + DP confluence pipeline,
    and returns the enriched setup list as JSON.

    After a successful upload the file is persisted to ``chain_oi_feed/`` —
    subsequent scans can use POST /scan-from-disk without re-uploading.

    Args:
        file (UploadFile): OI chain CSV — ``chain-oi-changes-YYYY-MM-DD.csv``.
        top_n (int): Number of setups to return (default 50, max 200).
        lookback_sessions (int): DP lookback window (default 10).

    Returns:
        dict: ``{ scan_summary: {...}, setups: [...] }``

    Raises:
        HTTPException 400: If file is not a .csv.
        HTTPException 422: If the CSV cannot be parsed or has no qualified setups.
    """
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are accepted.")

    content = await file.read()

    # Validate schema using a temp file — BEFORE persisting to chain_oi_feed/.
    # This prevents dark pool feed files from ever landing in the wrong directory.
    with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    try:
        _validate_oi_chain_csv(tmp_path)
    except ValueError as exc:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise HTTPException(status_code=400, detail=str(exc))

    # Schema is valid — now safe to persist permanently
    _persist_oi_csv(file.filename, content)

    try:
        result = await anyio.to_thread.run_sync(
            lambda: _run_scan_pipeline(tmp_path, _LAKE_PATH, top_n, lookback_sessions)
        )
        return result
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Scan pipeline failed: {exc}") from exc
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


@router.post(
    "/scan-from-disk",
    summary="Scan an OI chain CSV already in chain_oi_feed/ (no re-upload needed)",
)
async def scan_oi_from_disk(body: ScanFromDiskRequest) -> dict[str, Any]:
    """
    Runs the full scan + DP confluence pipeline on a CSV file that is already
    present in ``chain_oi_feed/``.

    This is the primary scan path for repeat use — after the first upload the
    file is persisted on disk and this endpoint removes the need to re-upload
    the same data every session.

    Args:
        body (ScanFromDiskRequest): { filename, top_n, lookback_sessions }

    Returns:
        dict: ``{ scan_summary: {...}, setups: [...] }``

    Raises:
        HTTPException 400: If filename is not a .csv or contains path traversal.
        HTTPException 404: If the file does not exist in chain_oi_feed/.
        HTTPException 422: If the pipeline fails (bad schema, no setups, etc.).
    """
    # Security: reject any filename that contains path separators
    if os.sep in body.filename or "/" in body.filename or ".." in body.filename:
        raise HTTPException(
            status_code=400,
            detail="filename must be a plain basename without path separators.",
        )
    if not body.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are accepted.")

    csv_path = os.path.join(_OI_FEED_DIR, body.filename)
    if not os.path.isfile(csv_path):
        raise HTTPException(
            status_code=404,
            detail=f"File not found in chain_oi_feed/: {body.filename}",
        )

    try:
        result = await anyio.to_thread.run_sync(
            lambda: _run_scan_pipeline(csv_path, _LAKE_PATH, body.top_n, body.lookback_sessions)
        )
        return result
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Scan pipeline failed: {exc}") from exc


@router.post(
    "/analyze/batch",
    summary="SSE: Gemini batch overview of scan results",
)
async def analyze_batch(body: SwingAnalyzeBatchRequest) -> EventSourceResponse:
    """
    SSE endpoint: streams a Gemini market-overview analysis for a list of setups.

    Sends the setup list (compressed to 14 key fields per setup server-side)
    to ``gemini_oi_service.stream_batch_summary()``, which asks Gemini to:
        - Identify the 3–5 highest-conviction setups with rationale
        - Provide a macro institutional sentiment read
        - Flag red flags across the batch

    The client should listen for:
        event='chunk' → append JSON.parse(data) to the display buffer
        event='done'  → analysis complete, data: { status, total_setups }
        event='error' → display error message

    Args:
        body (SwingAnalyzeBatchRequest): { setups: [...], locale: "en"|"pl" }

    Returns:
        EventSourceResponse: SSE stream of Gemini analysis chunks.

    Raises:
        HTTPException 400: If setups list is empty.
    """
    if not body.setups:
        raise HTTPException(status_code=400, detail="setups list cannot be empty.")

    return EventSourceResponse(_stream_batch(body.setups, locale=body.locale))


@router.post(
    "/analyze/ticker",
    summary="SSE: Gemini deep-dive analysis for a single setup",
)
async def analyze_ticker(body: SwingAnalyzeTickerRequest) -> EventSourceResponse:
    """
    SSE endpoint: streams a full Gemini deep-dive analysis for a single setup.

    Passes the complete enriched setup (including ``dark_pool_context``) to
    ``gemini_oi_service.stream_swing_interpretation()``, which evaluates:
        - Confluence status interpretation (CONVERGENT / DIVERGENT rationale)
        - Dark Pool 10-session read
        - Execution plan: Option A (stock) and/or Option B (spread)
        - Risk assessment (earnings, ETF flag, avg_fill_price lottery check)
        - Conviction score 1–10

    The client should listen for:
        event='chunk' → append JSON.parse(data) to the display buffer
        event='done'  → analysis complete, data: { status, ticker }
        event='error' → display error message

    Args:
        body (SwingAnalyzeTickerRequest): { setup: {...}, locale: "en"|"pl" }

    Returns:
        EventSourceResponse: SSE stream of Gemini analysis chunks.

    Raises:
        HTTPException 400: If setup dict is empty or missing required fields.
    """
    if not body.setup:
        raise HTTPException(status_code=400, detail="setup cannot be empty.")

    if not body.setup.get("underlying_symbol") and not body.setup.get("ticker"):
        raise HTTPException(
            status_code=400,
            detail="setup must contain 'underlying_symbol' or 'ticker' field.",
        )

    if "dark_pool_context" not in body.setup:
        raise HTTPException(
            status_code=400,
            detail=(
                "setup must contain 'dark_pool_context' node. "
                "Run /scan first to get enriched setups."
            ),
        )

    return EventSourceResponse(_stream_ticker(body.setup, locale=body.locale))


# ---------------------------------------------------------------------------
# Ticker Search endpoints — fully isolated from the scan / analyze paths.
# ---------------------------------------------------------------------------


async def _stream_ticker_search(
    body: TickerSearchAnalyzeRequest,
) -> AsyncGenerator[dict, None]:
    """
    Wraps gemini_oi_service.stream_ticker_search_analysis() as SSE events.

    SSE event schema:
        event='chunk'  → data: JSON-encoded text chunk
        event='done'   → data: JSON { status, ticker }
        event='error'  → data: error message string

    Args:
        body (TickerSearchAnalyzeRequest): Request payload with ticker,
            setups, dp_context, current_spot_price, scan_date, opex_context,
            locale.

    Yields:
        dict: SSE event dicts.
    """
    from backend.services import gemini_oi_service

    ticker = body.ticker.strip().upper() or "UNKNOWN"

    try:
        async for chunk in gemini_oi_service.stream_ticker_search_analysis(
            ticker=ticker,
            setups=body.setups,
            dp_context=body.dp_context,
            current_spot_price=body.current_spot_price,
            scan_date=body.scan_date,
            opex_context=body.opex_context,
            locale=body.locale,
        ):
            yield {"event": "chunk", "data": json.dumps(chunk)}

        yield {
            "event": "done",
            "data": json.dumps({"status": "ok", "ticker": ticker}),
        }

    except RuntimeError as exc:
        yield {"event": "error", "data": str(exc)}
    except Exception as exc:
        yield {"event": "error", "data": f"Unexpected error in ticker search analysis: {exc}"}


@router.post(
    "/search",
    summary="Ticker lookup: all DTE 30–45 contracts for a single ticker",
)
async def search_ticker(body: TickerSearchRequest) -> dict[str, Any]:
    """
    Returns the complete DTE 30–45 OI picture for a single ticker from an
    existing OI chain CSV, enriched with Dark Pool context.

    Unlike ``/scan`` (which enforces spike-tier thresholds and returns only
    the top N anomaly setups across all tickers), this endpoint returns ALL
    contracts for the requested ticker in the 30–45 DTE window — qualified
    or not — making it suitable for targeted single-stock analysis.

    When ``filename`` is omitted, the most recently uploaded file in
    ``chain_oi_feed/`` is used automatically.

    Args:
        body (TickerSearchRequest): { ticker, filename?, lookback_sessions }

    Returns:
        dict: Response with keys:
            ticker, scan_date, found, setups_count,
            current_spot_price, dp_context, opex_context, setups.

    Raises:
        HTTPException 400: If ticker format is invalid or filename is unsafe.
        HTTPException 404: If no CSV files exist in chain_oi_feed/.
        HTTPException 422: If the pipeline fails.
    """
    # Validate ticker — letters only, 1–8 chars (handles A–Z tickers + BRK.B etc.)
    ticker_clean = re.sub(r"[^A-Z]", "", body.ticker.strip().upper())
    if not ticker_clean or len(ticker_clean) > 10:
        raise HTTPException(
            status_code=400,
            detail=(
                f"ticker must be 1–10 uppercase letters (e.g. 'NVDA', 'BRK'). Got: '{body.ticker}'"
            ),
        )

    # Resolve CSV path
    if body.filename:
        # Security: reject path traversal
        if os.sep in body.filename or "/" in body.filename or ".." in body.filename:
            raise HTTPException(
                status_code=400,
                detail="filename must be a plain basename without path separators.",
            )
        if not body.filename.lower().endswith(".csv"):
            raise HTTPException(status_code=400, detail="Only .csv files are accepted.")
        csv_path = os.path.join(_OI_FEED_DIR, body.filename)
        if not os.path.isfile(csv_path):
            raise HTTPException(
                status_code=404,
                detail=f"File not found in chain_oi_feed/: {body.filename}",
            )
    else:
        # Use most recent file — sorted by basename (ISO date → lexicographic = chronological)
        if not os.path.isdir(_OI_FEED_DIR):
            raise HTTPException(
                status_code=404,
                detail="No OI chain files found. Upload a CSV first.",
            )
        candidates = sorted(
            [
                e
                for e in os.scandir(_OI_FEED_DIR)
                if e.name.lower().endswith(".csv") and e.is_file()
            ],
            key=lambda e: e.name,
            reverse=True,
        )
        if not candidates:
            raise HTTPException(
                status_code=404,
                detail="No OI chain files found in chain_oi_feed/. Upload a CSV first.",
            )
        csv_path = candidates[0].path

    try:
        result = await anyio.to_thread.run_sync(
            lambda: _run_ticker_search_pipeline(
                csv_path, ticker_clean, _LAKE_PATH, body.lookback_sessions
            )
        )
        return result
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Ticker search failed: {exc}") from exc


@router.post(
    "/search/analyze",
    summary="SSE: Gemini comprehensive analysis for a single ticker's full OI picture",
)
async def analyze_ticker_search(body: TickerSearchAnalyzeRequest) -> EventSourceResponse:
    """
    SSE endpoint: streams a comprehensive Gemini analysis for a single ticker's
    complete DTE 30–45 OI picture.

    Unlike ``/analyze/ticker`` (single qualified setup deep-dive), this endpoint
    receives ALL available OI contracts for a ticker — qualified or not — and asks
    Gemini to evaluate the full institutional positioning holistically:
        - OI structure map across all strikes (call wall / put wall)
        - Directional thesis combining OI chain + 10-session DP context
        - Best premium-selling setup from the full picture
        - Risk assessment (earnings, ETF, OpEx)
        - Conviction score 1–10

    Works even when ``setups`` is empty — in that case Gemini performs a DP-only
    analysis (no OI data in the 30–45 window for today's report).

    Args:
        body (TickerSearchAnalyzeRequest): { ticker, setups, dp_context,
            current_spot_price, scan_date, opex_context, locale }

    Returns:
        EventSourceResponse: SSE stream.

    Raises:
        HTTPException 400: If ticker is empty.
    """
    if not body.ticker.strip():
        raise HTTPException(status_code=400, detail="ticker cannot be empty.")

    return EventSourceResponse(_stream_ticker_search(body))
