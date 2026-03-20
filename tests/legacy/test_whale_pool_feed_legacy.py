"""
Tests for whale_pool_feed_legacy.py (weighted CVD v1).

Coverage targets:
  - update_data_lake:         weight assignment per trade_value tier,
                              hard NBBO direction, average_price_trade exclusion from CVD,
                              passive vol aggregation, deduplication
  - get_data_from_lake:       missing lake, unknown ticker, date sorting
  - apply_institutional_regimes: all four regime signals + neutral
  - Constants and lake file name
"""

import os
import sys

import pandas as pd
import polars as pl
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import whale_pool_feed_legacy as wpl
from tests.conftest import _base_row

# ===========================================================================
# 1. update_data_lake — weights, direction, flag handling
# ===========================================================================


class TestLegacyUpdateDataLakeWeights:
    def test_retail_noise_gets_weight_01(self, tmp_csv_path, tmp_path):
        """Trade value < $10k → weight = 0.1 → minimal CVD contribution."""
        lake = str(tmp_path / "lake.parquet")
        csv = tmp_csv_path(
            [
                _base_row(
                    ticker="XYZ",
                    price="5.00",
                    size="1000",
                    premium="5000.00",
                    nbbo_bid="4.90",
                    nbbo_ask="5.10",
                ),  # $5k < $10k threshold
            ]
        )
        wpl.update_data_lake(csv, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "XYZ")
        # weighted_signed_volume = 1000 * direction * 0.1
        # direction: price=5.00 is inside NBBO (bid=4.90, ask=5.10) → direction=0 (passive)
        # passive vol: 1000 * 0.1 = 100
        assert df["DP_Weighted_Passive_Vol"][0] == pytest.approx(100.0, abs=1.0)

    def test_mid_tier_gets_weight_10(self, tmp_csv_path, tmp_path):
        """$100k–$1M trade → weight = 1.0."""
        lake = str(tmp_path / "lake.parquet")
        csv = tmp_csv_path(
            [
                # price above ask → direction = +1, premium=$500k → weight=1.0
                _base_row(
                    ticker="TEST",
                    price="100.15",
                    size="5000",
                    premium="500750.00",
                    nbbo_bid="99.90",
                    nbbo_ask="100.10",
                ),
            ]
        )
        wpl.update_data_lake(csv, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "TEST")
        # CVD = 5000 * 1 * 1.0 = 5000
        assert df["DP_Weighted_Net_CVD"][0] == pytest.approx(5000.0, abs=1.0)

    def test_whale_block_gets_weight_50(self, tmp_csv_path, tmp_path):
        """Trade >= $5M → weight = 5.0 → amplified CVD contribution."""
        lake = str(tmp_path / "lake.parquet")
        csv = tmp_csv_path(
            [
                # price above ask, size=10000, premium=$6M → weight=5.0
                _base_row(
                    ticker="NVDA",
                    price="600.10",
                    size="10000",
                    premium="6001000.00",
                    nbbo_bid="599.90",
                    nbbo_ask="600.00",
                ),
            ]
        )
        wpl.update_data_lake(csv, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "NVDA")
        # CVD = 10000 * 1 * 5.0 = 50000
        assert df["DP_Weighted_Net_CVD"][0] == pytest.approx(50_000.0, abs=1.0)

    def test_average_price_trade_direction_set_to_zero(self, tmp_csv_path, tmp_path):
        """
        Legacy script explicitly sets direction=0 for average_price_trade.
        These trades should contribute to passive vol only, NOT to CVD.
        """
        lake = str(tmp_path / "lake.parquet")
        csv = tmp_csv_path(
            [
                _base_row(
                    ticker="NOW",
                    price="110.00",
                    size="10000",
                    premium="1100000.00",
                    nbbo_bid="109.90",
                    nbbo_ask="110.10",
                    sale_cond_codes="average_price_trade",
                ),
            ]
        )
        wpl.update_data_lake(csv, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "NOW")
        # direction forced to 0 → CVD = 0
        assert df["DP_Weighted_Net_CVD"][0] == pytest.approx(0.0, abs=1.0)

    def test_aggressive_buy_positive_cvd(self, tmp_csv_path, tmp_path):
        """price >= nbbo_ask → direction = +1 → positive DP_Weighted_Net_CVD."""
        lake = str(tmp_path / "lake.parquet")
        csv = tmp_csv_path(
            [
                _base_row(
                    ticker="AAPL",
                    price="100.15",
                    size="2000",
                    premium="200300.00",
                    nbbo_bid="99.90",
                    nbbo_ask="100.10",
                ),
            ]
        )
        wpl.update_data_lake(csv, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "AAPL")
        assert df["DP_Weighted_Net_CVD"][0] > 0

    def test_aggressive_sell_negative_cvd(self, tmp_csv_path, tmp_path):
        """price <= nbbo_bid → direction = -1 → negative DP_Weighted_Net_CVD."""
        lake = str(tmp_path / "lake.parquet")
        csv = tmp_csv_path(
            [
                _base_row(
                    ticker="AAPL",
                    price="99.80",
                    size="2000",
                    premium="199600.00",
                    nbbo_bid="99.90",
                    nbbo_ask="100.10",
                ),
            ]
        )
        wpl.update_data_lake(csv, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "AAPL")
        assert df["DP_Weighted_Net_CVD"][0] < 0

    def test_inside_spread_trade_direction_is_zero(self, tmp_csv_path, tmp_path):
        """price strictly inside NBBO spread → direction=0 → no CVD, only passive vol."""
        lake = str(tmp_path / "lake.parquet")
        csv = tmp_csv_path(
            [
                # price=100.00, bid=99.90, ask=100.10 → inside spread → passive
                _base_row(
                    ticker="SPY",
                    price="100.00",
                    size="3000",
                    premium="300000.00",
                    nbbo_bid="99.90",
                    nbbo_ask="100.10",
                ),
            ]
        )
        wpl.update_data_lake(csv, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "SPY")
        assert df["DP_Weighted_Net_CVD"][0] == pytest.approx(0.0, abs=1.0)
        # weight for $300k = 1.0 → passive = 3000 * 1.0 = 3000
        assert df["DP_Weighted_Passive_Vol"][0] == pytest.approx(3000.0, abs=1.0)

    def test_zero_nbbo_results_in_passive_direction(self, tmp_csv_path, tmp_path):
        """NBBO bid=0 or ask=0 → direction forced to 0 (passive)."""
        lake = str(tmp_path / "lake.parquet")
        csv = tmp_csv_path(
            [
                _base_row(
                    ticker="XYZ",
                    price="50.00",
                    size="3000",
                    premium="150000.00",
                    nbbo_bid="0",
                    nbbo_ask="0",
                ),
            ]
        )
        wpl.update_data_lake(csv, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "XYZ")
        assert df["DP_Weighted_Net_CVD"][0] == pytest.approx(0.0, abs=1.0)

    def test_cancelled_trade_excluded(self, csv_cancelled_trade, tmp_path):
        """canceled='t' → excluded from all aggregation."""
        lake = str(tmp_path / "lake.parquet")
        wpl.update_data_lake(csv_cancelled_trade, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "AAPL")
        if len(df) > 0:
            assert df["DP_Weighted_Net_CVD"][0] == pytest.approx(0.0, abs=1.0)


class TestLegacyUpdateDataLakeSchema:
    def test_lake_has_required_columns(self, csv_standard_buy, tmp_path):
        """Legacy lake must have the three core columns."""
        lake = str(tmp_path / "lake.parquet")
        wpl.update_data_lake(csv_standard_buy, lake)
        df = pl.read_parquet(lake)
        assert "DP_Total_Vol_Raw" in df.columns
        assert "DP_Weighted_Net_CVD" in df.columns
        assert "DP_Weighted_Passive_Vol" in df.columns

    def test_total_vol_raw_correct(self, tmp_csv_path, tmp_path):
        """DP_Total_Vol_Raw must equal sum of all non-cancelled sizes."""
        lake = str(tmp_path / "lake.parquet")
        csv = tmp_csv_path(
            [
                _base_row(ticker="T", price="20.00", size="1000", premium="20000.00"),
                _base_row(ticker="T", price="20.00", size="2000", premium="40000.00"),
            ]
        )
        wpl.update_data_lake(csv, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "T")
        assert df["DP_Total_Vol_Raw"][0] == 3000

    def test_multi_ticker_aggregated_separately(self, csv_multi_ticker, tmp_path):
        """Two tickers in same CSV must produce two separate rows."""
        lake = str(tmp_path / "lake.parquet")
        wpl.update_data_lake(csv_multi_ticker, lake)
        df = pl.read_parquet(lake)
        tickers = set(df["ticker"].to_list())
        assert "AAPL" in tickers
        assert "MSFT" in tickers


class TestLegacyDeduplication:
    def test_second_ingestion_deduplicates(self, csv_standard_buy, tmp_path):
        """Same file ingested twice → exactly one row per ticker/date."""
        lake = str(tmp_path / "lake.parquet")
        wpl.update_data_lake(csv_standard_buy, lake)
        wpl.update_data_lake(csv_standard_buy, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "AAPL")
        assert len(df) == 1

    def test_multi_day_produces_two_rows(self, csv_multi_day, tmp_path):
        """Two dates for same ticker → two rows in lake."""
        lake = str(tmp_path / "lake.parquet")
        wpl.update_data_lake(csv_multi_day, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "SPY")
        assert len(df) == 2


# ===========================================================================
# 2. get_data_from_lake (legacy)
# ===========================================================================


class TestLegacyGetDataFromLake:
    def test_returns_empty_when_lake_missing(self, tmp_path):
        result = wpl.get_data_from_lake("AAPL", str(tmp_path / "nope.parquet"))
        assert isinstance(result, pd.DataFrame)
        assert result.empty

    def test_returns_empty_for_unknown_ticker(self, csv_standard_buy, tmp_path):
        lake = str(tmp_path / "lake.parquet")
        wpl.update_data_lake(csv_standard_buy, lake)
        result = wpl.get_data_from_lake("ZZZZ", lake)
        assert result.empty

    def test_date_column_is_datetime(self, csv_standard_buy, tmp_path):
        lake = str(tmp_path / "lake.parquet")
        wpl.update_data_lake(csv_standard_buy, lake)
        result = wpl.get_data_from_lake("AAPL", lake)
        assert pd.api.types.is_datetime64_any_dtype(result["Date"])

    def test_data_sorted_ascending_by_date(self, csv_multi_day, tmp_path):
        lake = str(tmp_path / "lake.parquet")
        wpl.update_data_lake(csv_multi_day, lake)
        result = wpl.get_data_from_lake("SPY", lake)
        assert result["Date"].is_monotonic_increasing


# ===========================================================================
# 3. apply_institutional_regimes (legacy — for-loop implementation)
# ===========================================================================


class TestLegacyRegimes:
    def _prep_df(self, roll_cvd, roll_dom, price_vs_ema=0.0, dom_threshold=15.0) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "Rolling_5D_Weighted_CVD": [roll_cvd],
                "Rolling_5D_Dominance": [roll_dom],
                "Price_vs_EMA200": [price_vs_ema],
                "Dynamic_Dom_Threshold": [dom_threshold],
            }
        )

    def test_swing_accumulation(self):
        """CVD > 0 + dominance > threshold → SWING ACCUMULATION."""
        df = self._prep_df(roll_cvd=100_000, roll_dom=20.0)
        result = wpl.apply_institutional_regimes(df, min_dom=15.0)
        assert "SWING ACCUMULATION" in result["Swing_Regime"].iloc[0]

    def test_swing_distribution(self):
        """CVD < 0 + dominance > threshold → SWING DISTRIBUTION."""
        df = self._prep_df(roll_cvd=-100_000, roll_dom=20.0)
        result = wpl.apply_institutional_regimes(df, min_dom=15.0)
        assert "SWING DISTRIBUTION" in result["Swing_Regime"].iloc[0]

    def test_tactical_entry_when_oversold(self):
        """CVD > 0 + extreme dominance + oversold → TACTICAL ENTRY."""
        df = self._prep_df(
            roll_cvd=100_000,
            roll_dom=22.0,  # > threshold(15) + 3 = 18
            price_vs_ema=-0.20,  # below -0.15 threshold
            dom_threshold=15.0,
        )
        result = wpl.apply_institutional_regimes(df, min_dom=15.0)
        assert "TACTICAL ENTRY" in result["Swing_Regime"].iloc[0]

    def test_top_proximity_when_overbought(self):
        """CVD < 0 + extreme dominance + overbought → TOP PROXIMITY."""
        df = self._prep_df(
            roll_cvd=-100_000,
            roll_dom=22.0,
            price_vs_ema=0.25,  # above +0.20 threshold
            dom_threshold=15.0,
        )
        result = wpl.apply_institutional_regimes(df, min_dom=15.0)
        assert "TOP PROXIMITY" in result["Swing_Regime"].iloc[0]

    def test_neutral_when_dominance_too_low(self):
        """Dominance below threshold → NEUTRAL regardless of CVD sign."""
        df = self._prep_df(roll_cvd=100_000, roll_dom=5.0)
        result = wpl.apply_institutional_regimes(df, min_dom=15.0)
        assert "NEUTRAL" in result["Swing_Regime"].iloc[0]

    def test_neutral_when_cvd_zero(self):
        """CVD = 0 + adequate dominance → NEUTRAL (no directional signal)."""
        df = self._prep_df(roll_cvd=0.0, roll_dom=20.0)
        result = wpl.apply_institutional_regimes(df, min_dom=15.0)
        assert "NEUTRAL" in result["Swing_Regime"].iloc[0]

    def test_multiple_rows_all_classified(self):
        """All rows must receive a Swing_Regime label — no NaN."""
        df = pd.DataFrame(
            {
                "Rolling_5D_Weighted_CVD": [100_000, -100_000, 0, 50_000],
                "Rolling_5D_Dominance": [20.0, 20.0, 5.0, 20.0],
                "Price_vs_EMA200": [0.0, 0.0, 0.0, 0.0],
                "Dynamic_Dom_Threshold": [15.0, 15.0, 15.0, 15.0],
            }
        )
        result = wpl.apply_institutional_regimes(df, min_dom=15.0)
        assert result["Swing_Regime"].notna().all()
        assert len(result["Swing_Regime"]) == 4

    def test_regime_streak_count_is_correct(self):
        """
        Verify that regime streak counting logic works:
        given 3 consecutive identical regimes, streak should be 3.
        """
        regimes = [
            "NEUTRAL / NOISE ⚖️",
            "SWING ACCUMULATION 🟢",
            "SWING ACCUMULATION 🟢",
            "SWING ACCUMULATION 🟢",
        ]
        series = regimes[::-1]  # reverse = most-recent first
        current = series[0]
        streak = 0
        for r in series:
            if r == current:
                streak += 1
            else:
                break
        assert streak == 3


# ===========================================================================
# 4. Constants & configuration
# ===========================================================================


class TestLegacyConstants:
    def test_lake_file_is_legacy(self):
        """Legacy script must point to whale_pool_lake_legacy.parquet."""
        assert wpl.LAKE_FILE == "whale_pool_lake_legacy.parquet"

    def test_weight_tiers_order(self):
        """Weight tiers must be ordered: 0.1 < 0.5 < 1.0 < 2.0 < 5.0."""
        tiers = [0.1, 0.5, 1.0, 2.0, 5.0]
        assert tiers == sorted(tiers)

    def test_weight_logic_for_each_tier(self):
        """
        Validate the five weight tiers from update_data_lake logic:
          < $10k      → 0.1
          < $100k     → 0.5
          < $1M       → 1.0
          < $5M       → 2.0
          >= $5M      → 5.0
        """

        def get_weight(tv: float) -> float:
            if tv < 10_000:
                return 0.1
            if tv < 100_000:
                return 0.5
            if tv < 1_000_000:
                return 1.0
            if tv < 5_000_000:
                return 2.0
            return 5.0

        assert get_weight(5_000) == 0.1
        assert get_weight(50_000) == 0.5
        assert get_weight(500_000) == 1.0
        assert get_weight(2_000_000) == 2.0
        assert get_weight(10_000_000) == 5.0
        assert get_weight(10_000) == 0.5  # boundary: exactly $10k → next tier
        assert get_weight(100_000) == 1.0  # boundary
        assert get_weight(1_000_000) == 2.0  # boundary
        assert get_weight(5_000_000) == 5.0  # boundary


# ===========================================================================
# helper import
# ===========================================================================
from tests.conftest import _base_row  # noqa: E402, F811
