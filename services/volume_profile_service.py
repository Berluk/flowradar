"""
volume_profile_service.py — Dark Pool Volume Profile (VAP) from raw EOD CSVs.

Builds a Volume-at-Price histogram for a given ticker by aggregating
dark pool print `size` values across the last N calendar trading-day CSVs,
bucketed by configurable price bin width.

Cache:
  In-memory dict keyed by ``{ticker}_{days}_{bucket}`` with 5-minute TTL.
  Polars CSV parsing runs in a thread executor (blocking I/O / CPU).
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import TypedDict

import polars as pl
from django.conf import settings

logger = logging.getLogger(__name__)

# ── Cache config ──────────────────────────────────────────────────────────────
_CACHE_TTL: int = 300  # seconds (5 min — EOD data never changes intraday)

# key: "{TICKER}_{days}_{bucket}" → (cached_at: float, payload: VolumeProfilePayload)
_cache: dict[str, tuple[float, VolumeProfilePayload]] = {}

# Allowed parameter ranges (validated in view, enforced here as fallback)
_VALID_DAYS: frozenset[int] = frozenset({7, 14, 30})
_VALID_BUCKETS: frozenset[float] = frozenset({0.0, 0.5, 1.0, 2.0})


# ── Public types ──────────────────────────────────────────────────────────────


class VolumeProfileBar(TypedDict):
    """Single price bucket in the volume profile."""

    price: float
    dp_size: int
    dp_premium: float
    dp_prints: int
    is_poc: bool


class DateRange(TypedDict):
    """Date range covered by the profile."""

    from_date: str
    to_date: str


class VolumeProfilePayload(TypedDict):
    """Full API response payload for a volume profile request."""

    ticker: str
    days: int
    bucket: float
    total_dp_size: int
    poc_price: float
    date_range: DateRange
    bars: list[VolumeProfileBar]


# ── Core computation (synchronous — runs in thread executor) ─────────────────


def _compute(
    ticker: str,
    days: int,
    bucket: float,
    feed_dir: Path | None = None,
) -> VolumeProfilePayload:
    """
    Loads the last ``days`` EOD CSVs and computes a Dark Pool Volume Profile.

    Only the four columns needed for the profile are read from disk to keep
    memory and parse time low even for high-volume tickers like SPY.

    Args:
        ticker:   Equity ticker symbol (case-insensitive).
        days:     Number of most-recent trading-day files to include.
        bucket:   Price bin width in dollars (e.g. 0.5 → $0.50 buckets).
        feed_dir: Path to the dark_pool_feed directory.  When *None* (default)
                  the path is resolved via ``django.conf.settings.BASE_DIR`` so
                  the Django async API works out-of-the-box.  Pass an explicit
                  ``Path`` when calling from standalone scripts that run outside
                  of the Django process.

    Returns:
        VolumeProfilePayload dict ready for JSON serialisation.

    Raises:
        FileNotFoundError: If the dark_pool_feed directory is missing.
        ValueError: If no data exists for the requested ticker.
    """
    if feed_dir is None:
        feed_dir = Path(settings.BASE_DIR) / "dark_pool_feed"
    all_files = sorted(feed_dir.glob("dp-eod-report-*.csv"))

    if not all_files:
        raise FileNotFoundError(f"No EOD CSV files found in {feed_dir}")

    selected = all_files[-days:]  # last N files = last N trading days

    # Read only the four columns we need — dramatically faster for 30× 400K-row CSVs
    dfs = [
        pl.read_csv(
            f,
            columns=["ticker", "price", "size", "premium"],
            schema_overrides={"price": pl.Float64, "size": pl.Int64, "premium": pl.Float64},
        )
        for f in selected
    ]
    df = pl.concat(dfs)

    ticker_upper = ticker.upper()
    ticker_df = df.filter(pl.col("ticker") == ticker_upper)

    if len(ticker_df) == 0:
        raise ValueError(f"Ticker '{ticker_upper}' not found in the last {days} trading-day CSVs")

    # Auto-bucket: 0.0 → derive from last price (0.5% of price, min $0.50, round to $0.25)
    if bucket == 0.0:
        last_price = float(ticker_df.sort("price")["price"][-1])
        bucket = max(0.50, round(last_price * 0.005 * 4) / 4)

    vp = (
        ticker_df.with_columns((pl.col("price").floordiv(bucket) * bucket).alias("price_bucket"))
        .group_by("price_bucket")
        .agg(
            pl.col("size").sum().alias("dp_size"),
            pl.col("premium").sum().alias("dp_premium"),
            pl.len().alias("dp_prints"),
        )
        .sort("price_bucket")
    )

    max_dp_size: int = int(vp["dp_size"].max())  # type: ignore[arg-type]
    poc_price: float = float(vp.filter(pl.col("dp_size") == max_dp_size)["price_bucket"][0])
    total_dp_size: int = int(ticker_df["size"].sum())

    bars: list[VolumeProfileBar] = [
        VolumeProfileBar(
            price=round(float(row["price_bucket"]), 2),
            dp_size=int(row["dp_size"]),
            dp_premium=round(float(row["dp_premium"]), 2),
            dp_prints=int(row["dp_prints"]),
            is_poc=(round(float(row["price_bucket"]), 4) == round(poc_price, 4)),
        )
        for row in vp.to_dicts()
    ]

    return VolumeProfilePayload(
        ticker=ticker_upper,
        days=days,
        bucket=bucket,
        total_dp_size=total_dp_size,
        poc_price=round(poc_price, 2),
        date_range=DateRange(
            from_date=selected[0].stem.replace("dp-eod-report-", ""),
            to_date=selected[-1].stem.replace("dp-eod-report-", ""),
        ),
        bars=bars,
    )


# ── Public async API ──────────────────────────────────────────────────────────


async def get_volume_profile(
    ticker: str,
    days: int = 30,
    bucket: float = 1.0,
) -> VolumeProfilePayload:
    """
    Returns the Dark Pool Volume Profile for ``ticker``, using the in-memory cache.

    Computation runs in a thread executor so it does not block the event loop.
    Cache TTL is 5 minutes — safe for EOD data that never changes within a session.

    Args:
        ticker: Equity ticker symbol.
        days:   Number of most-recent trading-day files to include (7 / 14 / 30).
        bucket: Price bin width in dollars (0.5 / 1.0 / 2.0).

    Returns:
        VolumeProfilePayload dict.

    Raises:
        ValueError: If ticker is not found in the CSV data.
        FileNotFoundError: If the dark_pool_feed directory is empty.
    """
    days = days if days in _VALID_DAYS else 30
    bucket = bucket if bucket in _VALID_BUCKETS else 0.0

    cache_key = f"{ticker.upper()}_{days}_{bucket}"
    now = time.monotonic()

    cached = _cache.get(cache_key)
    if cached is not None:
        cached_at, payload = cached
        if now - cached_at < _CACHE_TTL:
            logger.debug("volume_profile cache hit: %s", cache_key)
            return payload

    logger.info("volume_profile computing: %s days=%d bucket=%.2f", ticker, days, bucket)
    payload = await asyncio.to_thread(_compute, ticker, days, bucket, None)
    _cache[cache_key] = (now, payload)
    return payload
