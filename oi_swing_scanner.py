"""
oi_swing_scanner.py — Mid-Term OI Anomaly Scanner (Premium Selling Focus)

Scans daily option chain OI-change CSV reports (chain-oi-changes-YYYY-MM-DD.csv)
for abnormal Open Interest spikes on mid-term contracts (DTE 30–45 days) that may
signal institutional positioning suitable for premium-selling strategies (credit
spreads, cash-secured puts, covered calls).

DESIGN PHILOSOPHY — FULL ISOLATION:
    This module has ZERO coupling to whale_pool_feed.py or any other FlowRadar
    engine. It reads only the OI chain CSV and produces clean, self-contained JSON
    payloads suitable for Dark Pool confluence fusion at a higher orchestration
    level (e.g. oi_confluence_service.py or a FastAPI router).

TWO-TIER QUALIFICATION LOGIC:
    ┌─────────────────────────────────────────────────────────────────────────┐
    │  Tier            │ Condition              │ Qualification criteria       │
    ├──────────────────┼────────────────────────┼──────────────────────────────┤
    │  NEW_POSITION    │ last_oi < 100          │ oi_diff_plain >= 2 000       │
    │                  │                        │ AND curr_oi   >= 5 000       │
    ├──────────────────┼────────────────────────┼──────────────────────────────┤
    │  EXISTING        │ last_oi >= 100         │ oi_change     >= 1.5 (150%)  │
    │                  │                        │ AND oi_diff_plain >= 1 000   │
    │                  │                        │ AND curr_oi   >= 5 000       │
    └─────────────────────────────────────────────────────────────────────────┘
    Note: oi_change is a multiplier in the source CSV (1.5 = 150% increase,
    meaning curr_oi is 2.5× last_oi). The threshold is lower than the short-term
    scanner because the 30-45 DTE OI base is larger — waiting for a 200% spike
    would filter out too many valid mid-term institutional builds.

QUALITY FILTERS applied before qualification (all conditions must pass):
    1. DTE:       30 <= dte <= 45                        (mid-term positioning window)
    2. Price:     stock_price > $10                      (exclude penny stocks)
    3. Multi-leg: prev_multi_leg_volume / (prev_vol + 1) < 30%
                  → filters out options dominated by spread/hedge activity,
                  where OI spikes reflect rolling of legs, not directional bets

DIRECTIONAL BIAS (option-type-aware, fully vectorised):
    ┌─────────────┬───────────────────────────────────┬──────────────────┐
    │  Option     │  Volume condition                  │  Bias label      │
    ├─────────────┼───────────────────────────────────┼──────────────────┤
    │  CALL       │  prev_ask_volume > prev_bid_volume │  BULLISH         │
    │  CALL       │  prev_bid_volume > prev_ask_volume │  BEARISH         │
    │  PUT        │  prev_ask_volume > prev_bid_volume │  BEARISH         │
    │  PUT        │  prev_bid_volume > prev_ask_volume │  BULLISH         │
    │  any        │  equal                             │  NEUTRAL         │
    └─────────────┴───────────────────────────────────┴──────────────────┘

SPIKE TIER LABELS:
    NEW_POSITION  — last_oi < 100 (fresh contract or near-zero history)
    200%-500%     — oi_change in [2.0, 5.0)
    500%-1000%    — oi_change in [5.0, 10.0)
    1000%+        — oi_change >= 10.0

OUTPUT:
    pl.DataFrame with qualified setups, sorted by oi_diff_plain descending.
    Use top_setups() to get a list[dict] and setup_to_json() for a single
    structured payload ready for Gemini confluence analysis.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import polars as pl

# ---------------------------------------------------------------------------
# Qualification thresholds
# ---------------------------------------------------------------------------

MIN_DTE: int = 30
MAX_DTE: int = 45
MIN_STOCK_PRICE: float = 10.0
MAX_MULTI_LEG_RATIO: float = 0.30

# Tier 1 — New positions (last_oi below this ceiling → ignore oi_change ratio)
NEW_POSITION_LAST_OI_CEILING: int = 100
NEW_POSITION_MIN_DIFF: int = 2_000
NEW_POSITION_MIN_CURR_OI: int = 5_000

# Tier 2 — Existing positions (last_oi >= ceiling)
EXISTING_MIN_OI_CHANGE: float = 1.5    # multiplier: 1.5 == 150% spike
EXISTING_MIN_DIFF: int = 1_000
EXISTING_MIN_CURR_OI: int = 5_000

# Spike tier display thresholds
_SPIKE_TIER_MEDIUM_CEIL: float = 5.0   # 200%–500%
_SPIKE_TIER_HIGH_CEIL: float = 10.0    # 500%–1000%

# ---------------------------------------------------------------------------
# CSV type schema (all 31 source columns)
# Used as schema_overrides so Polars applies explicit types instead of
# inference, which can silently widen or narrow numeric precision on
# large files (239 k rows).
# ---------------------------------------------------------------------------

_CSV_SCHEMA_OVERRIDES: dict[str, Any] = {
    "oi_diff_plain":               pl.Int64,
    "option_symbol":               pl.Utf8,
    "underlying_symbol":           pl.Utf8,
    "strike":                      pl.Float64,
    "last_oi":                     pl.Float64,
    "curr_oi":                     pl.Float64,
    "volume":                      pl.Float64,
    "last_date":                   pl.Utf8,
    "curr_date":                   pl.Utf8,
    "oi_change":                   pl.Float64,
    "rnk":                         pl.Int64,
    "last_fill":                   pl.Float64,
    "last_ask":                    pl.Float64,
    "last_bid":                    pl.Float64,
    "percentage_of_total":         pl.Float64,
    "prev_total_premium":          pl.Float64,
    "prev_neutral_volume":         pl.Float64,
    "prev_mid_volume":             pl.Float64,
    "prev_bid_volume":             pl.Float64,
    "prev_ask_volume":             pl.Float64,
    "prev_stock_multi_leg_volume": pl.Float64,
    "prev_multi_leg_volume":       pl.Float64,
    "trades":                      pl.Int64,
    "avg_price":                   pl.Float64,
    "curr_vol":                    pl.Float64,
    "prev_vol":                    pl.Float64,
    "next_earnings_date":          pl.Utf8,
    "er_time":                     pl.Utf8,
    "sector":                      pl.Utf8,
    "stock_price":                 pl.Float64,
    "dte":                         pl.Int32,
}

# Final output columns — ordered for readability in JSON payloads
_OUTPUT_COLUMNS: list[str] = [
    "scan_date",
    "underlying_symbol",
    "option_symbol",
    "option_type",
    "strike",
    "dte",
    "expiration_date",
    "curr_oi",
    "last_oi",
    "oi_diff_plain",
    "oi_change",
    "spike_tier",
    "directional_bias",
    "ask_ratio",
    "stock_price",
    "sector",
    "is_etf",
    "near_earnings",
    "next_earnings_date",
    "er_time",
    "prev_total_premium",
    "trades",
    "avg_price",
    "last_ask",
    "last_bid",
]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _parse_scan_date(csv_path: str) -> str:
    """
    Extracts the scan date (YYYY-MM-DD) from the CSV filename or first data row.

    Strategy 1: parse from filename convention chain-oi-changes-YYYY-MM-DD.csv.
    Strategy 2: fall back to reading the curr_date column from the first CSV row.

    Args:
        csv_path (str): Absolute or relative path to the OI chain CSV.

    Returns:
        str: ISO date string YYYY-MM-DD.

    Raises:
        ValueError: If the date cannot be determined from either source.
    """
    m = re.search(r"(\d{4}-\d{2}-\d{2})", Path(csv_path).name)
    if m:
        return m.group(1)

    sample = pl.read_csv(csv_path, n_rows=1, columns=["curr_date"])
    if not sample.is_empty():
        raw = str(sample["curr_date"][0])
        if re.match(r"\d{4}-\d{2}-\d{2}", raw):
            return raw[:10]

    raise ValueError(
        f"Cannot determine scan date from: {csv_path}\n"
        "Expected filename pattern: chain-oi-changes-YYYY-MM-DD.csv "
        "or a valid 'curr_date' column in the CSV."
    )


def _load_raw(csv_path: str) -> pl.DataFrame:
    """
    Reads the OI chain CSV with explicit type overrides.

    Applies _CSV_SCHEMA_OVERRIDES to prevent inference errors on large files.
    Empty strings and common null tokens are converted to pl.Null so downstream
    filter/arithmetic expressions don't silently treat them as zero or "".

    Args:
        csv_path (str): Path to the chain-oi-changes-YYYY-MM-DD.csv file.

    Returns:
        pl.DataFrame: Raw DataFrame with all 31 source columns and correct types.
    """
    return pl.read_csv(
        csv_path,
        schema_overrides=_CSV_SCHEMA_OVERRIDES,
        null_values=["", "null", "NULL", "NA", "N/A"],
        try_parse_dates=False,
    )


def _apply_base_filters(df: pl.DataFrame) -> pl.DataFrame:
    """
    Eliminates noise rows before signal qualification.

    Three independent filters applied in a single vectorised pass:

    1. DTE window   : 30 <= dte <= 45  (mid-term positioning window — premium selling horizon)
    2. Price floor  : stock_price > $10  (removes penny stocks and micro-caps
                      where OI spikes are retail/binary-event speculation)
    3. Multi-leg cap: prev_multi_leg_volume / (prev_vol + 1) < 30%
                      Rows where >30% of yesterday's volume was multi-leg
                      (spreads, collars, covered writes) are excluded.
                      prev_vol + 1 in denominator prevents division-by-zero
                      when the previous session had no recorded volume.

    Args:
        df (pl.DataFrame): Raw DataFrame from _load_raw().

    Returns:
        pl.DataFrame: Filtered DataFrame, typically 5–10% of input row count.
    """
    multi_leg_ratio = (
        pl.col("prev_multi_leg_volume").fill_null(0.0)
        / (pl.col("prev_vol").fill_null(0.0) + 1.0)
    )
    return df.filter(
        (pl.col("dte") >= MIN_DTE)
        & (pl.col("dte") <= MAX_DTE)
        & (pl.col("stock_price").fill_null(0.0) > MIN_STOCK_PRICE)
        & (multi_leg_ratio < MAX_MULTI_LEG_RATIO)
    )


def _add_option_type_and_expiry(df: pl.DataFrame) -> pl.DataFrame:
    """
    Parses option_type (CALL/PUT) and expiration_date from the OCC option symbol.

    OCC symbol format: {TICKER}{YYMMDD}{C|P}{00STRIKE000}
    Example: TSLA260320C00680000
      - TSLA    → underlying (variable length, present in underlying_symbol column)
      - 260320  → expiration date 2026-03-20 (YYMMDD)
      - C       → CALL
      - 00680000 → strike $680.00

    Regex r"\\d{6}([CP])\\d{8}$" is anchored to the end of the symbol string,
    making it robust against tickers of any length.

    Args:
        df (pl.DataFrame): DataFrame with option_symbol column.

    Returns:
        pl.DataFrame: DataFrame with added option_type (Utf8) and
            expiration_date (Utf8, YYYY-MM-DD format) columns.
    """
    option_type_raw = pl.col("option_symbol").str.extract(
        r"\d{6}([CP])\d{8}$", group_index=1
    )
    expiry_raw = pl.col("option_symbol").str.extract(
        r"(\d{6})[CP]\d{8}$", group_index=1
    )

    return df.with_columns(
        [
            pl.when(option_type_raw == "C")
            .then(pl.lit("CALL"))
            .when(option_type_raw == "P")
            .then(pl.lit("PUT"))
            .otherwise(pl.lit(None))
            .alias("option_type"),
            expiry_raw.str.strptime(pl.Date, format="%y%m%d", strict=False)
            .dt.strftime("%Y-%m-%d")
            .alias("expiration_date"),
        ]
    )


def _add_spike_tier(df: pl.DataFrame) -> pl.DataFrame:
    """
    Classifies each row into a spike tier label based on last_oi and oi_change.

    Tier assignment order (first match wins):
        NEW_POSITION : last_oi < NEW_POSITION_LAST_OI_CEILING (100)
        1000%+       : oi_change >= 10.0
        500%-1000%   : oi_change in [5.0, 10.0)
        200%-500%    : oi_change in [2.0, 5.0)
        null         : below all thresholds (will be filtered out in _qualify_setups)

    Args:
        df (pl.DataFrame): DataFrame with last_oi and oi_change columns.

    Returns:
        pl.DataFrame: DataFrame with added spike_tier (Utf8) column.
    """
    return df.with_columns(
        pl.when(pl.col("last_oi") < NEW_POSITION_LAST_OI_CEILING)
        .then(pl.lit("NEW_POSITION"))
        .when(pl.col("oi_change") >= _SPIKE_TIER_HIGH_CEIL)
        .then(pl.lit("1000%+"))
        .when(pl.col("oi_change") >= _SPIKE_TIER_MEDIUM_CEIL)
        .then(pl.lit("500%-1000%"))
        .when(pl.col("oi_change") >= EXISTING_MIN_OI_CHANGE)
        .then(pl.lit("200%-500%"))
        .otherwise(pl.lit(None))
        .alias("spike_tier")
    )


def _add_directional_bias(df: pl.DataFrame) -> pl.DataFrame:
    """
    Adds ask_ratio and directional_bias columns using prev session volume flow.

    ask_ratio: proportion of previous session volume that hit the ask price.
        Formula: prev_ask_volume / (prev_bid_volume + prev_ask_volume + 1)
        Range [0, 1]. The +1 in the denominator prevents division-by-zero on
        contracts with zero recorded volume in both directions.

    directional_bias: option-type-aware signal derived from which side of the
        market was more aggressive in the previous session.

        • CALL + ask_dominant (ask > bid) → BULLISH   (paying up to buy calls)
        • CALL + bid_dominant (bid > ask) → BEARISH   (selling pressure on calls)
        • PUT  + ask_dominant             → BEARISH   (paying up to buy puts)
        • PUT  + bid_dominant             → BULLISH   (selling puts = bullish exposure)
        • Neither dominant                → NEUTRAL

    Args:
        df (pl.DataFrame): DataFrame with prev_ask_volume, prev_bid_volume,
            and option_type columns.

    Returns:
        pl.DataFrame: DataFrame with added ask_ratio (Float64, 4dp) and
            directional_bias (Utf8) columns.
    """
    ask_vol = pl.col("prev_ask_volume").fill_null(0.0)
    bid_vol = pl.col("prev_bid_volume").fill_null(0.0)

    ask_ratio = (ask_vol / (bid_vol + ask_vol + 1.0)).round(4)

    ask_dominant = ask_vol > bid_vol
    bid_dominant = bid_vol > ask_vol

    return df.with_columns(
        [
            ask_ratio.alias("ask_ratio"),
            pl.when((pl.col("option_type") == "CALL") & ask_dominant)
            .then(pl.lit("BULLISH"))
            .when((pl.col("option_type") == "CALL") & bid_dominant)
            .then(pl.lit("BEARISH"))
            .when((pl.col("option_type") == "PUT") & ask_dominant)
            .then(pl.lit("BEARISH"))
            .when((pl.col("option_type") == "PUT") & bid_dominant)
            .then(pl.lit("BULLISH"))
            .otherwise(pl.lit("NEUTRAL"))
            .alias("directional_bias"),
        ]
    )


def _add_flags(df: pl.DataFrame) -> pl.DataFrame:
    """
    Adds is_etf and near_earnings boolean flags.

    is_etf: True when the sector column is null or blank.
        ETF/Index instruments (EEM, HYG, SPY, GLD, XLB…) have no GICS sector
        in the source data. They represent macro hedging rather than stock-
        specific positioning and should be evaluated differently by the LLM.

    near_earnings: True when next_earnings_date is present and falls on or
        before the option's expiration_date. This flags binary-event risk —
        an OI spike near earnings may be speculation on the binary outcome
        rather than directional Smart Money flow.

    Args:
        df (pl.DataFrame): DataFrame with sector, next_earnings_date,
            and expiration_date columns.

    Returns:
        pl.DataFrame: DataFrame with added is_etf (Boolean) and
            near_earnings (Boolean) columns.
    """
    # is_etf: sector null or empty string
    df = df.with_columns(
        (pl.col("sector").is_null() | (pl.col("sector").str.strip_chars() == "")).alias(
            "is_etf"
        )
    )

    # near_earnings: parse both dates and compare
    earnings_parsed = (
        pl.col("next_earnings_date")
        .str.strip_chars()
        .str.strptime(pl.Date, format="%Y-%m-%d", strict=False)
    )
    expiration_parsed = pl.col("expiration_date").str.strptime(
        pl.Date, format="%Y-%m-%d", strict=False
    )

    df = df.with_columns(
        pl.when(
            pl.col("next_earnings_date").is_not_null()
            & (pl.col("next_earnings_date").str.strip_chars() != "")
        )
        .then(earnings_parsed <= expiration_parsed)
        .otherwise(pl.lit(False))
        .alias("near_earnings")
    )

    return df


def _add_derived_columns(df: pl.DataFrame, scan_date: str) -> pl.DataFrame:
    """
    Orchestrates all derived column additions in the correct dependency order.

    Dependency order:
        1. option_type + expiration_date  (needed by near_earnings comparison)
        2. spike_tier                     (needed by _qualify_setups filter)
        3. directional_bias + ask_ratio   (depends on option_type)
        4. is_etf + near_earnings flags   (depends on expiration_date)
        5. scan_date literal              (final annotation)

    Args:
        df (pl.DataFrame): Filtered DataFrame from _apply_base_filters().
        scan_date (str): ISO date string YYYY-MM-DD of the current session.

    Returns:
        pl.DataFrame: Enriched DataFrame ready for _qualify_setups().
    """
    df = _add_option_type_and_expiry(df)
    df = _add_spike_tier(df)
    df = _add_directional_bias(df)
    df = _add_flags(df)
    df = df.with_columns(pl.lit(scan_date).alias("scan_date"))
    return df


def _qualify_setups(df: pl.DataFrame) -> pl.DataFrame:
    """
    Applies two-tier OI anomaly qualification and removes unqualified rows.

    Tier logic (evaluated independently, combined with OR):

    NEW_POSITION tier (last_oi < NEW_POSITION_LAST_OI_CEILING):
        Qualification ignores the oi_change ratio (which is mathematically
        unstable when last_oi is near zero). Instead requires:
          • oi_diff_plain >= NEW_POSITION_MIN_DIFF (2 000 contracts)
          • curr_oi       >= NEW_POSITION_MIN_CURR_OI (5 000 contracts)

    EXISTING tier (last_oi >= NEW_POSITION_LAST_OI_CEILING):
        Standard spike detection requiring:
          • oi_change     >= EXISTING_MIN_OI_CHANGE (1.5 = 150% spike)
          • oi_diff_plain >= EXISTING_MIN_DIFF (1 000 contracts)
          • curr_oi       >= EXISTING_MIN_CURR_OI (5 000 contracts)

    A secondary filter on spike_tier IS NOT NULL implicitly removes any rows
    where oi_change is below all tier thresholds (e.g. oi_change = 1.2 with
    last_oi >= 100 would have spike_tier = null and be excluded).

    Args:
        df (pl.DataFrame): Enriched DataFrame from _add_derived_columns().

    Returns:
        pl.DataFrame: Qualified anomaly setups sorted by oi_diff_plain descending.
    """
    new_position_mask = (
        (pl.col("last_oi") < NEW_POSITION_LAST_OI_CEILING)
        & (pl.col("oi_diff_plain") >= NEW_POSITION_MIN_DIFF)
        & (pl.col("curr_oi") >= NEW_POSITION_MIN_CURR_OI)
    )

    existing_mask = (
        (pl.col("last_oi") >= NEW_POSITION_LAST_OI_CEILING)
        & (pl.col("oi_change") >= EXISTING_MIN_OI_CHANGE)
        & (pl.col("oi_diff_plain") >= EXISTING_MIN_DIFF)
        & (pl.col("curr_oi") >= EXISTING_MIN_CURR_OI)
    )

    return (
        df.filter(new_position_mask | existing_mask)
        .filter(pl.col("spike_tier").is_not_null())
        .sort("oi_diff_plain", descending=True)
    )


def _select_output_columns(df: pl.DataFrame) -> pl.DataFrame:
    """
    Selects, casts, and orders the final output columns.

    Drops all raw internals not needed downstream (prev_neutral_volume,
    prev_mid_volume, rnk, percentage_of_total, etc.) to keep JSON payloads
    lean for LLM consumption.

    curr_oi and last_oi are cast to Int64 — OI values are always whole numbers
    in the source data (stored as Float64 in the CSV for null-safety).

    Args:
        df (pl.DataFrame): Qualified DataFrame from _qualify_setups().

    Returns:
        pl.DataFrame: Clean output DataFrame with _OUTPUT_COLUMNS only.
    """
    return df.select(
        [
            pl.col("scan_date"),
            pl.col("underlying_symbol"),
            pl.col("option_symbol"),
            pl.col("option_type"),
            pl.col("strike").round(2),
            pl.col("dte"),
            pl.col("expiration_date"),
            pl.col("curr_oi").cast(pl.Int64),
            pl.col("last_oi").cast(pl.Int64),
            pl.col("oi_diff_plain"),
            pl.col("oi_change").round(4),
            pl.col("spike_tier"),
            pl.col("directional_bias"),
            pl.col("ask_ratio"),
            pl.col("stock_price").round(2),
            pl.col("sector"),
            pl.col("is_etf"),
            pl.col("near_earnings"),
            pl.col("next_earnings_date"),
            pl.col("er_time"),
            pl.col("prev_total_premium").round(2),
            pl.col("trades"),
            pl.col("avg_price").round(4),
            pl.col("last_ask").round(4),
            pl.col("last_bid").round(4),
        ]
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def scan_oi_anomalies(
    csv_path: str,
    scan_date: str | None = None,
) -> pl.DataFrame:
    """
    Runs the full OI anomaly scan pipeline on a daily chain-oi-changes CSV.

    This is the main entry point. Executes the complete pipeline:
        1. Resolve scan_date (from filename or CSV content)
        2. Load raw CSV with typed schema
        3. Apply base filters (DTE, price, multi-leg)
        4. Add all derived columns (option_type, spike_tier, bias, flags)
        5. Qualify anomalies using two-tier logic
        6. Select and order final output columns
        7. Sort by oi_diff_plain descending

    Args:
        csv_path (str): Path to chain-oi-changes-YYYY-MM-DD.csv.
        scan_date (str | None): Override scan date as YYYY-MM-DD string.
            Auto-detected from filename when None.

    Returns:
        pl.DataFrame: All qualified OI anomaly setups for the session,
            sorted by absolute OI change magnitude (oi_diff_plain) descending.
            Returns an empty DataFrame with correct schema when no setups qualify.
            Only contracts within the 30–45 DTE mid-term window are included.
    """
    resolved_date = scan_date or _parse_scan_date(csv_path)

    raw = _load_raw(csv_path)
    filtered = _apply_base_filters(raw)
    enriched = _add_derived_columns(filtered, resolved_date)
    qualified = _qualify_setups(enriched)
    return _select_output_columns(qualified)


def top_setups(df: pl.DataFrame, n: int = 20) -> list[dict[str, Any]]:
    """
    Returns the top N qualified OI anomaly setups as a list of Python dicts.

    Setups are already sorted by oi_diff_plain descending from scan_oi_anomalies().
    This function slices the top N rows and serialises to dicts for JSON use.

    Args:
        df (pl.DataFrame): Result of scan_oi_anomalies().
        n (int): Maximum number of setups to return. Defaults to 20.

    Returns:
        list[dict[str, Any]]: List of setup dicts, at most n items.
            Each dict contains all _OUTPUT_COLUMNS as keys.
    """
    return df.head(n).to_dicts()


def setup_to_json(row: dict[str, Any]) -> dict[str, Any]:
    """
    Formats a single OI setup dict into a structured JSON payload for Gemini.

    Organises the flat dict into logical sections for easier LLM parsing:
        - identification   : what instrument, when, where
        - oi_spike         : the anomaly magnitude and tier
        - directional_signal: where volume pressure was concentrated
        - premium_data     : absolute dollar size of the positioning
        - risk_flags       : earnings binary risk, ETF macro hedge warnings

    Args:
        row (dict[str, Any]): A single row from top_setups() output or
            df.to_dicts()[i].

    Returns:
        dict[str, Any]: Structured payload ready for Gemini confluence analysis.

    Example payload shape:
        {
          "scan_date": "2026-03-16",
          "identification": { "ticker": "TSLA", "option_type": "CALL", ... },
          "oi_spike": { "curr_oi": 127903, "oi_change_x": 31.258, ... },
          "directional_signal": { "bias": "BULLISH", "ask_ratio": 0.9951, ... },
          "premium_data": { "prev_session_total_premium_usd": 125062.0 },
          "risk_flags": { "near_earnings": False, ... }
        }
    """
    sector = row.get("sector")
    return {
        "scan_date": row.get("scan_date"),
        "identification": {
            "ticker":          row.get("underlying_symbol"),
            "option_symbol":   row.get("option_symbol"),
            "option_type":     row.get("option_type"),
            "strike":          row.get("strike"),
            "expiration_date": row.get("expiration_date"),
            "dte":             row.get("dte"),
            "sector":          sector if sector else "ETF/Index",
            "stock_price":     row.get("stock_price"),
        },
        "oi_spike": {
            "curr_oi":       row.get("curr_oi"),
            "last_oi":       row.get("last_oi"),
            "oi_diff_plain": row.get("oi_diff_plain"),
            # oi_change_x is the raw multiplier from the source file:
            # 2.0 = OI doubled (+100%), 5.0 = OI increased 5x (+400%)
            "oi_change_x":   row.get("oi_change"),
            "spike_tier":    row.get("spike_tier"),
        },
        "directional_signal": {
            "bias":           row.get("directional_bias"),
            # ask_ratio: fraction of prev session volume that hit the ask
            # > 0.7 = strongly aggressive buying; < 0.3 = selling pressure
            "ask_ratio":      row.get("ask_ratio"),
            "avg_fill_price": row.get("avg_price"),
            "last_ask":       row.get("last_ask"),
            "last_bid":       row.get("last_bid"),
            "trades":         row.get("trades"),
        },
        "premium_data": {
            "prev_session_total_premium_usd": row.get("prev_total_premium"),
        },
        "risk_flags": {
            "near_earnings":   row.get("near_earnings"),
            "earnings_date":   row.get("next_earnings_date") or None,
            "earnings_timing": row.get("er_time") or None,
            "is_etf_or_index": row.get("is_etf"),
        },
    }


def scan_ticker_all(
    csv_path: str,
    ticker: str,
    scan_date: str | None = None,
) -> pl.DataFrame:
    """
    Returns all DTE 30–45 contracts for a specific ticker without spike qualification.

    Unlike ``scan_oi_anomalies()``, which filters only confirmed anomaly spikes,
    this function applies base filters (DTE window, price floor, multi-leg cap)
    only — skipping spike-tier qualification thresholds entirely.  Returns the
    complete mid-term OI picture for the requested stock, including contracts whose
    oi_change is below the anomaly threshold but still worth reviewing.

    Used by the Ticker Search feature — a targeted single-stock lookup that shows
    the full DTE 30–45 chain rather than just the qualified spike rows.

    Args:
        csv_path (str): Path to chain-oi-changes-YYYY-MM-DD.csv.
        ticker (str): Ticker symbol to search for (case-insensitive).
        scan_date (str | None): Override scan date as YYYY-MM-DD string.
            Auto-detected from filename or CSV content when None.

    Returns:
        pl.DataFrame: All DTE 30–45 contracts for the ticker, sorted by strike
            ascending then option_type.  Returns an empty DataFrame with the
            correct output schema if the ticker has no contracts in the window.
    """
    resolved_date = scan_date or _parse_scan_date(csv_path)

    raw = _load_raw(csv_path)
    filtered = _apply_base_filters(raw)
    enriched = _add_derived_columns(filtered, resolved_date)

    ticker_upper = ticker.strip().upper()
    ticker_df = enriched.filter(pl.col("underlying_symbol") == ticker_upper)

    if ticker_df.is_empty():
        # Return empty DataFrame with the correct output schema
        return _select_output_columns(enriched.head(0))

    return (
        _select_output_columns(ticker_df)
        .sort(["strike", "option_type"])
    )


def scan_summary(df: pl.DataFrame) -> dict[str, Any]:
    """
    Computes aggregate statistics over the qualified setups DataFrame.

    Useful for logging, the LiveTerminal component, and providing the LLM
    with a high-level context paragraph before listing individual setups.

    Args:
        df (pl.DataFrame): Result of scan_oi_anomalies().

    Returns:
        dict[str, Any]: Summary dict with counts, breakdowns by tier / type /
            bias / sector, and risk flag counts.
    """
    if df.is_empty():
        return {
            "total_setups": 0,
            "scan_date": None,
            "by_spike_tier": {},
            "by_option_type": {},
            "by_directional_bias": {},
            "top_sectors": [],
            "near_earnings_count": 0,
            "etf_count": 0,
            "bullish_calls": 0,
            "bearish_puts": 0,
        }

    scan_date = df["scan_date"][0]

    def _count_group(col: str) -> dict[str, int]:
        return {
            row[col]: row["count"]
            for row in df.group_by(col)
            .agg(pl.len().alias("count"))
            .sort("count", descending=True)
            .to_dicts()
        }

    top_sectors = (
        df.filter(~pl.col("is_etf"))
        .group_by("sector")
        .agg(pl.len().alias("count"))
        .sort("count", descending=True)
        .head(8)
        .select(["sector", "count"])
        .to_dicts()
    )

    bullish_calls = df.filter(
        (pl.col("option_type") == "CALL") & (pl.col("directional_bias") == "BULLISH")
    ).height

    bearish_puts = df.filter(
        (pl.col("option_type") == "PUT") & (pl.col("directional_bias") == "BEARISH")
    ).height

    return {
        "total_setups":          df.height,
        "scan_date":             scan_date,
        "by_spike_tier":         _count_group("spike_tier"),
        "by_option_type":        _count_group("option_type"),
        "by_directional_bias":   _count_group("directional_bias"),
        "top_sectors":           top_sectors,
        "near_earnings_count":   int(df["near_earnings"].sum()),
        "etf_count":             int(df["is_etf"].sum()),
        "bullish_calls":         bullish_calls,
        "bearish_puts":          bearish_puts,
    }


# ---------------------------------------------------------------------------
# CLI — quick smoke test / standalone validation
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import json
    import sys

    _SEP = "─" * 60
    csv_file = sys.argv[1] if len(sys.argv) > 1 else "chain_oi_feed/chain-oi-changes-2026-03-16.csv"

    print(f"\n{_SEP}")
    print(f"  OI Swing Scanner — {csv_file}")
    print(f"{_SEP}\n")

    result = scan_oi_anomalies(csv_file)
    summary = scan_summary(result)

    print(f"📊 SCAN SUMMARY  (date: {summary['scan_date']})")
    print(f"   Total qualified setups : {summary['total_setups']}")
    print(f"   Bullish calls          : {summary['bullish_calls']}")
    print(f"   Bearish puts           : {summary['bearish_puts']}")
    print(f"   Near-earnings flagged  : {summary['near_earnings_count']}")
    print(f"   ETF/Index instruments  : {summary['etf_count']}")
    print(f"\n   Spike tiers  : {summary['by_spike_tier']}")
    print(f"   Option types : {summary['by_option_type']}")
    print(f"   Bias split   : {summary['by_directional_bias']}")
    print(f"\n   Top sectors  :")
    for s in summary["top_sectors"]:
        print(f"     {s['sector']:<30} {s['count']:>4} setups")

    print(f"\n{_SEP}")
    print(f"  TOP 5 SETUPS (by oi_diff_plain):")
    print(f"{_SEP}\n")

    for i, setup in enumerate(top_setups(result, n=5), start=1):
        payload = setup_to_json(setup)
        print(f"[{i}] {json.dumps(payload, indent=4, default=str)}\n")

