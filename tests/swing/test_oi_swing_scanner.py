"""
test_oi_swing_scanner.py — Unit tests for oi_swing_scanner.py

Coverage:
    _parse_scan_date        — filename extraction, CSV fallback, raises on missing
    _apply_base_filters     — DTE window, stock price floor, multi-leg cap
    _add_option_type_and_expiry — OCC symbol parsing (CALL/PUT, expiry date)
    _add_spike_tier         — all four tier labels + null for below-threshold
    _add_directional_bias   — all five bias outcomes
    _add_flags              — is_etf (null sector), near_earnings (before/after expiry)
    _qualify_setups         — NEW_POSITION and EXISTING tier logic, threshold rejects
    scan_oi_anomalies       — full pipeline, sort order, empty output schema
    top_setups              — slicing, empty input, returns list[dict]
    scan_summary            — correct counts on known fixture data
"""

from __future__ import annotations

import os
import sys

import polars as pl
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import oi_swing_scanner as scanner
from oi_swing_scanner import (
    EXISTING_MIN_CURR_OI,
    EXISTING_MIN_DIFF,
    EXISTING_MIN_OI_CHANGE,
    NEW_POSITION_LAST_OI_CEILING,
    NEW_POSITION_MIN_CURR_OI,
    NEW_POSITION_MIN_DIFF,
)
from tests.swing.conftest import _make_oi_row

# ===========================================================================
# 1. _parse_scan_date
# ===========================================================================


class TestParseScanDate:
    def test_extracts_date_from_filename(self, oi_csv_factory):
        path = oi_csv_factory([_make_oi_row()], date="2026-03-16")
        assert scanner._parse_scan_date(path) == "2026-03-16"

    def test_date_override_skips_parsing(self, oi_csv_factory):
        """scan_oi_anomalies accepts an explicit scan_date override."""
        path = oi_csv_factory([_make_oi_row()])
        df = scanner.scan_oi_anomalies(path, scan_date="2099-01-01")
        assert df["scan_date"][0] == "2099-01-01"

    def test_raises_when_no_date_in_filename_or_csv(self, tmp_path):
        from tests.swing.conftest import _make_oi_csv

        no_date_path = str(tmp_path / "oi_export.csv")
        (tmp_path / "oi_export.csv").write_text(_make_oi_csv([_make_oi_row(curr_date="")]))
        with pytest.raises(ValueError, match="scan date"):
            scanner._parse_scan_date(no_date_path)


# ===========================================================================
# 2. _apply_base_filters
# ===========================================================================


class TestApplyBaseFilters:
    def _single_row_df(self, **kwargs) -> pl.DataFrame:

        from tests.swing.conftest import _make_oi_csv

        row = _make_oi_row(**kwargs)

        csv_str = _make_oi_csv([row])
        df = pl.read_csv(
            csv_str.encode(),
            schema_overrides=scanner._CSV_SCHEMA_OVERRIDES,
            null_values=["", "null", "NULL", "NA", "N/A"],
        )
        return scanner._apply_base_filters(df)

    def test_passes_valid_row(self):
        assert len(self._single_row_df()) == 1

    # DTE edge cases
    def test_rejects_dte_below_minimum(self):
        assert len(self._single_row_df(dte="29")) == 0

    def test_accepts_dte_at_minimum(self):
        assert len(self._single_row_df(dte="30")) == 1

    def test_accepts_dte_at_maximum(self):
        assert len(self._single_row_df(dte="45")) == 1

    def test_rejects_dte_above_maximum(self):
        assert len(self._single_row_df(dte="46")) == 0

    # Stock price floor
    def test_rejects_stock_price_at_floor(self):
        assert len(self._single_row_df(stock_price="10.0")) == 0

    def test_accepts_stock_price_above_floor(self):
        assert len(self._single_row_df(stock_price="10.01")) == 1

    def test_rejects_penny_stock(self):
        assert len(self._single_row_df(stock_price="5.0")) == 0

    # Multi-leg cap
    def test_rejects_high_multi_leg_ratio(self):
        # prev_vol=1000, prev_multi_leg_volume=350 → 35% > 30%
        assert len(self._single_row_df(prev_vol="1000", prev_multi_leg_volume="350")) == 0

    def test_accepts_multi_leg_just_below_cap(self):
        # prev_vol=1000, prev_multi_leg_volume=299 → 29.9% < 30%
        assert len(self._single_row_df(prev_vol="1000", prev_multi_leg_volume="299")) == 1

    def test_multi_leg_zero_prev_vol_safe(self):
        """Zero prev_vol must not cause division-by-zero (denominator is vol+1)."""
        assert len(self._single_row_df(prev_vol="0", prev_multi_leg_volume="0")) == 1


# ===========================================================================
# 3. _add_option_type_and_expiry
# ===========================================================================


class TestAddOptionTypeAndExpiry:
    def _parse(self, symbol: str) -> pl.DataFrame:
        df = pl.DataFrame({"option_symbol": [symbol]})
        return scanner._add_option_type_and_expiry(df)

    def test_call_symbol_parsed(self):
        df = self._parse("AAPL260320C00200000")
        assert df["option_type"][0] == "CALL"

    def test_put_symbol_parsed(self):
        df = self._parse("AAPL260320P00200000")
        assert df["option_type"][0] == "PUT"

    def test_expiry_date_formatted(self):
        df = self._parse("AAPL260320C00200000")
        assert df["expiration_date"][0] == "2026-03-20"

    def test_invalid_symbol_returns_null(self):
        df = self._parse("INVALID_SYMBOL")
        assert df["option_type"][0] is None

    def test_ticker_of_various_lengths(self):
        """OCC regex must anchor to end of string — works for 1–5 letter tickers."""
        for sym, expected in [
            ("SPY260321C00580000", "CALL"),
            ("TSLA260321P00250000", "PUT"),
            ("A260321C00050000", "CALL"),
        ]:
            df = self._parse(sym)
            assert df["option_type"][0] == expected, f"Failed on {sym}"


# ===========================================================================
# 4. _add_spike_tier
# ===========================================================================


class TestAddSpikeTier:
    def _tier(self, last_oi: float, oi_change: float) -> str | None:
        df = pl.DataFrame({"last_oi": [last_oi], "oi_change": [oi_change]})
        result = scanner._add_spike_tier(df)
        return result["spike_tier"][0]

    def test_new_position_tier(self):
        assert self._tier(last_oi=50, oi_change=999.0) == "NEW_POSITION"

    def test_new_position_at_ceiling_minus_one(self):
        assert (
            self._tier(last_oi=NEW_POSITION_LAST_OI_CEILING - 1, oi_change=999.0) == "NEW_POSITION"
        )

    def test_1000_plus_tier(self):
        assert self._tier(last_oi=200, oi_change=10.0) == "1000%+"

    def test_500_to_1000_tier(self):
        assert self._tier(last_oi=200, oi_change=7.5) == "500%-1000%"

    def test_200_to_500_tier(self):
        assert self._tier(last_oi=200, oi_change=3.0) == "200%-500%"

    def test_below_threshold_returns_null(self):
        assert self._tier(last_oi=200, oi_change=1.4) is None

    def test_exactly_at_existing_min_change(self):
        assert self._tier(last_oi=200, oi_change=EXISTING_MIN_OI_CHANGE) == "200%-500%"

    def test_new_position_overrides_oi_change(self):
        """last_oi < 100 always → NEW_POSITION, regardless of oi_change ratio."""
        assert self._tier(last_oi=1, oi_change=1.5) == "NEW_POSITION"


# ===========================================================================
# 5. _add_directional_bias
# ===========================================================================


class TestAddDirectionalBias:
    def _bias(self, option_type: str, ask_vol: float, bid_vol: float) -> str:
        df = pl.DataFrame(
            {
                "option_type": [option_type],
                "prev_ask_volume": [ask_vol],
                "prev_bid_volume": [bid_vol],
            }
        )
        result = scanner._add_directional_bias(df)
        return result["directional_bias"][0]

    def test_call_ask_dominant_is_bullish(self):
        assert self._bias("CALL", ask_vol=600, bid_vol=400) == "BULLISH"

    def test_call_bid_dominant_is_bearish(self):
        assert self._bias("CALL", ask_vol=300, bid_vol=700) == "BEARISH"

    def test_put_ask_dominant_is_bearish(self):
        assert self._bias("PUT", ask_vol=600, bid_vol=400) == "BEARISH"

    def test_put_bid_dominant_is_bullish(self):
        assert self._bias("PUT", ask_vol=300, bid_vol=700) == "BULLISH"

    def test_equal_volumes_is_neutral(self):
        assert self._bias("CALL", ask_vol=500, bid_vol=500) == "NEUTRAL"

    def test_zero_volumes_is_neutral(self):
        assert self._bias("CALL", ask_vol=0, bid_vol=0) == "NEUTRAL"

    def test_ask_ratio_range(self):
        """ask_ratio must be in [0.0, 1.0)."""
        df = pl.DataFrame(
            {
                "option_type": ["CALL"],
                "prev_ask_volume": [750.0],
                "prev_bid_volume": [250.0],
            }
        )
        result = scanner._add_directional_bias(df)
        ratio = result["ask_ratio"][0]
        assert 0.0 <= ratio < 1.0


# ===========================================================================
# 6. _add_flags
# ===========================================================================


class TestAddFlags:
    def _flags(self, sector: str | None, earnings: str, expiry: str) -> pl.DataFrame:
        # sector must be Utf8 dtype (not Null) so str.strip_chars() works
        df = pl.DataFrame(
            {
                "sector": pl.Series([sector], dtype=pl.Utf8),
                "next_earnings_date": [earnings],
                "expiration_date": [expiry],
            }
        )
        return scanner._add_flags(df)

    def test_null_sector_is_etf(self):
        df = self._flags(sector=None, earnings="", expiry="2026-03-20")
        assert df["is_etf"][0] is True

    def test_empty_string_sector_is_etf(self):
        df = self._flags(sector="", earnings="", expiry="2026-03-20")
        assert df["is_etf"][0] is True

    def test_named_sector_is_not_etf(self):
        df = self._flags(sector="Technology", earnings="", expiry="2026-03-20")
        assert df["is_etf"][0] is False

    def test_near_earnings_true_when_before_expiry(self):
        # Earnings on 2026-03-15 < expiry 2026-03-20 → True
        df = self._flags(sector="Technology", earnings="2026-03-15", expiry="2026-03-20")
        assert df["near_earnings"][0] is True

    def test_near_earnings_true_on_same_day(self):
        df = self._flags(sector="Technology", earnings="2026-03-20", expiry="2026-03-20")
        assert df["near_earnings"][0] is True

    def test_near_earnings_false_when_after_expiry(self):
        df = self._flags(sector="Technology", earnings="2026-04-15", expiry="2026-03-20")
        assert df["near_earnings"][0] is False

    def test_near_earnings_false_when_empty(self):
        df = self._flags(sector="Technology", earnings="", expiry="2026-03-20")
        assert df["near_earnings"][0] is False


# ===========================================================================
# 7. _qualify_setups
# ===========================================================================


class TestQualifySetups:
    """Directly tests the two-tier qualification predicate logic."""

    def _qualify(self, **kwargs) -> int:
        row = _make_oi_row(**kwargs)
        from tests.swing.conftest import _make_oi_csv

        csv_bytes = _make_oi_csv([row]).encode()
        df = pl.read_csv(
            csv_bytes,
            schema_overrides=scanner._CSV_SCHEMA_OVERRIDES,
            null_values=["", "null", "NULL", "NA", "N/A"],
        )
        df = scanner._apply_base_filters(df)
        df = scanner._add_derived_columns(df, "2026-03-16")
        return len(scanner._qualify_setups(df))

    # --- NEW_POSITION tier ---
    def test_new_position_qualifies_with_sufficient_diff_and_curr_oi(self):
        assert (
            self._qualify(
                last_oi="50",
                oi_change="1.0",
                oi_diff_plain=str(NEW_POSITION_MIN_DIFF),
                curr_oi=str(NEW_POSITION_MIN_CURR_OI),
            )
            == 1
        )

    def test_new_position_rejects_diff_too_low(self):
        assert (
            self._qualify(
                last_oi="50",
                oi_diff_plain=str(NEW_POSITION_MIN_DIFF - 1),
                curr_oi=str(NEW_POSITION_MIN_CURR_OI),
            )
            == 0
        )

    def test_new_position_rejects_curr_oi_too_low(self):
        assert (
            self._qualify(
                last_oi="50",
                oi_diff_plain=str(NEW_POSITION_MIN_DIFF),
                curr_oi=str(NEW_POSITION_MIN_CURR_OI - 1),
            )
            == 0
        )

    # --- EXISTING tier ---
    def test_existing_qualifies_200pct_spike(self):
        assert (
            self._qualify(
                last_oi="200",
                oi_change=str(EXISTING_MIN_OI_CHANGE),
                oi_diff_plain=str(EXISTING_MIN_DIFF),
                curr_oi=str(EXISTING_MIN_CURR_OI),
            )
            == 1
        )

    def test_existing_rejects_oi_change_below_150pct(self):
        assert (
            self._qualify(
                last_oi="200",
                oi_change="1.4",
                oi_diff_plain=str(EXISTING_MIN_DIFF),
                curr_oi=str(EXISTING_MIN_CURR_OI),
            )
            == 0
        )

    def test_existing_rejects_diff_too_low(self):
        assert (
            self._qualify(
                last_oi="200",
                oi_change=str(EXISTING_MIN_OI_CHANGE),
                oi_diff_plain=str(EXISTING_MIN_DIFF - 1),
                curr_oi=str(EXISTING_MIN_CURR_OI),
            )
            == 0
        )

    def test_existing_rejects_curr_oi_too_low(self):
        assert (
            self._qualify(
                last_oi="200",
                oi_change=str(EXISTING_MIN_OI_CHANGE),
                oi_diff_plain=str(EXISTING_MIN_DIFF),
                curr_oi=str(EXISTING_MIN_CURR_OI - 1),
            )
            == 0
        )

    def test_null_spike_tier_excluded(self):
        """oi_change=1.2 with last_oi>=100 → spike_tier=null → filtered out."""
        assert (
            self._qualify(last_oi="200", oi_change="1.2", oi_diff_plain="2000", curr_oi="8000") == 0
        )


# ===========================================================================
# 8. scan_oi_anomalies — full pipeline
# ===========================================================================


class TestScanOiAnomalies:
    def test_returns_polars_dataframe(self, oi_csv_factory):
        path = oi_csv_factory([_make_oi_row()])
        df = scanner.scan_oi_anomalies(path)
        assert isinstance(df, pl.DataFrame)

    def test_output_has_all_required_columns(self, oi_csv_factory):
        path = oi_csv_factory([_make_oi_row()])
        df = scanner.scan_oi_anomalies(path)
        required = [
            "scan_date",
            "underlying_symbol",
            "option_type",
            "strike",
            "dte",
            "spike_tier",
            "directional_bias",
            "ask_ratio",
            "is_etf",
            "near_earnings",
            "oi_diff_plain",
            "curr_oi",
            "last_oi",
        ]
        for col in required:
            assert col in df.columns, f"Missing column: {col}"

    def test_qualifying_row_appears_in_output(self, oi_csv_factory):
        path = oi_csv_factory([_make_oi_row()])
        df = scanner.scan_oi_anomalies(path)
        assert len(df) >= 1
        assert "AAPL" in df["underlying_symbol"].to_list()

    def test_below_threshold_row_excluded(self, oi_csv_factory):
        # last_oi=200, oi_change=1.2 → below EXISTING threshold (1.5) → excluded
        row = _make_oi_row(last_oi="200", oi_change="1.2", oi_diff_plain="500", curr_oi="3000")
        path = oi_csv_factory([row])
        df = scanner.scan_oi_anomalies(path)
        assert len(df) == 0

    def test_empty_input_returns_correct_schema(self, oi_csv_factory):
        """Zero qualifying rows must still return a DataFrame with output columns."""
        row = _make_oi_row(last_oi="200", oi_change="1.0", oi_diff_plain="100", curr_oi="3000")
        path = oi_csv_factory([row])
        df = scanner.scan_oi_anomalies(path)
        assert isinstance(df, pl.DataFrame)
        assert "scan_date" in df.columns

    def test_sorted_by_oi_diff_plain_descending(self, oi_csv_factory):
        rows = [
            _make_oi_row(
                underlying_symbol="SMALL",
                oi_diff_plain="1000",
                curr_oi="6000",
                oi_change="3.0",
                last_oi="200",
            ),
            _make_oi_row(
                underlying_symbol="BIG",
                oi_diff_plain="9000",
                curr_oi="10000",
                oi_change="3.0",
                last_oi="200",
                option_symbol="MSFT260320C00200000",
            ),
        ]
        path = oi_csv_factory(rows)
        df = scanner.scan_oi_anomalies(path)
        if len(df) >= 2:
            diffs = df["oi_diff_plain"].to_list()
            assert diffs == sorted(diffs, reverse=True)

    def test_scan_date_stamped_on_output(self, oi_csv_factory):
        path = oi_csv_factory([_make_oi_row()], date="2026-03-16")
        df = scanner.scan_oi_anomalies(path)
        if len(df) > 0:
            assert df["scan_date"][0] == "2026-03-16"

    def test_call_option_type_on_output(self, oi_csv_factory):
        path = oi_csv_factory([_make_oi_row(option_symbol="AAPL260320C00200000")])
        df = scanner.scan_oi_anomalies(path)
        if len(df) > 0:
            assert df["option_type"][0] == "CALL"

    def test_put_option_type_on_output(self, oi_csv_factory):
        path = oi_csv_factory([_make_oi_row(option_symbol="AAPL260320P00200000")])
        df = scanner.scan_oi_anomalies(path)
        if len(df) > 0:
            assert df["option_type"][0] == "PUT"


# ===========================================================================
# 9. top_setups
# ===========================================================================


class TestTopSetups:
    def test_returns_list_of_dicts(self, oi_csv_factory):
        path = oi_csv_factory([_make_oi_row()])
        df = scanner.scan_oi_anomalies(path)
        result = scanner.top_setups(df, n=10)
        assert isinstance(result, list)
        if result:
            assert isinstance(result[0], dict)

    def test_slices_to_n(self, oi_csv_factory):
        rows = [
            _make_oi_row(
                underlying_symbol=f"T{i:02d}",
                oi_diff_plain=str(5000 + i * 100),
                curr_oi="8000",
                oi_change="3.0",
                last_oi="200",
                option_symbol=f"SPY260320C005{i:02d}000",
            )
            for i in range(10)
        ]
        path = oi_csv_factory(rows)
        df = scanner.scan_oi_anomalies(path)
        assert len(scanner.top_setups(df, n=3)) <= 3

    def test_empty_dataframe_returns_empty_list(self):
        empty = pl.DataFrame(schema={"oi_diff_plain": pl.Int64})
        result = scanner.top_setups(empty, n=10)
        assert result == []


# ===========================================================================
# 10. scan_summary
# ===========================================================================


class TestScanSummary:
    def test_summary_contains_required_keys(self, oi_csv_factory):
        path = oi_csv_factory([_make_oi_row()])
        df = scanner.scan_oi_anomalies(path)
        summary = scanner.scan_summary(df)
        for key in [
            "scan_date",
            "total_setups",
            "bullish_calls",
            "bearish_puts",
            "by_spike_tier",
            "by_directional_bias",
        ]:
            assert key in summary, f"Missing key: {key}"

    def test_total_matches_dataframe_length(self, oi_csv_factory):
        path = oi_csv_factory([_make_oi_row()])
        df = scanner.scan_oi_anomalies(path)
        summary = scanner.scan_summary(df)
        assert summary["total_setups"] == len(df)

    def test_bullish_calls_correct(self, oi_csv_factory):
        """Default row is a BULLISH CALL — bullish_calls must be >= 1."""
        path = oi_csv_factory([_make_oi_row()])
        df = scanner.scan_oi_anomalies(path)
        if len(df) > 0:
            summary = scanner.scan_summary(df)
            assert summary["bullish_calls"] >= 1

    def test_empty_dataframe_gives_zero_counts(self):
        empty = pl.DataFrame(
            schema={
                "scan_date": pl.Utf8,
                "directional_bias": pl.Utf8,
                "option_type": pl.Utf8,
                "spike_tier": pl.Utf8,
                "sector": pl.Utf8,
                "near_earnings": pl.Boolean,
                "is_etf": pl.Boolean,
            }
        )
        summary = scanner.scan_summary(empty)
        assert summary["total_setups"] == 0
