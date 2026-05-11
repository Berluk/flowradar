"""
oi_confluence_service.py — Dark Pool Context Enrichment for OI Swing Setups

Takes a list of OI anomaly setups (output of oi_swing_scanner.scan_oi_anomalies)
and enriches each one with a ``dark_pool_context`` node built from the last N
sessions of institutional Dark Pool flow stored in whale_pool_lake.parquet.

DESIGN PRINCIPLES:
    Full decoupling — zero imports from whale_pool_feed.py or oi_swing_scanner.py
    internals. Both inputs (oi_setups list, lake Parquet path) are injected at
    call time; this module only owns the join and aggregation logic.

LEFT JOIN semantics — setups are NEVER dropped. If a ticker has no DP history
    in the lookback window, ``dark_pool_context.status`` is set to ``"NO_DATA"``
    and all numeric DP fields are null. The setup survives for LLM evaluation.

Enrichment, not filtering — CONVERGENT/DIVERGENT labels are informational.
    Disagreement between OI direction and DP flow is a valid and interesting
    signal in its own right (e.g. smart money fading a retail-driven OI spike).

DP NET CVD COMPUTATION NOTE:
    whale_pool_lake.parquet stores ``DP_Weighted_Net_CVD`` and ``DP_CVD_Intraday``
    as structurally null columns (they are populated at analysis-render time by
    apply_dynamic_noise_floor() in whale_pool_feed.py, not persisted to the lake).
    The six tier columns (DP_CVD_Intraday_t10k_50k … DP_CVD_Intraday_t25m_plus)
    and DP_CVD_Block ARE persisted and carry all the raw signal.

    This service computes two CVD aggregates from the available columns:
        dp_intraday_cvd_institutional
            = sum of the institutional tiers (>= $150k per trade):
              t150k_500k + t500k_2m + t2m_5m + t5m_10m + t10m_25m + t25m_plus
            Excludes t10k_50k and t50k_150k (retail/fragmentation noise),
            consistent with the $150k institutional floor in whale_pool_feed.py.

        dp_block_cvd_sum
            = sum of DP_CVD_Block (VWAP block crossings — strongest swing signal)

        dp_computed_net_cvd
            = dp_intraday_cvd_institutional + dp_block_cvd_sum

CONFLUENCE STATUS VALUES:
    CONVERGENT   — OI directional_bias matches DP dp_bias_label
    DIVERGENT    — OI and DP point in opposite directions (also a tradeable signal)
    NEUTRAL_OI   — OI directional_bias is NEUTRAL (no clear ask/bid dominance)
    NEUTRAL_DP   — DP net CVD is flat across the lookback window
    NO_DATA      — ticker has zero sessions in lake within lookback window

DUAL-STREAM BIAS NOTE:
    The DP signal is decomposed into two independent sub-signals that can and do
    diverge in practice:

        dp_block_bias_label
            Bias from VWAP block crossings only (DP_CVD_Block, i.e. dp_block_cvd_sum).
            This matches the primary headline signal reported by whale_pool_feed.py
            ("net block buy volume").  Positive block CVD despite negative price
            action = stealth accumulation / absorption.  This is what the Whale Pool
            UI shows as its "bullish" headline when price is falling.

        dp_intraday_bias_label
            Bias from the six institutional intraday tiers (>= $150k) only.
            Captures the directional flow of large but non-block DP prints.

        dp_bias_label  (primary — used for CONVERGENT/DIVERGENT classification)
            Net of both streams: dp_computed_net_cvd = intraday_inst + block.
            When block is bullish but intraday is strongly bearish, this net may
            flip to BEARISH even though the Whale Pool block headline reads BULLISH.

        dp_internal_divergence  (bool)
            True when dp_block_bias_label != dp_intraday_bias_label AND neither is
            NEUTRAL.  Flags the exact scenario that causes apparent conflicts between
            the Swing scanner DP read and the Whale Pool block-headline read.

OUTPUT SHAPE per setup (added node):
    {
      ...original OI setup fields...,
      "dark_pool_context": {
        "status":                          "FOUND" | "NO_DATA",
        "confluence_status":               "CONVERGENT" | "DIVERGENT" | ...,
        "lookback_sessions_requested":     10,
        "sessions_found":                  8,
        "scan_date":                       "2026-03-16",
        "first_session_in_window":         "2026-03-05",
        "last_session_in_window":          "2026-03-16",
        "dp_bias_label":                   "BEARISH",
        "dp_block_bias_label":             "BULLISH",
        "dp_intraday_bias_label":          "BEARISH",
        "dp_internal_divergence":          true,
        "dp_computed_net_cvd":             -596643.0,
        "dp_intraday_cvd_institutional":   -1117962.0,
        "dp_block_cvd_sum":                521319.0,
        "dp_block_net_vol":                521319,
        "dp_block_buy_vol":                602419,
        "dp_block_sell_vol":               81100,
        "dp_total_vol":                    45000000,
        "dp_whale_trades":                 2
      }
    }
"""

from __future__ import annotations

import logging
import math
from typing import Any

import polars as pl
import yfinance as yf

from opex_calendar import get_opex_context

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lake column names (sourced from whale_pool_lake.parquet schema inspection)
# ---------------------------------------------------------------------------

# Institutional-grade intraday tier columns (>= $150k per trade)
# Excludes t10k_50k and t50k_150k (retail / PFOF noise)
_INST_INTRADAY_TIERS: list[str] = [
    "DP_CVD_Intraday_t150k_500k",
    "DP_CVD_Intraday_t500k_2m",
    "DP_CVD_Intraday_t2m_5m",
    "DP_CVD_Intraday_t5m_10m",
    "DP_CVD_Intraday_t10m_25m",
    "DP_CVD_Intraday_t25m_plus",
]

_BLOCK_CVD_COL = "DP_CVD_Block"
_BLOCK_BUY_COL = "DP_Block_Buy_Vol"
_BLOCK_SELL_COL = "DP_Block_Sell_Vol"
_TOTAL_VOL_COL = "DP_Total_Vol_Raw"
_WHALE_TRADES_COL = "DP_Whale_Trade_Count"
_DATE_COL = "date"
_TICKER_COL = "ticker"

# Minimum absolute net CVD to avoid labelling statistical noise as a directional bias.
# Below this threshold in absolute value → NEUTRAL, regardless of sign.
# Expressed in shares (raw CVD units in the lake, not dollars).
_BIAS_NEUTRAL_FLOOR: float = 1_000.0


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _load_lake_window(
    lake_path: str,
    tickers: list[str],
    scan_date: str,
    lookback_sessions: int,
) -> pl.DataFrame:
    """
    Loads the most recent ``lookback_sessions`` trading days per ticker from
    the Parquet lake, strictly bounded by ``scan_date`` (inclusive).

    Date comparison uses ISO string lexicographic ordering, which is identical
    to chronological ordering for YYYY-MM-DD format — no type casting needed,
    no risk of timezone edge cases.

    Args:
        lake_path (str): Path to whale_pool_lake.parquet.
        tickers (list[str]): Ticker symbols to load (pre-filtered to avoid
            reading the entire 9 341-ticker lake into memory).
        scan_date (str): Upper boundary date inclusive (YYYY-MM-DD).
        lookback_sessions (int): Maximum number of most-recent sessions to
            retain per ticker.

    Returns:
        pl.DataFrame: Windowed lake rows, one row per (ticker, session).
            May have fewer than ``lookback_sessions`` rows for tickers with
            limited history.
    """
    columns_needed = [
        _TICKER_COL,
        _DATE_COL,
        *_INST_INTRADAY_TIERS,
        _BLOCK_CVD_COL,
        _BLOCK_BUY_COL,
        _BLOCK_SELL_COL,
        _TOTAL_VOL_COL,
        _WHALE_TRADES_COL,
    ]

    raw = pl.read_parquet(lake_path, columns=columns_needed)

    windowed = (
        raw.filter(pl.col(_TICKER_COL).is_in(tickers) & (pl.col(_DATE_COL) <= scan_date))
        .sort([_TICKER_COL, _DATE_COL], descending=[False, True])
        .group_by(_TICKER_COL, maintain_order=True)
        .head(lookback_sessions)
    )

    return windowed


def _aggregate_window(windowed: pl.DataFrame) -> pl.DataFrame:
    """
    Aggregates per-session lake rows into one summary row per ticker.

    Computes:
        - dp_sessions_count              : actual sessions found in window
        - dp_first/last_date             : calendar span of the window
        - dp_intraday_cvd_institutional  : sum of six institutional intraday tiers
        - dp_block_cvd_sum               : sum of VWAP block CVD
        - dp_computed_net_cvd            : intraday_inst + block (primary DP signal)
        - dp_block_net_vol               : dp_block_buy_vol - dp_block_sell_vol
                                           (block net share accumulation — primary
                                           signal used by whale_pool_feed.py headline)
        - dp_block_buy/sell_vol          : raw block volume breakdown
        - dp_total_vol                   : gross DP volume
        - dp_whale_trades                : total whale-trade-count events

    Args:
        windowed (pl.DataFrame): Output of _load_lake_window().

    Returns:
        pl.DataFrame: One row per ticker with all aggregated DP metrics.
    """
    # Build the institutional intraday CVD expression by explicitly chaining
    # the six tier columns (>= $150k each). fill_null(0.0) prevents a single
    # zero-activity session from nullifying the entire sum.
    intraday_inst_expr = (
        pl.col("DP_CVD_Intraday_t150k_500k").fill_null(0.0)
        + pl.col("DP_CVD_Intraday_t500k_2m").fill_null(0.0)
        + pl.col("DP_CVD_Intraday_t2m_5m").fill_null(0.0)
        + pl.col("DP_CVD_Intraday_t5m_10m").fill_null(0.0)
        + pl.col("DP_CVD_Intraday_t10m_25m").fill_null(0.0)
        + pl.col("DP_CVD_Intraday_t25m_plus").fill_null(0.0)
    )

    agg = (
        windowed.group_by(_TICKER_COL)
        .agg(
            [
                pl.len().alias("dp_sessions_count"),
                pl.col(_DATE_COL).min().alias("dp_first_date"),
                pl.col(_DATE_COL).max().alias("dp_last_date"),
                intraday_inst_expr.sum().alias("dp_intraday_cvd_institutional"),
                pl.col(_BLOCK_CVD_COL).fill_null(0.0).sum().alias("dp_block_cvd_sum"),
                pl.col(_BLOCK_BUY_COL).fill_null(0).sum().alias("dp_block_buy_vol"),
                pl.col(_BLOCK_SELL_COL).fill_null(0).sum().alias("dp_block_sell_vol"),
                pl.col(_TOTAL_VOL_COL).fill_null(0).sum().alias("dp_total_vol"),
                pl.col(_WHALE_TRADES_COL).fill_null(0).sum().alias("dp_whale_trades"),
            ]
        )
        .with_columns(
            [
                (pl.col("dp_intraday_cvd_institutional") + pl.col("dp_block_cvd_sum")).alias(
                    "dp_computed_net_cvd"
                ),
                (pl.col("dp_block_buy_vol") - pl.col("dp_block_sell_vol")).alias(
                    "dp_block_net_vol"
                ),
            ]
        )
    )

    return agg


def _add_dp_bias(agg: pl.DataFrame) -> pl.DataFrame:
    """
    Adds bias label columns based on three independent CVD signals.

    Three bias columns are produced:
        dp_block_bias_label    — sign of dp_block_cvd_sum (block crossings only).
                                 Matches the headline signal in whale_pool_feed.py.
        dp_intraday_bias_label — sign of dp_intraday_cvd_institutional (>=150k tiers).
        dp_bias_label          — sign of dp_computed_net_cvd (block + intraday combined).
                                 Used for CONVERGENT / DIVERGENT classification.

    A ``_BIAS_NEUTRAL_FLOOR`` guard prevents labelling statistical noise as
    directional — values within the floor are marked NEUTRAL regardless of sign.

    An additional boolean column ``dp_internal_divergence`` is set to True when
    dp_block_bias_label disagrees with dp_intraday_bias_label and neither is
    NEUTRAL.  This flag captures the "Whale Pool says BULLISH but Confluence says
    BEARISH" scenario: blocks are accumulating while intraday flow distributes (or
    vice-versa), which is a structurally significant institutional pattern.

    Args:
        agg (pl.DataFrame): Output of _aggregate_window().

    Returns:
        pl.DataFrame: Same DataFrame with four new columns added.
    """
    floor = _BIAS_NEUTRAL_FLOOR

    def _bias_expr(col_name: str) -> pl.Expr:
        col = pl.col(col_name)
        return (
            pl.when(col > floor)
            .then(pl.lit("BULLISH"))
            .when(col < -floor)
            .then(pl.lit("BEARISH"))
            .otherwise(pl.lit("NEUTRAL"))
        )

    agg = agg.with_columns(
        [
            _bias_expr("dp_block_cvd_sum").alias("dp_block_bias_label"),
            _bias_expr("dp_intraday_cvd_institutional").alias("dp_intraday_bias_label"),
            _bias_expr("dp_computed_net_cvd").alias("dp_bias_label"),
        ]
    )

    # Internal divergence: block and intraday point in opposite directions.
    agg = agg.with_columns(
        (
            (pl.col("dp_block_bias_label") != pl.col("dp_intraday_bias_label"))
            & (pl.col("dp_block_bias_label") != pl.lit("NEUTRAL"))
            & (pl.col("dp_intraday_bias_label") != pl.lit("NEUTRAL"))
        ).alias("dp_internal_divergence")
    )

    return agg


def _compute_confluence_status(
    oi_bias: str | None,
    dp_bias: str | None,
    sessions_found: int,
) -> str:
    """
    Determines the confluence label for a single OI setup / DP pair.

    Logic (in priority order):
        1. ``NO_DATA``    — no sessions found in the lake for this ticker
        2. ``NEUTRAL_OI`` — OI directional_bias is NEUTRAL (no ask/bid edge)
        3. ``NEUTRAL_DP`` — DP net CVD is flat (NEUTRAL label after floor check)
        4. ``CONVERGENT`` — OI direction == DP direction (BULLISH/BULLISH or
                            BEARISH/BEARISH)
        5. ``DIVERGENT``  — OI and DP point in opposite directions

    Args:
        oi_bias (str | None): ``directional_bias`` from the OI setup.
        dp_bias (str | None): ``dp_bias_label`` from the DP aggregation.
        sessions_found (int): Number of DP sessions found in lookback window.

    Returns:
        str: Confluence status string.
    """
    if sessions_found == 0:
        return "NO_DATA"
    if not oi_bias or oi_bias == "NEUTRAL":
        return "NEUTRAL_OI"
    if not dp_bias or dp_bias == "NEUTRAL":
        return "NEUTRAL_DP"
    if oi_bias == dp_bias:
        return "CONVERGENT"
    return "DIVERGENT"


def _build_no_data_context(scan_date: str, lookback_sessions: int) -> dict[str, Any]:
    """
    Constructs a ``dark_pool_context`` node for tickers with no lake history.

    Args:
        scan_date (str): Scan date string (YYYY-MM-DD).
        lookback_sessions (int): Requested lookback window size.

    Returns:
        dict[str, Any]: Context node with status ``"NO_DATA"`` and null metrics.
    """
    return {
        "status": "NO_DATA",
        "confluence_status": "NO_DATA",
        "lookback_sessions_requested": lookback_sessions,
        "sessions_found": 0,
        "scan_date": scan_date,
        "first_session_in_window": None,
        "last_session_in_window": None,
        "dp_bias_label": None,
        "dp_block_bias_label": None,
        "dp_intraday_bias_label": None,
        "dp_internal_divergence": None,
        "dp_computed_net_cvd": None,
        "dp_intraday_cvd_institutional": None,
        "dp_block_cvd_sum": None,
        "dp_block_net_vol": None,
        "dp_block_buy_vol": None,
        "dp_block_sell_vol": None,
        "dp_total_vol": None,
        "dp_whale_trades": None,
    }


def _build_dp_context(
    dp_row: dict[str, Any],
    oi_bias: str | None,
    scan_date: str,
    lookback_sessions: int,
) -> dict[str, Any]:
    """
    Constructs a ``dark_pool_context`` node from an aggregated DP row.

    Args:
        dp_row (dict[str, Any]): Single row from the aggregated DP DataFrame,
            as returned by ``agg_df.to_dicts()[i]``.
        oi_bias (str | None): ``directional_bias`` from the paired OI setup.
        scan_date (str): Scan date string (YYYY-MM-DD).
        lookback_sessions (int): Requested lookback window size.

    Returns:
        dict[str, Any]: Complete ``dark_pool_context`` node ready for JSON output.
    """
    sessions_found = int(dp_row.get("dp_sessions_count") or 0)
    dp_bias = dp_row.get("dp_bias_label")

    confluence = _compute_confluence_status(oi_bias, dp_bias, sessions_found)

    return {
        "status": "FOUND",
        "confluence_status": confluence,
        "lookback_sessions_requested": lookback_sessions,
        "sessions_found": sessions_found,
        "scan_date": scan_date,
        "first_session_in_window": dp_row.get("dp_first_date"),
        "last_session_in_window": dp_row.get("dp_last_date"),
        # Primary net bias (intraday_inst + block) — used for CONVERGENT/DIVERGENT
        "dp_bias_label": dp_bias,
        # Sub-stream biases — expose the split that Whale Pool uses as headline
        "dp_block_bias_label": dp_row.get("dp_block_bias_label"),
        "dp_intraday_bias_label": dp_row.get("dp_intraday_bias_label"),
        # True when block and intraday streams point in opposite directions
        "dp_internal_divergence": bool(dp_row.get("dp_internal_divergence") or False),
        "dp_computed_net_cvd": _round_or_none(dp_row.get("dp_computed_net_cvd"), 2),
        "dp_intraday_cvd_institutional": _round_or_none(
            dp_row.get("dp_intraday_cvd_institutional"), 2
        ),
        "dp_block_cvd_sum": _round_or_none(dp_row.get("dp_block_cvd_sum"), 2),
        # Block share accumulation net (buy_vol - sell_vol) — direct Whale Pool headline metric
        "dp_block_net_vol": _int_or_none(dp_row.get("dp_block_net_vol")),
        "dp_block_buy_vol": _int_or_none(dp_row.get("dp_block_buy_vol")),
        "dp_block_sell_vol": _int_or_none(dp_row.get("dp_block_sell_vol")),
        "dp_total_vol": _int_or_none(dp_row.get("dp_total_vol")),
        "dp_whale_trades": _int_or_none(dp_row.get("dp_whale_trades")),
    }


def _round_or_none(value: Any, ndigits: int) -> float | None:
    """
    Returns a rounded float or None if value is None/NaN.

    Args:
        value (Any): Numeric value to round.
        ndigits (int): Number of decimal places.

    Returns:
        float | None: Rounded value or None.
    """
    if value is None:
        return None
    try:
        f = float(value)
        import math

        return None if math.isnan(f) else round(f, ndigits)
    except (TypeError, ValueError):
        return None


def _int_or_none(value: Any) -> int | None:
    """
    Returns an int or None if value is None.

    Args:
        value (Any): Numeric value to cast.

    Returns:
        int | None: Integer value or None.
    """
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Spot price fetching
# ---------------------------------------------------------------------------


def _fetch_spot_prices(tickers: list[str]) -> dict[str, float | None]:
    """
    Fetches the most recent market spot price for each ticker via yfinance.

    Uses a single batch ``yf.download`` call for efficiency (one HTTP request
    for all tickers). Falls back to ``fast_info.last_price`` per-ticker for
    any symbol that returns NaN from the batch (e.g. during pre/post-market,
    or on holidays).  Returns ``None`` for any ticker that cannot be resolved.

    Args:
        tickers (list[str]): Stock ticker symbols to fetch prices for.

    Returns:
        dict[str, float | None]: Mapping ticker → current spot price (2dp),
            or None if the price could not be fetched from any source.
    """
    if not tickers:
        return {}

    prices: dict[str, float | None] = dict.fromkeys(tickers)

    try:
        df = yf.download(
            tickers=tickers,
            period="5d",
            interval="1d",
            progress=False,
            auto_adjust=True,
        )

        for ticker in tickers:
            try:
                # Single-ticker download → flat columns; multi-ticker → MultiIndex
                if len(tickers) == 1:
                    series = df["Close"].dropna()
                else:
                    series = df[("Close", ticker)].dropna()

                if not series.empty:
                    val = float(series.iloc[-1])
                    if not math.isnan(val):
                        prices[ticker] = round(val, 2)
            except (KeyError, IndexError):
                pass  # fall through to fast_info below

    except Exception as exc:
        logger.warning("yfinance batch download failed: %s — falling back to fast_info", exc)

    # fast_info fallback for any ticker still missing a price
    for ticker in tickers:
        if prices[ticker] is None:
            try:
                fi = yf.Ticker(ticker).fast_info
                val = fi.last_price
                if val is not None:
                    prices[ticker] = round(float(val), 2)
            except Exception as exc:
                logger.warning("fast_info fallback failed for %s: %s", ticker, exc)

    return prices


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def enrich_with_dp_context(
    oi_setups: list[dict[str, Any]],
    lake_path: str = "whale_pool_lake.parquet",
    scan_date: str | None = None,
    lookback_sessions: int = 10,
) -> list[dict[str, Any]]:
    """
    Enriches a list of OI anomaly setups with Dark Pool context from the lake.

    For each setup in ``oi_setups``, queries the last ``lookback_sessions``
    trading days (bounded by ``scan_date``) from the DP lake and adds a
    ``dark_pool_context`` node to the dict. Setups without DP history receive
    a ``NO_DATA`` context instead of being dropped (LEFT JOIN semantics).

    The function reads the lake in a single pass (one Parquet read for all
    tickers combined), then joins in memory — efficient even as OI setups grow.

    Args:
        oi_setups (list[dict[str, Any]]): Output of oi_swing_scanner.top_setups()
            or scan_oi_anomalies().to_dicts(). Each dict must contain at least
            ``underlying_symbol`` and ``directional_bias`` keys.
        lake_path (str): Path to whale_pool_lake.parquet. Defaults to the
            standard location at the project root.
        scan_date (str | None): Upper boundary date (YYYY-MM-DD, inclusive).
            Inferred from the first setup's ``scan_date`` field when None.
            Raises ValueError if neither source provides a date.
        lookback_sessions (int): Number of most-recent sessions to include per
            ticker. Defaults to 10 (two trading weeks).

    Returns:
        list[dict[str, Any]]: Same list length as input, each dict extended
            with a ``dark_pool_context`` node.

    Raises:
        ValueError: If ``scan_date`` cannot be resolved.
        FileNotFoundError: If ``lake_path`` does not exist.

    Example:
        >>> from oi_swing_scanner import scan_oi_anomalies, top_setups
        >>> setups = top_setups(scan_oi_anomalies("chain-oi-changes-2026-03-16.csv"), n=20)
        >>> enriched = enrich_with_dp_context(setups, scan_date="2026-03-16")
        >>> print(enriched[0]["dark_pool_context"]["confluence_status"])
        'CONVERGENT'
    """
    if not oi_setups:
        return []

    # Resolve scan_date
    resolved_date = scan_date or (oi_setups[0].get("scan_date") if oi_setups else None)
    if not resolved_date:
        raise ValueError(
            "scan_date must be provided either as a parameter or embedded in "
            "oi_setups[0]['scan_date']."
        )

    # Collect unique tickers from the setup list
    tickers = list({s.get("underlying_symbol") or s.get("ticker") for s in oi_setups})
    tickers = [t for t in tickers if t]  # drop None

    # Fetch current spot prices for all tickers in a single batch call.
    # This runs once regardless of how many setups share the same ticker.
    spot_prices = _fetch_spot_prices(tickers)

    # Single Parquet read + window filter
    windowed = _load_lake_window(lake_path, tickers, resolved_date, lookback_sessions)

    # Aggregate to one row per ticker
    agg = _aggregate_window(windowed)
    agg = _add_dp_bias(agg)

    # Build lookup dict: ticker → dp_context_row
    dp_lookup: dict[str, dict[str, Any]] = {row[_TICKER_COL]: row for row in agg.to_dicts()}

    # OpEx context is scan-date-scoped (same for every setup in this batch).
    # Compute once and attach to all setups — avoids repeated date arithmetic.
    opex_ctx = get_opex_context(resolved_date)

    # Enrich each setup with LEFT JOIN semantics
    enriched: list[dict[str, Any]] = []
    for setup in oi_setups:
        ticker = setup.get("underlying_symbol") or setup.get("ticker")
        oi_bias = setup.get("directional_bias")

        dp_row = dp_lookup.get(ticker)
        if dp_row is None:
            context = _build_no_data_context(resolved_date, lookback_sessions)
        else:
            context = _build_dp_context(dp_row, oi_bias, resolved_date, lookback_sessions)

        enriched.append(
            {
                **setup,
                "current_spot_price": spot_prices.get(ticker),
                "dark_pool_context": context,
                "opex_context": opex_ctx,
            }
        )

    return enriched


def get_dp_bias_for_ticker(
    ticker: str,
    lake_path: str = "whale_pool_lake.parquet",
    scan_date: str = "",
    lookback_sessions: int = 10,
) -> dict[str, Any]:
    """
    Returns the aggregated DP bias context for a single ticker.

    Convenience wrapper around ``enrich_with_dp_context`` for single-ticker
    lookups (e.g. from a FastAPI endpoint that receives a ticker query param).

    Args:
        ticker (str): Stock ticker symbol, e.g. ``"NVDA"``.
        lake_path (str): Path to whale_pool_lake.parquet.
        scan_date (str): Upper boundary date (YYYY-MM-DD). Required.
        lookback_sessions (int): Number of sessions to include.

    Returns:
        dict[str, Any]: The ``dark_pool_context`` node for this ticker.
            Status is ``"NO_DATA"`` if the ticker has no lake history.

    Raises:
        ValueError: If scan_date is empty.
    """
    if not scan_date:
        raise ValueError("scan_date is required for get_dp_bias_for_ticker.")

    dummy_setup: dict[str, Any] = {
        "underlying_symbol": ticker,
        "directional_bias": None,
        "scan_date": scan_date,
    }
    result = enrich_with_dp_context(
        [dummy_setup],
        lake_path=lake_path,
        scan_date=scan_date,
        lookback_sessions=lookback_sessions,
    )
    return result[0]["dark_pool_context"]


# ---------------------------------------------------------------------------
# CLI — quick smoke test / standalone validation
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import json
    import sys

    sys.path.insert(0, ".")
    from oi_swing_scanner import scan_oi_anomalies, top_setups

    _SEP = "─" * 62
    csv_file = sys.argv[1] if len(sys.argv) > 1 else "chain_oi_feed/chain-oi-changes-2026-03-16.csv"
    lake_file = sys.argv[2] if len(sys.argv) > 2 else "whale_pool_lake.parquet"

    print(f"\n{_SEP}")
    print("  OI Confluence Service — smoke test")
    print(f"  CSV : {csv_file}")
    print(f"  Lake: {lake_file}")
    print(f"{_SEP}\n")

    setups = top_setups(scan_oi_anomalies(csv_file), n=20)
    enriched = enrich_with_dp_context(setups, lake_path=lake_file, lookback_sessions=10)

    # Summary of confluence distribution
    from collections import Counter

    confluence_counts = Counter(s["dark_pool_context"]["confluence_status"] for s in enriched)
    dp_bias_counts = Counter(s["dark_pool_context"]["dp_bias_label"] for s in enriched)

    print(f"{'Confluence distribution':}")
    for label, count in sorted(confluence_counts.items(), key=lambda x: -x[1]):
        print(f"  {label:<20} {count}")

    print(f"\n{'DP bias distribution':}")
    for label, count in sorted(dp_bias_counts.items(), key=lambda x: -x[1]):
        print(f"  {label!s:<20} {count}")

    print(f"\n{_SEP}")
    print("  TOP 3 FULLY ENRICHED PAYLOADS")
    print(f"{_SEP}\n")

    for i, setup in enumerate(enriched[:3], start=1):
        print(f"[{i}] {json.dumps(setup, indent=4, default=str)}\n")
