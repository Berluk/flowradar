"""
Shared fixtures for the OI Swing Scanner test suite.

Provides:
    _make_oi_row(**kwargs)   — default OI chain CSV row dict (override any field)
    _make_oi_csv(rows)       — renders rows to a CSV string
    oi_csv_factory(tmp_path) — fixture: factory that writes a CSV file and
                               returns its absolute path
    minimal_lake(tmp_path)   — fixture: a minimal whale_pool_lake.parquet
                               with one AAPL session of bullish DP data
"""
from __future__ import annotations

import csv
import io
from typing import Any

import polars as pl
import pytest

# ---------------------------------------------------------------------------
# OI chain CSV helpers
# ---------------------------------------------------------------------------

# All columns that oi_swing_scanner._CSV_SCHEMA_OVERRIDES references, plus a
# few extras that are always present in the real Unusual Whales CSV file.
_OI_CSV_COLUMNS: list[str] = [
    "option_symbol", "underlying_symbol", "strike",
    "last_oi", "curr_oi", "oi_diff_plain", "oi_change",
    "volume", "last_date", "curr_date", "rnk",
    "last_fill", "last_ask", "last_bid",
    "percentage_of_total", "prev_total_premium",
    "prev_neutral_volume", "prev_mid_volume",
    "prev_bid_volume", "prev_ask_volume",
    "prev_stock_multi_leg_volume", "prev_multi_leg_volume",
    "trades", "avg_price", "curr_vol", "prev_vol",
    "next_earnings_date", "er_time", "sector",
    "stock_price", "dte",
]


def _make_oi_row(**kwargs: Any) -> dict[str, Any]:
    """
    Returns a valid OI chain CSV row dict with sensible defaults.

    Defaults represent a qualifying AAPL CALL setup:
      • EXISTING tier  (last_oi=500, oi_change=11.0 → 1000%+)
      • DTE=35         (within 30–45 mid-term window)
      • stock_price=200 (above $10 floor)
      • multi-leg < 30% (100/700 = 14%)
      • BULLISH bias   (ask > bid on a CALL)
      • No earnings flag
      • Technology sector (not ETF)

    OCC symbol AAPL260420C00200000:
      AAPL · 2026-04-20 · CALL · $200  (35 DTE from scan date 2026-03-16)
    """
    defaults: dict[str, Any] = {
        "option_symbol":               "AAPL260420C00200000",
        "underlying_symbol":           "AAPL",
        "strike":                      "200.0",
        "last_oi":                     "500",
        "curr_oi":                     "6000",
        "oi_diff_plain":               "5500",
        "oi_change":                   "11.0",       # 1000%+ tier
        "volume":                      "5500",
        "last_date":                   "2026-03-15",
        "curr_date":                   "2026-03-16",
        "rnk":                         "1",
        "last_fill":                   "2.50",
        "last_ask":                    "2.60",
        "last_bid":                    "2.40",
        "percentage_of_total":         "0.10",
        "prev_total_premium":          "750000.00",
        "prev_neutral_volume":         "0",
        "prev_mid_volume":             "0",
        "prev_bid_volume":             "200",
        "prev_ask_volume":             "500",        # ask > bid → BULLISH on CALL
        "prev_stock_multi_leg_volume": "0",
        "prev_multi_leg_volume":       "100",        # 100/700 = 14% < 30%
        "trades":                      "10",
        "avg_price":                   "2.50",
        "curr_vol":                    "5500",
        "prev_vol":                    "700",
        "next_earnings_date":          "",
        "er_time":                     "",
        "sector":                      "Technology",
        "stock_price":                 "200.0",
        "dte":                         "35",         # within 30–45 mid-term window
    }
    defaults.update(kwargs)
    return defaults


def _make_oi_csv(rows: list[dict[str, Any]]) -> str:
    """Renders a list of row dicts to a CSV string with OI chain column names."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=_OI_CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        full = {col: "" for col in _OI_CSV_COLUMNS}
        full.update(row)
        writer.writerow(full)
    return buf.getvalue()


@pytest.fixture()
def oi_csv_factory(tmp_path):
    """
    Factory fixture: call with a list of row dicts to get a dated CSV path.

    The file is named chain-oi-changes-2026-03-16.csv so that
    _parse_scan_date() correctly extracts the date from the filename,
    avoiding any dependency on the curr_date column.
    """
    def _make(rows: list[dict[str, Any]], date: str = "2026-03-16") -> str:
        p = tmp_path / f"chain-oi-changes-{date}.csv"
        p.write_text(_make_oi_csv(rows))
        return str(p)
    return _make


# ---------------------------------------------------------------------------
# Minimal Parquet lake fixture
# ---------------------------------------------------------------------------

def _lake_row(
    ticker: str,
    date: str,
    cvd_150k: float = 0.0,
    cvd_500k: float = 0.0,
    cvd_2m: float = 0.0,
    cvd_5m: float = 0.0,
    cvd_block: float = 0.0,
    block_buy: int = 0,
    block_sell: int = 0,
    total_vol: int = 0,
    whale_trades: int = 0,
) -> dict[str, Any]:
    return {
        "ticker":                        ticker,
        "date":                          date,
        "DP_CVD_Intraday_t10k_50k":      0.0,
        "DP_CVD_Intraday_t50k_150k":     0.0,
        "DP_CVD_Intraday_t150k_500k":    cvd_150k,
        "DP_CVD_Intraday_t500k_2m":      cvd_500k,
        "DP_CVD_Intraday_t2m_5m":        cvd_2m,
        "DP_CVD_Intraday_t5m_plus":      cvd_5m,
        "DP_CVD_Block":                  cvd_block,
        "DP_Block_Buy_Vol":              block_buy,
        "DP_Block_Sell_Vol":             block_sell,
        "DP_Total_Vol_Raw":              total_vol,
        "DP_Whale_Trade_Count":          whale_trades,
    }


@pytest.fixture()
def minimal_lake(tmp_path) -> str:
    """
    Writes a minimal whale_pool_lake.parquet with AAPL bullish DP data
    (3 sessions leading up to 2026-03-16) and returns the file path.

    AAPL net CVD: +5_000_000 → BULLISH (well above the 1_000 floor).
    MSFT is absent — used for NO_DATA tests.
    """
    rows = [
        _lake_row("AAPL", "2026-03-14", cvd_150k=500_000, cvd_block=1_000_000,
                  block_buy=80_000, block_sell=20_000, total_vol=5_000_000, whale_trades=12),
        _lake_row("AAPL", "2026-03-15", cvd_150k=1_000_000, cvd_block=1_500_000,
                  block_buy=100_000, block_sell=30_000, total_vol=8_000_000, whale_trades=18),
        _lake_row("AAPL", "2026-03-16", cvd_150k=500_000, cvd_block=500_000,
                  block_buy=60_000, block_sell=10_000, total_vol=3_000_000, whale_trades=7),
    ]
    df = pl.DataFrame(rows)
    path = str(tmp_path / "whale_pool_lake.parquet")
    df.write_parquet(path)
    return path

