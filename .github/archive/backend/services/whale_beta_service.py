"""
whale_beta_service.py — Service wrapper for whale_pool_feed_beta.py.

Mirrors whale_main_service.py but wired to the BETA engine:
  - Imports whale_pool_feed_beta
  - Calls analyze_quantamental_flow_beta()
  - Reads/writes to whale_pool_lake_beta.parquet
  - Charts served from charts_whale_beta/
  - Exposes get_last_audit_json() for the Beta UI audit panel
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

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

import whale_pool_feed_beta as _whale_beta

_SENTINEL = object()


class _LiveStringIO(io.StringIO):
    """
    StringIO subclass that pushes each written chunk to an asyncio.Queue
    immediately, enabling real-time SSE streaming.
    """

    def __init__(self, queue: asyncio.Queue, loop: asyncio.AbstractEventLoop) -> None:
        super().__init__()
        self._queue = queue
        self._loop = loop
        self._buf = ""

    def write(self, s: str) -> int:
        self._buf += s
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
    lang: str = "en",
) -> AsyncGenerator[str, None]:
    """
    Runs analyze_quantamental_flow_beta() in a thread, streaming stdout via SSE.

    Args:
        ticker (str): Stock ticker symbol.
        min_dom (float): Minimum DP dominance threshold.
        lang (str): Output language for interpretation lines — 'en' or 'pl'.

    Yields:
        str: Lines of stdout output from the beta analysis.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def _run() -> None:
        live = _LiveStringIO(queue, loop)
        try:
            with redirect_stdout(live):
                _whale_beta.analyze_quantamental_flow_beta(
                    ticker.upper(), min_dom=min_dom, lang=lang
                )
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
            yield "⚠️  Beta analysis timeout (120s) — check server logs"
            break
        if item is _SENTINEL:
            break
        yield str(item)

    await task


async def run_lake_update_stream(csv_path: str) -> AsyncGenerator[str, None]:
    """
    Runs update_data_lake_beta() in a thread, streaming stdout via SSE.

    Args:
        csv_path (str): Absolute path to the uploaded CSV file.

    Yields:
        str: Lines of stdout output from the beta ingestion.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def _run() -> None:
        live = _LiveStringIO(queue, loop)
        try:
            with redirect_stdout(live):
                _whale_beta.update_data_lake_beta(csv_path)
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
            yield "⚠️  Beta lake update timeout (120s)"
            break
        if item is _SENTINEL:
            break
        yield str(item)

    await task


async def run_validator_stream(
    min_sessions: int = 10,
    min_adv_usd: float = 1_000_000.0,
    top_n: int = 50,
) -> AsyncGenerator[str, None]:
    """
    Runs validate_cvd_predictiveness() in a thread, streaming stdout via SSE.

    Zero external API calls — uses VWAP proxy from lake (T+1 already in parquet).

    Args:
        min_sessions (int): Minimum sessions per ticker for inclusion.
        min_adv_usd (float): Minimum avg daily DP value to filter penny stocks.
        top_n (int): Number of top tickers to return.

    Yields:
        str: Lines of stdout output from the cross-sectional validator.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def _run() -> None:
        live = _LiveStringIO(queue, loop)
        try:
            with redirect_stdout(live):
                result_df = _whale_beta.validate_cvd_predictiveness(
                    min_sessions=min_sessions,
                    min_adv_usd=min_adv_usd,
                    top_n=top_n,
                )
                if not result_df.empty:
                    loop.call_soon_threadsafe(
                        queue.put_nowait,
                        f"__VALIDATOR_RESULT__{result_df.to_json(orient='records')}",
                    )
        except Exception as exc:
            loop.call_soon_threadsafe(queue.put_nowait, f"❌ ERROR: {exc}")
        finally:
            live.flush_remaining()
            loop.call_soon_threadsafe(queue.put_nowait, _SENTINEL)

    task = asyncio.ensure_future(anyio.to_thread.run_sync(_run))

    item: object = None
    while True:
        try:
            item = await asyncio.wait_for(queue.get(), timeout=300.0)
        except TimeoutError:
            yield "⚠️  Validator timeout (300s)"
            break
        if item is _SENTINEL:
            break
        yield str(item)

    await task


def get_latest_chart(ticker: str) -> str | None:
    """
    Returns the path of the most recent BETA chart PNG for a ticker.

    Args:
        ticker (str): Stock ticker symbol.

    Returns:
        str | None: Relative path from repo root, or None if not found.
    """
    pattern = os.path.join(
        _REPO_ROOT, "charts_whale_beta", f"{ticker.upper()}_WHALE_CVD_BETA_*.png"
    )
    files = sorted(glob.glob(pattern), reverse=True)
    if files:
        return os.path.relpath(files[0], start=_REPO_ROOT)
    return None


def get_lake_session_count() -> int:
    """Returns number of unique daily sessions in the beta whale lake."""
    import polars as pl

    lake_path = os.path.join(_REPO_ROOT, "whale_pool_lake_beta.parquet")
    if not os.path.exists(lake_path):
        return 0
    try:
        return len(pl.scan_parquet(lake_path).collect())
    except Exception:
        return 0


def get_last_audit_json() -> str:
    """
    Returns the JSON audit report from the last analyze_quantamental_flow_beta() call.

    Used by the Beta UI to populate the Data Quality Audit panel.

    Returns:
        str: JSON string with audit results, or '{}' if no analysis has run yet.
    """
    return getattr(_whale_beta.analyze_quantamental_flow_beta, "_last_audit_json", "{}")


def build_summary_json(ticker: str, min_dom: float) -> str:
    """
    Builds a summary JSON for history storage after a beta analysis run.

    Args:
        ticker (str): Stock ticker symbol.
        min_dom (float): Dominance threshold used for this run.

    Returns:
        str: JSON string with key metrics, or '{}' on failure.
    """
    try:
        df_dp = _whale_beta.get_data_from_lake_beta(ticker)
        if df_dp.empty:
            return "{}"
        recent = df_dp.tail(1).iloc[0]
        summary = {
            "ticker": ticker,
            "min_dom": min_dom,
            "mode": "beta",
            "last_date": str(recent.get("Date", "")),
            "dp_total_vol": int(recent.get("DP_Total_Vol_Raw", 0)),
            "audit": json.loads(get_last_audit_json()),
        }
        return json.dumps(summary)
    except Exception:
        return "{}"


async def compute_compare_metrics(ticker: str) -> dict:
    """
    Computes Main vs Beta key metrics for a ticker without running full analysis.

    Runs in a thread to avoid blocking the event loop.
    Returns a structured dict showing exactly where/how Beta differs from Main.

    Args:
        ticker (str): Stock ticker symbol.

    Returns:
        dict: Comparison metrics including noise floor, CVD difference, and impact.
    """

    def _run() -> dict:
        import sys

        sys.path.insert(0, _REPO_ROOT)
        import pandas as pd

        try:
            df_dp = _whale_beta.get_data_from_lake_beta(ticker)
            if df_dp.empty:
                return {"ticker": ticker, "error": "No data in beta lake"}

            pub = _whale_beta.get_public_market_context(
                ticker, df_dp["Date"].min(), df_dp["Date"].max()
            )
            if pub.empty:
                return {"ticker": ticker, "error": "Yahoo Finance fetch failed"}

            df = (
                pd.merge(pub, df_dp, on="Date", how="inner")
                .sort_values("Date")
                .reset_index(drop=True)
            )
            if df.empty:
                return {"ticker": ticker, "error": "No overlapping dates"}

            adv = (df["Price"] * df["Public_Total_Vol"]).rolling(20, min_periods=5).mean()
            last_adv = float(adv.iloc[-1]) if not adv.iloc[-1] != adv.iloc[-1] else 0.0

            # Main floor: 0.05% ADV — matches whale_pool_feed.py exactly.
            # BUG FIX: was clipped to $500k (old formula) → now $50M (current main engine).
            adv_floor_raw = adv * 0.0005
            adv_soft_cap = (adv * 0.05).clip(upper=50_000_000)
            main_floor_series = (
                adv_floor_raw.clip(lower=25_000)
                .where(adv_floor_raw <= adv_soft_cap, adv_soft_cap)
                .clip(lower=25_000, upper=50_000_000)
            )
            main_floor = float(main_floor_series.iloc[-1])

            # Beta floor: log-scaled, no hard $500k cap
            beta_floor_series = _whale_beta._compute_adv_noise_floor(adv)
            beta_floor = float(beta_floor_series.iloc[-1])

            floor_ratio = beta_floor / max(main_floor, 1)
            affected = floor_ratio > 1.05  # more than 5% difference

            # CVD impact: count how many intraday-tier CVD sessions would be
            # filtered differently — use DP_CVD_Intraday_t150k_500k as proxy
            # (the tier that main includes but beta may exclude for mega-caps)
            TIER_COLS = [f"DP_CVD_Intraday_{name}" for _, _, name in _whale_beta.TIER_BOUNDARIES]
            available_tiers = [c for c in TIER_COLS if c in df.columns]

            # Recompute both CVDs over the last 20 sessions.
            # Logic: a tier is INCLUDED when its lower bound >= noise floor.
            # Beta has HIGHER floor → fewer tiers included → LESS shares in CVD.
            # Difference (beta - main) is NEGATIVE = shares Main saw as signal
            # that Beta correctly identifies as noise.
            tail = df.tail(20).copy()
            main_floor_tail = main_floor_series.reindex(tail.index).fillna(main_floor)
            beta_floor_tail = beta_floor_series.reindex(tail.index).fillna(beta_floor)

            main_cvd = pd.Series(0.0, index=tail.index)
            beta_cvd = pd.Series(0.0, index=tail.index)

            for lo, _hi, name in _whale_beta.TIER_BOUNDARIES:
                col = f"DP_CVD_Intraday_{name}"
                if col not in tail.columns:
                    continue
                vals = tail[col].fillna(0.0)
                # Include tier only if its lower bound >= noise floor
                main_mask = pd.Series(lo >= main_floor_tail.values, index=tail.index)
                beta_mask = pd.Series(lo >= beta_floor_tail.values, index=tail.index)
                main_cvd += vals.where(main_mask, 0.0)
                beta_cvd += vals.where(beta_mask, 0.0)

            # Add block CVD (identical in both)
            block = tail["DP_CVD_Block"].fillna(0.0)
            main_total = float((main_cvd + block).sum())
            beta_total = float((beta_cvd + block).sum())

            cvd_diff_shares = beta_total - main_total
            cvd_diff_pct = (
                ((beta_total - main_total) / abs(main_total) * 100) if main_total != 0 else 0.0
            )

            # Build per-session floor table (last 10 sessions)
            session_table = []
            recent = df.tail(10).copy()
            mf_recent = main_floor_series.tail(10)
            bf_recent = beta_floor_series.tail(10)
            for i, (_, row) in enumerate(recent.iterrows()):
                mf = float(mf_recent.iloc[i]) if i < len(mf_recent) else main_floor
                bf = float(bf_recent.iloc[i]) if i < len(bf_recent) else beta_floor
                session_table.append(
                    {
                        "date": str(row["Date"])[:10],
                        "price": round(float(row["Price"]), 2),
                        "main_floor": int(mf),
                        "beta_floor": int(bf),
                        "floor_ratio": round(bf / max(mf, 1), 1),
                        "different": bf > mf * 1.05,
                    }
                )

            adv_label = f"${last_adv / 1e9:.1f}B" if last_adv >= 1e9 else f"${last_adv / 1e6:.0f}M"
            if affected:
                reason = (
                    f"ADV {adv_label} — Beta floor ${beta_floor:,.0f} vs Main ${main_floor:,.0f} "
                    f"({floor_ratio:.1f}x higher). "
                    f"Main counts trades ${main_floor:,.0f}–${beta_floor:,.0f} as institutional signal. "
                    f"Beta filters them as noise."
                )
                reason_pl = (
                    f"ADV {adv_label} — próg Bety ${beta_floor:,.0f} vs Main ${main_floor:,.0f} "
                    f"({floor_ratio:.1f}x wyższy). "
                    f"Main traktuje transakcje ${main_floor:,.0f}–${beta_floor:,.0f} jako sygnał instytucjonalny. "
                    f"Beta je odfiltruje jako szum."
                )
            else:
                reason = (
                    f"ADV {adv_label} — floors nearly identical "
                    f"(Main ${main_floor:,.0f} / Beta ${beta_floor:,.0f}). "
                    f"Both engines produce the same result for this ticker."
                )
                reason_pl = (
                    f"ADV {adv_label} — progi prawie identyczne "
                    f"(Main ${main_floor:,.0f} / Beta ${beta_floor:,.0f}). "
                    f"Oba silniki dają ten sam wynik dla tej spółki."
                )

            # Interpretation of CVD diff sign (for both languages)
            if cvd_diff_shares < 0:
                noise_interp_en = (
                    f"Beta sees {abs(int(cvd_diff_shares)):,} shares less than Main — "
                    f"filtered-out noise was net-buying. Main counted it as accumulation."
                )
                noise_interp_pl = (
                    f"Beta widzi {abs(int(cvd_diff_shares)):,} shares mniej niż Main — "
                    f"odfiltrowany szum był net-kupujący. Main liczył to jako akumulację."
                )
            elif cvd_diff_shares > 0:
                noise_interp_en = (
                    f"Beta sees {abs(int(cvd_diff_shares)):,} shares more than Main — "
                    f"filtered-out noise was net-selling. Main counted it as distribution."
                )
                noise_interp_pl = (
                    f"Beta widzi {abs(int(cvd_diff_shares)):,} shares więcej niż Main — "
                    f"odfiltrowany szum był net-sprzedażowy. Main liczył to jako dystrybucję."
                )
            else:
                noise_interp_en = "No CVD difference — both engines produce identical results."
                noise_interp_pl = "Brak różnicy CVD — oba silniki dają identyczne wyniki."

            return {
                "ticker": ticker,
                "adv_usd": round(last_adv, 0),
                "sessions_analyzed": len(df),
                "main_floor": int(main_floor),
                "beta_floor": int(beta_floor),
                "floor_ratio": round(floor_ratio, 1),
                "affected": affected,
                "reason": reason,
                "reason_pl": reason_pl,
                "noise_interp_en": noise_interp_en,
                "noise_interp_pl": noise_interp_pl,
                "cvd_20d_main": round(main_total, 0),
                "cvd_20d_beta": round(beta_total, 0),
                "cvd_diff_shares": round(cvd_diff_shares, 0),
                "cvd_diff_pct": round(cvd_diff_pct, 1),
                "session_table": list(reversed(session_table)),
            }

        except Exception as e:
            return {"ticker": ticker, "error": str(e)}

    return await anyio.to_thread.run_sync(_run)
