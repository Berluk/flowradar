"""
test_oi_confluence_service.py — Unit tests for oi_confluence_service.py

Coverage:
    _compute_confluence_status  — all 5 status values (CONVERGENT, DIVERGENT,
                                   NEUTRAL_OI, NEUTRAL_DP, NO_DATA)
    _add_dp_bias                — BULLISH / BEARISH / NEUTRAL + floor guard
    _round_or_none              — None safety, NaN safety, rounding
    _int_or_none                — None safety, type coercion
    _build_no_data_context      — correct null structure
    _build_dp_context           — FOUND status, confluence embedded
    enrich_with_dp_context      — empty input, LEFT JOIN semantics (NO_DATA for
                                   absent tickers), CONVERGENT/DIVERGENT output,
                                   all setups preserved, scan_date inference
"""
from __future__ import annotations

import math
import os
import sys

import polars as pl
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import oi_confluence_service as confluence
from oi_confluence_service import (
    _BIAS_NEUTRAL_FLOOR,
    _add_dp_bias,
    _build_dp_context,
    _build_no_data_context,
    _compute_confluence_status,
    _int_or_none,
    _round_or_none,
)
from tests.swing.conftest import _make_oi_row


# ---------------------------------------------------------------------------
# Minimal OI setup dict helpers
# ---------------------------------------------------------------------------

def _oi_setup(
    ticker: str = "AAPL",
    bias: str = "BULLISH",
    scan_date: str = "2026-03-16",
) -> dict:
    return {
        "underlying_symbol": ticker,
        "directional_bias": bias,
        "scan_date": scan_date,
        "option_type": "CALL",
        "strike": 200.0,
        "dte": 4,
    }


# ===========================================================================
# 1. _compute_confluence_status
# ===========================================================================

class TestComputeConfluenceStatus:

    def test_no_data_when_zero_sessions(self):
        assert _compute_confluence_status("BULLISH", "BULLISH", sessions_found=0) == "NO_DATA"

    def test_neutral_oi_when_oi_bias_neutral(self):
        assert _compute_confluence_status("NEUTRAL", "BULLISH", sessions_found=5) == "NEUTRAL_OI"

    def test_neutral_oi_when_oi_bias_none(self):
        assert _compute_confluence_status(None, "BULLISH", sessions_found=5) == "NEUTRAL_OI"

    def test_neutral_dp_when_dp_bias_neutral(self):
        assert _compute_confluence_status("BULLISH", "NEUTRAL", sessions_found=5) == "NEUTRAL_DP"

    def test_neutral_dp_when_dp_bias_none(self):
        assert _compute_confluence_status("BULLISH", None, sessions_found=5) == "NEUTRAL_DP"

    def test_convergent_bullish_bullish(self):
        assert _compute_confluence_status("BULLISH", "BULLISH", sessions_found=5) == "CONVERGENT"

    def test_convergent_bearish_bearish(self):
        assert _compute_confluence_status("BEARISH", "BEARISH", sessions_found=5) == "CONVERGENT"

    def test_divergent_bullish_bearish(self):
        assert _compute_confluence_status("BULLISH", "BEARISH", sessions_found=5) == "DIVERGENT"

    def test_divergent_bearish_bullish(self):
        assert _compute_confluence_status("BEARISH", "BULLISH", sessions_found=5) == "DIVERGENT"

    def test_no_data_takes_priority_over_neutral_oi(self):
        """NO_DATA must fire even when OI is also NEUTRAL."""
        assert _compute_confluence_status("NEUTRAL", "NEUTRAL", sessions_found=0) == "NO_DATA"


# ===========================================================================
# 2. _add_dp_bias
# ===========================================================================

class TestAddDpBias:

    def _label(self, net_cvd: float) -> str:
        # _add_dp_bias now requires all three CVD columns.
        # Set block = net_cvd, intraday = 0 so dp_bias_label matches net_cvd sign.
        df = pl.DataFrame({
            "dp_computed_net_cvd": [net_cvd],
            "dp_block_cvd_sum": [net_cvd],
            "dp_intraday_cvd_institutional": [0.0],
        })
        return _add_dp_bias(df)["dp_bias_label"][0]

    def test_strongly_positive_cvd_is_bullish(self):
        assert self._label(_BIAS_NEUTRAL_FLOOR + 1.0) == "BULLISH"

    def test_strongly_negative_cvd_is_bearish(self):
        assert self._label(-(_BIAS_NEUTRAL_FLOOR + 1.0)) == "BEARISH"

    def test_within_neutral_floor_positive_is_neutral(self):
        assert self._label(_BIAS_NEUTRAL_FLOOR - 0.1) == "NEUTRAL"

    def test_within_neutral_floor_negative_is_neutral(self):
        assert self._label(-(_BIAS_NEUTRAL_FLOOR - 0.1)) == "NEUTRAL"

    def test_exactly_at_floor_is_neutral(self):
        """Floor is exclusive — value == floor is NEUTRAL, not BULLISH."""
        assert self._label(_BIAS_NEUTRAL_FLOOR) == "NEUTRAL"

    def test_zero_is_neutral(self):
        assert self._label(0.0) == "NEUTRAL"


# ===========================================================================
# 3. _round_or_none / _int_or_none
# ===========================================================================

class TestRoundOrNone:

    def test_none_input_returns_none(self):
        assert _round_or_none(None, 2) is None

    def test_nan_input_returns_none(self):
        assert _round_or_none(float("nan"), 2) is None

    def test_rounds_correctly(self):
        assert _round_or_none(3.14159, 2) == 3.14

    def test_integer_input_works(self):
        assert _round_or_none(5, 2) == 5.0


class TestIntOrNone:

    def test_none_input_returns_none(self):
        assert _int_or_none(None) is None

    def test_float_truncated(self):
        assert _int_or_none(3.9) == 3

    def test_string_number_converted(self):
        assert _int_or_none("42") == 42

    def test_invalid_string_returns_none(self):
        assert _int_or_none("abc") is None


# ===========================================================================
# 4. _build_no_data_context
# ===========================================================================

class TestBuildNoDataContext:

    def test_status_is_no_data(self):
        ctx = _build_no_data_context("2026-03-16", 10)
        assert ctx["status"] == "NO_DATA"
        assert ctx["confluence_status"] == "NO_DATA"

    def test_sessions_found_is_zero(self):
        ctx = _build_no_data_context("2026-03-16", 10)
        assert ctx["sessions_found"] == 0

    def test_all_numeric_fields_are_none(self):
        ctx = _build_no_data_context("2026-03-16", 10)
        for field in [
            "dp_bias_label", "dp_computed_net_cvd",
            "dp_block_buy_vol", "dp_block_sell_vol",
            "dp_total_vol", "dp_whale_trades",
        ]:
            assert ctx[field] is None, f"Expected None for {field}"

    def test_lookback_sessions_preserved(self):
        ctx = _build_no_data_context("2026-03-16", 7)
        assert ctx["lookback_sessions_requested"] == 7


# ===========================================================================
# 5. _build_dp_context
# ===========================================================================

class TestBuildDpContext:

    def _make_dp_row(self, **kwargs) -> dict:
        base = {
            "dp_sessions_count": 3,
            "dp_first_date": "2026-03-14",
            "dp_last_date": "2026-03-16",
            "dp_intraday_cvd_institutional": 2_000_000.0,
            "dp_block_cvd_sum": 3_000_000.0,
            "dp_computed_net_cvd": 5_000_000.0,
            "dp_bias_label": "BULLISH",
            "dp_block_buy_vol": 200_000,
            "dp_block_sell_vol": 50_000,
            "dp_total_vol": 16_000_000,
            "dp_whale_trades": 37,
        }
        base.update(kwargs)
        return base

    def test_status_is_found(self):
        ctx = _build_dp_context(self._make_dp_row(), "BULLISH", "2026-03-16", 10)
        assert ctx["status"] == "FOUND"

    def test_convergent_status_embedded(self):
        ctx = _build_dp_context(self._make_dp_row(dp_bias_label="BULLISH"),
                                "BULLISH", "2026-03-16", 10)
        assert ctx["confluence_status"] == "CONVERGENT"

    def test_divergent_status_embedded(self):
        ctx = _build_dp_context(self._make_dp_row(dp_bias_label="BEARISH"),
                                "BULLISH", "2026-03-16", 10)
        assert ctx["confluence_status"] == "DIVERGENT"

    def test_net_cvd_rounded(self):
        ctx = _build_dp_context(self._make_dp_row(dp_computed_net_cvd=1_234_567.891),
                                "BULLISH", "2026-03-16", 10)
        assert ctx["dp_computed_net_cvd"] == round(1_234_567.891, 2)

    def test_sessions_count_preserved(self):
        ctx = _build_dp_context(self._make_dp_row(dp_sessions_count=5),
                                "BULLISH", "2026-03-16", 10)
        assert ctx["sessions_found"] == 5


# ===========================================================================
# 6. enrich_with_dp_context — integration with real Parquet lake
# ===========================================================================

class TestEnrichWithDpContext:
    """Uses the minimal_lake fixture from conftest.py."""

    def test_empty_setups_returns_empty_list(self, minimal_lake):
        result = confluence.enrich_with_dp_context([], lake_path=minimal_lake,
                                                   scan_date="2026-03-16")
        assert result == []

    def test_all_setups_preserved_left_join(self, minimal_lake):
        """INPUT count == OUTPUT count regardless of lake hits."""
        setups = [
            _oi_setup("AAPL"),   # has DP data
            _oi_setup("MSFT"),   # absent from lake → NO_DATA
            _oi_setup("TSLA"),   # absent from lake → NO_DATA
        ]
        result = confluence.enrich_with_dp_context(
            setups, lake_path=minimal_lake, scan_date="2026-03-16"
        )
        assert len(result) == 3

    def test_missing_ticker_gets_no_data_context(self, minimal_lake):
        """MSFT has no lake entries — dark_pool_context.status must be NO_DATA."""
        result = confluence.enrich_with_dp_context(
            [_oi_setup("MSFT")], lake_path=minimal_lake, scan_date="2026-03-16"
        )
        ctx = result[0]["dark_pool_context"]
        assert ctx["status"] == "NO_DATA"
        assert ctx["confluence_status"] == "NO_DATA"
        assert ctx["dp_computed_net_cvd"] is None

    def test_found_ticker_gets_found_status(self, minimal_lake):
        result = confluence.enrich_with_dp_context(
            [_oi_setup("AAPL", bias="BULLISH")],
            lake_path=minimal_lake, scan_date="2026-03-16"
        )
        ctx = result[0]["dark_pool_context"]
        assert ctx["status"] == "FOUND"

    def test_convergent_when_bullish_oi_and_bullish_dp(self, minimal_lake):
        """AAPL DP is BULLISH (net CVD = +5M) + BULLISH OI → CONVERGENT."""
        result = confluence.enrich_with_dp_context(
            [_oi_setup("AAPL", bias="BULLISH")],
            lake_path=minimal_lake, scan_date="2026-03-16"
        )
        ctx = result[0]["dark_pool_context"]
        assert ctx["dp_bias_label"] == "BULLISH"
        assert ctx["confluence_status"] == "CONVERGENT"

    def test_divergent_when_bearish_oi_and_bullish_dp(self, minimal_lake):
        """AAPL DP is BULLISH + BEARISH OI → DIVERGENT."""
        result = confluence.enrich_with_dp_context(
            [_oi_setup("AAPL", bias="BEARISH")],
            lake_path=minimal_lake, scan_date="2026-03-16"
        )
        ctx = result[0]["dark_pool_context"]
        assert ctx["confluence_status"] == "DIVERGENT"

    def test_neutral_oi_status_when_bias_neutral(self, minimal_lake):
        result = confluence.enrich_with_dp_context(
            [_oi_setup("AAPL", bias="NEUTRAL")],
            lake_path=minimal_lake, scan_date="2026-03-16"
        )
        ctx = result[0]["dark_pool_context"]
        assert ctx["confluence_status"] == "NEUTRAL_OI"

    def test_lookback_window_respected(self, minimal_lake):
        """With lookback=1, only the most recent session is included."""
        result = confluence.enrich_with_dp_context(
            [_oi_setup("AAPL", bias="BULLISH")],
            lake_path=minimal_lake, scan_date="2026-03-16",
            lookback_sessions=1,
        )
        ctx = result[0]["dark_pool_context"]
        assert ctx["sessions_found"] == 1

    def test_scan_date_inferred_from_setup(self, minimal_lake):
        """When scan_date is None, it must be inferred from setup['scan_date']."""
        setup = _oi_setup("AAPL", bias="BULLISH", scan_date="2026-03-16")
        result = confluence.enrich_with_dp_context(
            [setup], lake_path=minimal_lake, scan_date=None
        )
        ctx = result[0]["dark_pool_context"]
        assert ctx["status"] == "FOUND"

    def test_dark_pool_context_key_present_on_every_setup(self, minimal_lake):
        setups = [_oi_setup("AAPL"), _oi_setup("MSFT")]
        result = confluence.enrich_with_dp_context(
            setups, lake_path=minimal_lake, scan_date="2026-03-16"
        )
        for enriched in result:
            assert "dark_pool_context" in enriched

    def test_numeric_dp_fields_are_numbers_not_none_for_found(self, minimal_lake):
        result = confluence.enrich_with_dp_context(
            [_oi_setup("AAPL", bias="BULLISH")],
            lake_path=minimal_lake, scan_date="2026-03-16"
        )
        ctx = result[0]["dark_pool_context"]
        assert isinstance(ctx["dp_computed_net_cvd"], (int, float))
        assert isinstance(ctx["dp_whale_trades"], int)
        assert isinstance(ctx["dp_total_vol"], int)

    def test_sessions_beyond_scan_date_excluded(self, tmp_path):
        """Sessions with date > scan_date must NOT appear in the window."""
        future_rows = [
            {
                "ticker": "AAPL", "date": "2026-03-17",  # AFTER scan_date
                "DP_CVD_Intraday_t10k_50k": 0.0,
                "DP_CVD_Intraday_t50k_150k": 0.0,
                "DP_CVD_Intraday_t150k_500k": 9_000_000.0,
                "DP_CVD_Intraday_t500k_2m": 0.0,
                "DP_CVD_Intraday_t2m_5m": 0.0,
                "DP_CVD_Intraday_t5m_plus": 0.0,
                "DP_CVD_Block": 0.0,
                "DP_Block_Buy_Vol": 0, "DP_Block_Sell_Vol": 0,
                "DP_Total_Vol_Raw": 0, "DP_Whale_Trade_Count": 0,
            }
        ]
        lake_path = str(tmp_path / "lake.parquet")
        pl.DataFrame(future_rows).write_parquet(lake_path)

        result = confluence.enrich_with_dp_context(
            [_oi_setup("AAPL")], lake_path=lake_path, scan_date="2026-03-16"
        )
        ctx = result[0]["dark_pool_context"]
        # Future session must not be counted
        assert ctx["sessions_found"] == 0
        assert ctx["status"] == "NO_DATA"

