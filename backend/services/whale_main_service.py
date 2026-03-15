"""
whale_main_service.py — Service wrapper for whale_pool_feed.py.

Captures stdout line-by-line into an asyncio.Queue so SSE can stream
it to the frontend in real time. Runs blocking code in a thread pool
to avoid blocking the FastAPI event loop.

Key patches applied before import:
  - matplotlib backend set to 'Agg' (headless, no GUI window)
  - plt.show() replaced with no-op to prevent hang
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import glob
from contextlib import redirect_stdout
from typing import AsyncGenerator

import anyio


def _patch_matplotlib() -> None:
    """Force headless matplotlib backend before any pyplot import."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.show = lambda: None  # type: ignore[assignment]


_patch_matplotlib()

# _REPO_ROOT is still needed for file path resolution (charts, lake files)
# Import of whale_pool_feed works without sys.path hacks because the project
# is installed as an editable package via: pip install -e .
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

import whale_pool_feed as _whale  # noqa: E402

_SENTINEL = object()


class _LiveStringIO(io.StringIO):
    """
    StringIO subclass that pushes each written chunk to an asyncio.Queue
    immediately, enabling real-time SSE streaming instead of buffered delivery.
    """

    def __init__(self, queue: asyncio.Queue, loop: asyncio.AbstractEventLoop) -> None:
        super().__init__()
        self._queue = queue
        self._loop = loop
        self._buf = ""

    def write(self, s: str) -> int:
        self._buf += s
        # Flush complete lines immediately to queue
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._loop.call_soon_threadsafe(self._queue.put_nowait, line)
        return len(s)

    def flush_remaining(self) -> None:
        """Push any leftover buffer content (no trailing newline)."""
        if self._buf.strip():
            self._loop.call_soon_threadsafe(self._queue.put_nowait, self._buf)
            self._buf = ""


async def run_analysis_stream(
    ticker: str,
    min_dom: float = 15.0,
) -> AsyncGenerator[str, None]:
    """
    Runs analyze_quantamental_flow() in a thread, streaming stdout line by line via SSE.

    Uses _LiveStringIO to push lines to the queue in real time as the analysis
    runs — no buffering until completion.

    Args:
        ticker (str): Stock ticker symbol.
        min_dom (float): Minimum DP dominance threshold.

    Yields:
        str: Lines of stdout output from the analysis.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def _run() -> None:
        live = _LiveStringIO(queue, loop)
        try:
            with redirect_stdout(live):
                _whale.analyze_quantamental_flow(ticker.upper(), min_dom=min_dom)
        except Exception as exc:
            loop.call_soon_threadsafe(queue.put_nowait, f"❌ ERROR: {exc}")
        finally:
            live.flush_remaining()
            loop.call_soon_threadsafe(queue.put_nowait, _SENTINEL)

    # Run blocking analysis in a thread — does NOT block event loop
    task = asyncio.ensure_future(anyio.to_thread.run_sync(_run))

    item: object = None
    while True:
        try:
            item = await asyncio.wait_for(queue.get(), timeout=120.0)
        except asyncio.TimeoutError:
            yield "⚠️  Analysis timeout (120s) — check server logs"
            break
        if item is _SENTINEL:
            break
        yield str(item)

    await task


async def run_lake_update_stream(csv_path: str) -> AsyncGenerator[str, None]:
    """
    Runs update_data_lake() in a thread, streaming stdout line by line via SSE.

    Args:
        csv_path (str): Absolute path to the uploaded CSV file.

    Yields:
        str: Lines of stdout output from the ingestion.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def _run() -> None:
        live = _LiveStringIO(queue, loop)
        try:
            with redirect_stdout(live):
                _whale.update_data_lake(csv_path)
        except Exception as exc:
            loop.call_soon_threadsafe(queue.put_nowait, f"❌ ERROR: {exc}")
        finally:
            live.flush_remaining()
            loop.call_soon_threadsafe(queue.put_nowait, _SENTINEL)

    task = asyncio.ensure_future(anyio.to_thread.run_sync(_run))

    item: object = None
    while True:
        try:
            item = await asyncio.wait_for(queue.get(), timeout=120.0)
        except asyncio.TimeoutError:
            yield "⚠️  Lake update timeout (120s)"
            break
        if item is _SENTINEL:
            break
        yield str(item)

    await task


def get_latest_chart(ticker: str) -> str | None:
    """
    Returns the path of the most recent chart PNG for a ticker.

    Args:
        ticker (str): Stock ticker symbol.

    Returns:
        str | None: Relative path from repo root, or None if not found.
    """
    pattern = os.path.join(_REPO_ROOT, "charts_whale", f"{ticker.upper()}_WHALE_CVD_*.png")
    files = sorted(glob.glob(pattern), reverse=True)
    if files:
        return os.path.relpath(files[0], start=_REPO_ROOT)
    return None


def get_lake_session_count() -> int:
    """Returns number of unique daily sessions in the main whale lake."""
    import polars as pl
    lake_path = os.path.join(_REPO_ROOT, "whale_pool_lake.parquet")
    if not os.path.exists(lake_path):
        return 0
    try:
        return len(pl.scan_parquet(lake_path).collect())
    except Exception:
        return 0


def build_summary_json(ticker: str, min_dom: float) -> str:
    """
    Runs a lightweight read from the lake to build a summary JSON for history storage.

    Args:
        ticker (str): Stock ticker symbol.
        min_dom (float): Dominance threshold used for this run.

    Returns:
        str: JSON string with key metrics, or '{}' on failure.
    """
    try:
        import pandas as pd
        df_dp = _whale.get_data_from_lake(ticker)
        if df_dp.empty:
            return "{}"
        recent = df_dp.tail(1).iloc[0]
        summary = {
            "ticker": ticker,
            "min_dom": min_dom,
            "last_date": str(recent.get("Date", "")),
            "dp_total_vol": int(recent.get("DP_Total_Vol_Raw", 0)),
        }
        return json.dumps(summary)
    except Exception:
        return "{}"

