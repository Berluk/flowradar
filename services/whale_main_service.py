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
import glob
import io
import json
import os
from collections.abc import AsyncGenerator
from contextlib import redirect_stdout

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
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

import whale_pool_feed as _whale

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
    force_min_dom: bool = False,
) -> AsyncGenerator[str, None]:
    """
    Runs analyze_quantamental_flow() in a thread, streaming stdout line by line via SSE.

    Uses _LiveStringIO to push lines to the queue in real time as the analysis
    runs — no buffering until completion.

    Args:
        ticker (str): Stock ticker symbol.
        min_dom (float): Minimum DP dominance threshold.
        force_min_dom (bool): When True, bypasses Dynamic_Dom_Threshold and uses min_dom directly.

    Yields:
        str: Lines of stdout output from the analysis.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def _run() -> None:
        live = _LiveStringIO(queue, loop)
        try:
            with redirect_stdout(live):
                _whale.analyze_quantamental_flow(
                    ticker.upper(), min_dom=min_dom, force_min_dom=force_min_dom
                )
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
        except TimeoutError:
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
        except TimeoutError:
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


def get_lake_latest_date() -> str | None:
    """
    Returns the most recent trading date (YYYY-MM-DD) present in the main whale lake.

    Used by the API so the frontend can display whether a cached AI analysis
    was generated against current or stale lake data.

    Returns:
        str | None: ISO date string (e.g. '2026-03-20'), or None if lake is missing/empty.
    """
    import polars as pl

    lake_path = os.path.join(_REPO_ROOT, "whale_pool_lake.parquet")
    if not os.path.exists(lake_path):
        return None
    try:
        df = pl.scan_parquet(lake_path).select("date").collect()
        val = df["date"].max()
        return str(val)[:10] if val is not None else None
    except Exception:
        return None


def build_summary_json(ticker: str, min_dom: float, force_min_dom: bool = False) -> str:
    """
    Runs a lightweight metrics pipeline to build a rich summary JSON for AI interpretation.

    Calls whale_pool_feed.compute_flow_summary() which reruns the full computation
    silently (no stdout) and returns structured metrics including regime, CVD sums,
    block flow bias, dominance, and whale trade counts.

    Args:
        ticker (str): Stock ticker symbol.
        min_dom (float): Dominance threshold used for this run.
        force_min_dom (bool): When True, bypasses Dynamic_Dom_Threshold and uses min_dom directly.

    Returns:
        str: JSON string with key metrics, or '{}' on failure.
    """
    try:
        summary = _whale.compute_flow_summary(ticker, min_dom=min_dom, force_min_dom=force_min_dom)
        return json.dumps(summary)
    except Exception:
        return "{}"


def build_history_snapshot(ticker: str, n: int = 60) -> str:
    """
    Builds a plain-text statistical table of the last N lake sessions for a ticker.

    Reads the main whale lake and formats key flow metrics chronologically so
    the AI model can detect gradual trend shifts (e.g. declining block CVD or
    shrinking whale trade count) that would be invisible in per-session alert lines.

    This snapshot is injected into the Gemini prompt verbatim, bypassing the
    signal-filtering step, ensuring quiet sessions are never silently dropped.

    Args:
        ticker (str): Stock ticker symbol.
        n (int): Number of most-recent sessions to include. Defaults to 60 to
            capture a full institutional accumulation/distribution cycle (~3 months).

    Returns:
        str: Fixed-width plain-text table, or '' if the lake is missing/empty
             for this ticker.
    """
    import polars as pl

    lake_path = os.path.join(_REPO_ROOT, "whale_pool_lake.parquet")
    if not os.path.exists(lake_path):
        return ""

    try:
        df = (
            pl.scan_parquet(lake_path)
            .filter(pl.col("ticker") == ticker.upper())
            .select(
                [
                    "date",
                    "DP_Total_Vol_Raw",
                    "DP_CVD_Block",
                    "DP_Weighted_Net_CVD",
                    "DP_Whale_Trade_Count",
                    "DP_Block_Trade_Count",
                    "DP_Block_Buy_Vol",
                    "DP_Block_Sell_Vol",
                ]
            )
            .sort("date", descending=True)
            .limit(n)
            .collect()
            .sort("date")  # chronological order in output
        )
    except Exception:
        return ""

    if df.is_empty():
        return ""

    # Block bias = (buy − sell) / (buy + sell) × 100 → range −100..+100 %
    df = df.with_columns(
        pl.when((pl.col("DP_Block_Buy_Vol") + pl.col("DP_Block_Sell_Vol")) > 0)
        .then(
            (
                (pl.col("DP_Block_Buy_Vol") - pl.col("DP_Block_Sell_Vol"))
                / (pl.col("DP_Block_Buy_Vol") + pl.col("DP_Block_Sell_Vol"))
                * 100.0
            ).round(1)
        )
        .otherwise(None)
        .alias("block_bias_pct")
    )

    header = (
        f"{'date':<12} "
        f"{'dp_vol_raw':>12} "
        f"{'cvd_block':>12} "
        f"{'net_cvd':>12} "
        f"{'whales':>7} "
        f"{'blk_cnt':>7} "
        f"{'blk_bias%':>10}"
    )
    sep = "─" * len(header)

    rows: list[str] = []
    for r in df.iter_rows(named=True):
        bias_raw = r["block_bias_pct"]
        bias = f"{bias_raw:+.1f}%" if bias_raw is not None else "    N/A"
        cvd_block = r["DP_CVD_Block"] or 0.0
        net_cvd = r["DP_Weighted_Net_CVD"] or 0.0
        blk_cnt = r.get("DP_Block_Trade_Count") or 0
        rows.append(
            f"{r['date']:<12} "
            f"{r['DP_Total_Vol_Raw']:>12,} "
            f"{cvd_block:>+12,.0f} "
            f"{net_cvd:>+12,.0f} "
            f"{r['DP_Whale_Trade_Count']:>7} "
            f"{blk_cnt:>7} "
            f"{bias:>10}"
        )

    legend = (
        "Columns: date | dp_vol_raw=raw dark-pool volume | cvd_block=block CVD "
        "(positive=net buying, negative=net selling) | net_cvd=weighted net CVD "
        "| whales=whale trade count | blk_cnt=confirmed-direction block print count "
        "| blk_bias%=block buy/(buy+sell) directional bias"
    )
    return f"{header}\n{sep}\n" + "\n".join(rows) + f"\n\n{legend}"
