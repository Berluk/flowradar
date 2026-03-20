"""
market_quotes_service.py — Fetches real-time market index quotes via yfinance.

Strategy:
  - Single yfinance.download() call for ALL symbols at once — minimal Yahoo load.
  - fast_info fallback per-ticker when download returns NaN (weekends, holidays).
  - In-memory cache with 60s TTL — Yahoo is polled at most once per minute.
  - Runs in a thread executor (yfinance is sync) — does not block FastAPI event loop.
  - Graceful degradation: returns stale cache on fetch failure instead of raising.
"""

from __future__ import annotations

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TypedDict

import yfinance as yf

logger = logging.getLogger(__name__)

# ── Symbols to track ──────────────────────────────────────────────────────────
SYMBOLS: list[dict[str, str]] = [
    {"sym": "^GSPC", "label": "S&P 500"},
    {"sym": "^NDX", "label": "NASDAQ"},
    {"sym": "^DJI", "label": "DOW"},
    {"sym": "^VIX", "label": "VIX"},
    {"sym": "^RUT", "label": "RUSSELL"},
    {"sym": "GC=F", "label": "GOLD"},
    {"sym": "CL=F", "label": "OIL"},
    {"sym": "BTC-USD", "label": "BTC"},
]

_SYM_LIST = [s["sym"] for s in SYMBOLS]
_LABEL_MAP = {s["sym"]: s["label"] for s in SYMBOLS}

# ── Cache config ──────────────────────────────────────────────────────────────
CACHE_TTL: int = 60  # seconds

# ── Internal cache state ──────────────────────────────────────────────────────
_cache: list[QuoteItem] = []
_cache_ts: float = 0.0
_fetch_lock = asyncio.Lock()
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="yf-quotes")


class QuoteItem(TypedDict):
    """Single market quote item returned by the API."""

    sym: str
    label: str
    price: float | None
    change_pct: float | None
    prev_close: float | None


def _fast_info_fallback(sym: str) -> tuple[float | None, float | None]:
    """
    Fetches last_price and previous_close via yfinance fast_info.
    Used when batch download returns NaN (weekends, market holidays).

    Args:
        sym (str): Yahoo Finance symbol.

    Returns:
        tuple: (price, prev_close) — both None on failure.
    """
    try:
        fi = yf.Ticker(sym).fast_info
        price = float(fi.last_price) if fi.last_price is not None else None
        prev_close = float(fi.previous_close) if fi.previous_close is not None else None
        return price, prev_close
    except Exception as exc:
        logger.warning("fast_info fallback failed for %s: %s", sym, exc)
        return None, None


def _price_decimals(sym: str) -> int:
    """
    Returns the appropriate decimal precision for rounding a symbol's price.

    Forex pairs (e.g. EURUSD=X) are quoted to 4 decimal places by industry
    convention. All other symbols (indices, futures, crypto) use 2 decimals.

    Args:
        sym (str): Yahoo Finance symbol string.

    Returns:
        int: Number of decimal places to use in round().
    """
    return 4 if sym.endswith("=X") else 2


def _sync_fetch_all() -> list[QuoteItem]:
    """
    Fetches all symbols via one yfinance batch download (synchronous).

    Uses MultiIndex column access (Close, sym) — required for yfinance >= 0.2.38.
    Falls back to fast_info per-ticker when batch download yields NaN
    (e.g. indices during weekends or pre-market hours).

    Returns:
        list[QuoteItem]: Quote data for all configured symbols.
    """
    results: list[QuoteItem] = []

    try:
        df = yf.download(
            tickers=_SYM_LIST,
            period="5d",
            interval="1d",
            progress=False,
            auto_adjust=True,
        )

        for sym in _SYM_LIST:
            label = _LABEL_MAP[sym]
            decimals = _price_decimals(sym)
            try:
                # yfinance >= 0.2.38: MultiIndex columns → ("Price", "Ticker")
                close_series = df[("Close", sym)].dropna()

                price: float | None = None
                prev_close: float | None = None

                if len(close_series) >= 2:
                    price = float(close_series.iloc[-1])
                    prev_close = float(close_series.iloc[-2])
                elif len(close_series) == 1:
                    price = float(close_series.iloc[-1])
                    # No prev_close from history — try fast_info
                    _, prev_close = _fast_info_fallback(sym)
                else:
                    # Empty series (weekend / holiday for this symbol)
                    price, prev_close = _fast_info_fallback(sym)

                change_pct: float | None = None
                if price is not None and prev_close and prev_close != 0:
                    change_pct = round((price - prev_close) / prev_close * 100, 2)

                results.append(
                    QuoteItem(
                        sym=sym,
                        label=label,
                        price=round(price, decimals) if price is not None else None,
                        change_pct=change_pct,
                        prev_close=round(prev_close, decimals) if prev_close is not None else None,
                    )
                )

            except Exception as exc:
                logger.warning("Could not parse quote for %s: %s — trying fast_info", sym, exc)
                price, prev_close = _fast_info_fallback(sym)
                change_pct = None
                if price is not None and prev_close and prev_close != 0:
                    change_pct = round((price - prev_close) / prev_close * 100, 2)
                results.append(
                    QuoteItem(
                        sym=sym,
                        label=label,
                        price=round(price, decimals) if price is not None else None,
                        change_pct=change_pct,
                        prev_close=round(prev_close, decimals) if prev_close is not None else None,
                    )
                )

    except Exception as exc:
        logger.error("yfinance batch download failed: %s", exc)
        results = [
            QuoteItem(sym=s["sym"], label=s["label"], price=None, change_pct=None, prev_close=None)
            for s in SYMBOLS
        ]

    return results


async def get_quotes() -> list[QuoteItem]:
    """
    Returns cached market quotes, refreshing via yfinance if cache is stale.

    Cache TTL: 60 seconds. Uses asyncio Lock (double-checked locking) to prevent
    thundering-herd when multiple requests arrive simultaneously.
    yfinance is sync — runs in a ThreadPoolExecutor to avoid blocking the event loop.

    Returns:
        list[QuoteItem]: List of market quotes (stale data returned on error).
    """
    global _cache, _cache_ts

    now = time.monotonic()
    if _cache and (now - _cache_ts) < CACHE_TTL:
        return _cache

    async with _fetch_lock:
        now = time.monotonic()
        if _cache and (now - _cache_ts) < CACHE_TTL:
            return _cache

        logger.info("Market quotes cache stale — fetching via yfinance...")
        loop = asyncio.get_event_loop()
        fresh = await loop.run_in_executor(_executor, _sync_fetch_all)

        if any(q["price"] is not None for q in fresh):
            _cache = fresh
            _cache_ts = time.monotonic()
            valid = sum(1 for q in fresh if q["price"] is not None)
            logger.info("Market quotes refreshed (%d/%d symbols OK)", valid, len(fresh))
        else:
            logger.warning("All yfinance fetches failed — serving stale cache")

    return _cache
