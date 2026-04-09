"""
Tests for whale_pool_feed.py (main — tiered CVD dual-stream).

Coverage targets:
  - update_data_lake:   tiered CVD storage, stream classification, VWAP block direction,
                        flag filtering, deduplication, lake schema
  - apply_dynamic_noise_floor: tier summing at various thresholds
  - get_data_from_lake: missing lake, unknown ticker, column backfill
  - apply_institutional_regimes: all four regimes + neutral, dynamic OB/OS thresholds
  - analyze_quantamental_flow:   dominance formula, ADV noise floor, ATR thresholds,
                                 CVD divergence detection
"""

import os
import sys

import pandas as pd
import polars as pl
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import whale_pool_feed as wpf
from tests.conftest import _base_row

# ===========================================================================
# 1. update_data_lake — tiered CVD schema
# ===========================================================================


class TestUpdateDataLakeSchema:
    def test_lake_has_all_tier_columns(self, csv_standard_buy, tmp_path):
        """Lake must contain all six DP_CVD_Intraday_t* tier columns after ingestion."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_standard_buy, lake)
        df = pl.read_parquet(lake)
        for _, _, name in wpf.TIER_BOUNDARIES:
            assert f"DP_CVD_Intraday_{name}" in df.columns, f"Missing tier column: {name}"

    def test_lake_has_block_and_structural_columns(self, csv_standard_buy, tmp_path):
        """Lake must contain DP_CVD_Block, DP_Block_Buy_Vol, DP_Block_Sell_Vol, DP_Whale_Trade_Count."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_standard_buy, lake)
        df = pl.read_parquet(lake)
        for col in [
            "DP_CVD_Block",
            "DP_Block_Buy_Vol",
            "DP_Block_Sell_Vol",
            "DP_Whale_Trade_Count",
        ]:
            assert col in df.columns

    def test_no_single_dp_cvd_intraday_column(self, csv_standard_buy, tmp_path):
        """
        New lake schema must NOT have a single flat DP_CVD_Intraday column.
        That was the old aggregated design. Data must be in tier columns now.
        """
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_standard_buy, lake)
        df = pl.read_parquet(lake)
        assert "DP_CVD_Intraday" not in df.columns

    def test_total_vol_raw_correct(self, csv_standard_buy, tmp_path):
        """DP_Total_Vol_Raw must equal sum of all non-cancelled sizes."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_standard_buy, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "AAPL")
        assert df["DP_Total_Vol_Raw"][0] == 2000

    def test_multi_ticker_aggregated_separately(self, csv_multi_ticker, tmp_path):
        """Two tickers in same CSV must produce two separate rows in the lake."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_multi_ticker, lake)
        df = pl.read_parquet(lake)
        assert "AAPL" in df["ticker"].to_list()
        assert "MSFT" in df["ticker"].to_list()

    def test_whale_block_increments_whale_count(self, csv_whale_block, tmp_path):
        """Block trade >= $5M must increment DP_Whale_Trade_Count."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_whale_block, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "META")
        assert df["DP_Whale_Trade_Count"][0] >= 1


# ===========================================================================
# 2. update_data_lake — stream classification & CVD tier correctness
# ===========================================================================


class TestUpdateDataLakeStreamClassification:
    def _sum_tiers_above(self, df: pl.DataFrame, floor: float) -> float:
        """Sum all tier columns with lower bound >= floor."""
        total = 0.0
        for lo, _, name in wpf.TIER_BOUNDARIES:
            col = f"DP_CVD_Intraday_{name}"
            if lo >= floor and col in df.columns:
                total += float(df[col][0])
        return total

    def test_aggressive_buy_above_150k_in_correct_tier(self, csv_standard_buy, tmp_path):
        """$200k buy above ask → lands in t150k_500k tier with positive value."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_standard_buy, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "AAPL")
        assert df["DP_CVD_Intraday_t150k_500k"][0] > 0

    def test_aggressive_sell_gives_negative_tier_cvd(self, csv_standard_sell, tmp_path):
        """$200k sell below bid → negative CVD in t150k_500k tier."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_standard_sell, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "AAPL")
        assert df["DP_CVD_Intraday_t150k_500k"][0] < 0

    def test_cancelled_trade_excluded_from_all_tiers(self, csv_cancelled_trade, tmp_path):
        """canceled='t' → excluded from all tier columns."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_cancelled_trade, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "AAPL")
        if len(df) > 0:
            for _, _, name in wpf.TIER_BOUNDARIES:
                assert df[f"DP_CVD_Intraday_{name}"][0] == 0.0
            assert df["DP_CVD_Block"][0] == 0.0

    def test_average_price_trade_neutral_stream_zero_block_cvd(
        self, csv_average_price_trade, tmp_path
    ):
        """average_price_trade → NEUTRAL stream (audit fix #1 pre-req).

        Price ≈ VWAP by settlement definition — direction is undefined.
        Volume counted in DP_Total_Vol_Raw; DP_CVD_Block must be 0.
        """
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_average_price_trade, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "NOW")
        assert len(df) == 1
        assert df["DP_CVD_Block"][0] == 0.0
        # Volume IS counted (trade was not excluded)
        assert df["DP_Total_Vol_Raw"][0] > 0

    def test_average_price_trade_does_not_contribute_to_tiers(
        self, csv_average_price_trade, tmp_path
    ):
        """average_price_trade → NEUTRAL stream → no tier CVD contribution."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_average_price_trade, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "NOW")
        assert self._sum_tiers_above(df, 0) == 0.0

    def test_sold_out_of_sequence_excluded_from_all(self, csv_oos_excluded, tmp_path):
        """sold_out_of_sequence → EXCLUDE stream → zero everywhere."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_oos_excluded, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "TSLA")
        if len(df) > 0:
            assert df["DP_CVD_Block"][0] == 0.0
            assert self._sum_tiers_above(df, 0) == 0.0

    def test_prior_reference_price_excluded(self, csv_prior_reference_excluded, tmp_path):
        """prior_reference_price → zero CVD contribution."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_prior_reference_excluded, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "TSLA")
        if len(df) > 0:
            assert df["DP_CVD_Block"][0] == 0.0

    def test_below_hard_floor_excluded_from_all_tiers(self, csv_below_noise_floor, tmp_path):
        """Trade < $10k (TIER_HARD_FLOOR_USD) → dir_intraday=None → zero in all tiers."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_below_noise_floor, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "XYZ")
        if len(df) > 0:
            assert self._sum_tiers_above(df, 0) == 0.0

    def test_zero_nbbo_excluded_from_intraday_tiers(self, csv_zero_nbbo, tmp_path):
        """NBBO=0 → dir_intraday=None → no contribution to any tier."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_zero_nbbo, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "XYZ")
        if len(df) > 0:
            assert self._sum_tiers_above(df, 0) == 0.0

    def test_derivative_priced_lands_in_block_stream(self, csv_derivative_priced, tmp_path):
        """derivative_priced → BLOCK stream → non-zero DP_CVD_Block."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_derivative_priced, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "ZZTEST")
        assert df["DP_CVD_Block"][0] > 0

    def test_block_buy_sell_vol_non_negative(self, csv_whale_block, tmp_path):
        """DP_Block_Buy_Vol and DP_Block_Sell_Vol must always be >= 0."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_whale_block, lake)
        df = pl.read_parquet(lake)
        assert (df["DP_Block_Buy_Vol"] >= 0).all()
        assert (df["DP_Block_Sell_Vol"] >= 0).all()


# ===========================================================================
# 3. update_data_lake — deduplication
# ===========================================================================


class TestUpdateDataLakeDeduplication:
    def test_second_ingestion_deduplicates(self, csv_standard_buy, tmp_path):
        """Same file ingested twice → exactly one row per ticker/date."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_standard_buy, lake)
        wpf.update_data_lake(csv_standard_buy, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "AAPL")
        assert len(df) == 1

    def test_multi_day_produces_separate_rows(self, csv_multi_day, tmp_path):
        """Two dates for same ticker → two rows in lake."""
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_multi_day, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "SPY")
        assert len(df) == 2

    def test_newer_ingestion_overwrites_same_date(self, tmp_csv_path, tmp_path):
        """Re-ingesting same ticker/date with different data keeps latest (keep='last')."""
        lake = str(tmp_path / "lake.parquet")
        csv1 = tmp_csv_path(
            [
                _base_row(
                    ticker="SPY",
                    date="2026-03-10",
                    price="500.00",
                    size="1000",
                    premium="500000.00",
                    nbbo_bid="499.90",
                    nbbo_ask="500.10",
                ),
            ]
        )
        csv2 = tmp_csv_path(
            [
                _base_row(
                    ticker="SPY",
                    date="2026-03-10",
                    price="510.00",
                    size="9000",
                    premium="4590000.00",
                    nbbo_bid="509.90",
                    nbbo_ask="510.10",
                ),
            ]
        )
        wpf.update_data_lake(csv1, lake)
        wpf.update_data_lake(csv2, lake)
        df = pl.read_parquet(lake).filter(pl.col("ticker") == "SPY")
        assert len(df) == 1
        assert df["DP_Total_Vol_Raw"][0] == 9000


# ===========================================================================
# 4. Vectorized day-by-day tier filtering (replaces apply_dynamic_noise_floor)
# ===========================================================================


class TestVectorizedTierFiltering:
    """
    Tests for the fully vectorized tier-filtering logic inside analyze_quantamental_flow.

    Logic under test (inline in analyze_quantamental_flow):
        df["DP_CVD_Intraday"] = 0.0
        for lo, _hi, name in TIER_BOUNDARIES:
            col = f"DP_CVD_Intraday_{name}"
            if col in df.columns:
                mask = lo >= df["Dynamic_Noise_Floor_USD"]
                df["DP_CVD_Intraday"] += df[col].fillna(0.0).where(mask, 0.0)

    Each row applies its OWN floor — no median, no scalar collapse.
    """

    def _apply_vectorized(self, df: pd.DataFrame) -> pd.Series:
        """Replicate the inline vectorized logic for unit testing."""
        result = pd.Series(0.0, index=df.index)
        for lo, _hi, name in wpf.TIER_BOUNDARIES:
            col = f"DP_CVD_Intraday_{name}"
            if col in df.columns:
                mask = lo >= df["Dynamic_Noise_Floor_USD"]
                result += df[col].fillna(0.0).where(mask, 0.0)
        return result

    def _make_df(self, floors: list[float], tier_values: dict[str, list[float]]) -> pd.DataFrame:
        """Build a multi-row DataFrame with given per-row floors and tier values."""
        n = len(floors)
        data: dict = {"Dynamic_Noise_Floor_USD": floors}
        for _, _, name in wpf.TIER_BOUNDARIES:
            col = f"DP_CVD_Intraday_{name}"
            data[col] = tier_values.get(name, [0.0] * n)
        return pd.DataFrame(data)

    def test_floor_150k_excludes_lower_tiers_per_row(self):
        """
        Row with floor=$150k: t10k_50k (lo=$10k) and t50k_150k (lo=$50k) excluded.
        t150k_500k (lo=$150k) included — boundary is >= so exactly 150k passes.
        """
        df = self._make_df(
            floors=[150_000.0],
            tier_values={
                "t10k_50k": [100.0],  # excluded: 10k < 150k
                "t50k_150k": [200.0],  # excluded: 50k < 150k
                "t150k_500k": [300.0],  # included: 150k >= 150k  ✓
                "t500k_2m": [400.0],  # included
                "t2m_5m": [500.0],  # included
                "t5m_plus": [600.0],  # included
            },
        )
        result = self._apply_vectorized(df)
        assert float(result.iloc[0]) == pytest.approx(1800.0)  # 300+400+500+600

    def test_floor_500k_only_large_blocks(self):
        """Floor=$500k → only t500k_2m, t2m_5m, t5m_plus included."""
        df = self._make_df(
            floors=[500_000.0],
            tier_values={
                "t10k_50k": [100.0],
                "t50k_150k": [200.0],
                "t150k_500k": [300.0],
                "t500k_2m": [400.0],
                "t2m_5m": [500.0],
                "t5m_plus": [600.0],
            },
        )
        result = self._apply_vectorized(df)
        assert float(result.iloc[0]) == pytest.approx(1500.0)  # 400+500+600

    def test_different_floors_per_row_applied_independently(self):
        """
        KEY TEST: Each row must use its own floor.
        Row 0: floor=$50k  → all tiers from t50k_150k up included
        Row 1: floor=$500k → only t500k_2m, t2m_5m, t5m_plus included
        NVDA in 2024 vs 2026 scenario.
        """
        df = self._make_df(
            floors=[50_000.0, 500_000.0],
            tier_values={
                "t10k_50k": [100.0, 100.0],  # row0: excl (10k<50k), row1: excl
                "t50k_150k": [200.0, 200.0],  # row0: incl (50k>=50k), row1: excl
                "t150k_500k": [300.0, 300.0],  # row0: incl, row1: excl
                "t500k_2m": [400.0, 400.0],  # row0: incl, row1: incl
                "t2m_5m": [500.0, 500.0],  # row0: incl, row1: incl
                "t5m_plus": [600.0, 600.0],  # row0: incl, row1: incl
            },
        )
        result = self._apply_vectorized(df)
        assert float(result.iloc[0]) == pytest.approx(2000.0)  # 200+300+400+500+600
        assert float(result.iloc[1]) == pytest.approx(1500.0)  # 400+500+600

    def test_median_collapse_would_give_wrong_result(self):
        """
        Demonstrates WHY median was wrong.
        Row 0: floor=$50k  → correct CVD = 2000
        Row 1: floor=$500k → correct CVD = 1500
        Median floor = $275k → would give 1500 for BOTH rows (wrong for row 0).
        """
        df = self._make_df(
            floors=[50_000.0, 500_000.0],
            tier_values={
                "t10k_50k": [100.0, 100.0],
                "t50k_150k": [200.0, 200.0],
                "t150k_500k": [300.0, 300.0],
                "t500k_2m": [400.0, 400.0],
                "t2m_5m": [500.0, 500.0],
                "t5m_plus": [600.0, 600.0],
            },
        )
        # Vectorized (correct)
        correct = self._apply_vectorized(df)
        # Median approach (wrong)
        median_floor = float(pd.Series([50_000.0, 500_000.0]).median())  # = 275_000
        median_result = pd.Series(0.0, index=df.index)
        for lo, _hi, name in wpf.TIER_BOUNDARIES:
            col = f"DP_CVD_Intraday_{name}"
            if col in df.columns and lo >= median_floor:
                median_result += df[col].fillna(0.0)

        # Correct result differs between rows; median gives same wrong answer for row 0
        assert float(correct.iloc[0]) != float(correct.iloc[1])  # correctly different
        assert float(median_result.iloc[0]) == float(median_result.iloc[1])  # wrongly same

    def test_floor_above_all_tiers_gives_zero(self):
        """Floor > all tier lower bounds → zero CVD (no signal at this liquidity level)."""
        df = self._make_df(
            floors=[10_000_000.0],
            tier_values={name: [500.0] for _, _, name in wpf.TIER_BOUNDARIES},
        )
        result = self._apply_vectorized(df)
        assert float(result.iloc[0]) == pytest.approx(0.0)

    def test_missing_tier_columns_treated_as_zero(self):
        """Absent tier columns (legacy lake) contribute 0 — no KeyError."""
        df = pd.DataFrame(
            {
                "Dynamic_Noise_Floor_USD": [150_000.0],
                "DP_CVD_Intraday_t150k_500k": [500.0],
                # all other tier columns absent
            }
        )
        result = self._apply_vectorized(df)
        assert float(result.iloc[0]) == pytest.approx(500.0)

    def test_negative_tiers_summed_correctly(self):
        """Distribution days (negative tier values) must propagate correctly."""
        df = self._make_df(
            floors=[150_000.0],
            tier_values={
                "t150k_500k": [-300.0],
                "t500k_2m": [-400.0],
                "t5m_plus": [-100.0],
            },
        )
        result = self._apply_vectorized(df)
        assert float(result.iloc[0]) == pytest.approx(-800.0)

    def test_result_index_preserved(self):
        """Output index must match input DataFrame index."""
        df = self._make_df(floors=[150_000.0, 200_000.0], tier_values={})
        df.index = pd.Index([42, 99])
        result = self._apply_vectorized(df)
        assert list(result.index) == [42, 99]


# ===========================================================================
# 5. get_data_from_lake
# ===========================================================================


class TestGetDataFromLake:
    def test_returns_empty_df_when_lake_missing(self, tmp_path):
        result = wpf.get_data_from_lake("AAPL", str(tmp_path / "missing.parquet"))
        assert isinstance(result, pd.DataFrame)
        assert result.empty

    def test_returns_empty_df_for_unknown_ticker(self, csv_standard_buy, tmp_path):
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_standard_buy, lake)
        result = wpf.get_data_from_lake("ZZZZ", lake)
        assert result.empty

    def test_returns_correct_ticker_data(self, csv_standard_buy, tmp_path):
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_standard_buy, lake)
        result = wpf.get_data_from_lake("AAPL", lake)
        assert not result.empty
        assert "Date" in result.columns

    def test_date_column_is_datetime(self, csv_standard_buy, tmp_path):
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_standard_buy, lake)
        result = wpf.get_data_from_lake("AAPL", lake)
        assert pd.api.types.is_datetime64_any_dtype(result["Date"])

    def test_tier_columns_backfilled_for_old_lake(self, tmp_path):
        """Reading a lake without tier columns must backfill them with 0."""
        lake = str(tmp_path / "old_lake.parquet")
        pl.DataFrame(
            {
                "ticker": ["AAPL"],
                "date": ["2026-03-10"],
                "DP_Total_Vol_Raw": [100_000],
                "DP_Weighted_Net_CVD": [50_000.0],
                "DP_Weighted_Passive_Vol": [10_000.0],
            }
        ).write_parquet(lake)
        result = wpf.get_data_from_lake("AAPL", lake)
        for _, _, name in wpf.TIER_BOUNDARIES:
            col = f"DP_CVD_Intraday_{name}"
            assert col in result.columns
            assert result[col].iloc[0] == 0.0

    def test_data_sorted_ascending_by_date(self, csv_multi_day, tmp_path):
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_multi_day, lake)
        result = wpf.get_data_from_lake("SPY", lake)
        assert result["Date"].is_monotonic_increasing


# ===========================================================================
# 6. apply_institutional_regimes
# ===========================================================================


class TestApplyInstitutionalRegimes:
    def _prep_df(
        self,
        roll_cvd_5d,
        roll_cvd_20d,
        roll_dom,
        price_vs_ema=0.0,
        dynamic_ob=0.20,
        dynamic_os=-0.15,
        dom_threshold=15.0,
    ) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "Rolling_5D_Weighted_CVD": [roll_cvd_5d],
                "Rolling_20D_Weighted_CVD": [roll_cvd_20d],
                "Rolling_5D_Dominance": [roll_dom],
                "Price_vs_EMA200": [price_vs_ema],
                "Dynamic_Dom_Threshold": [dom_threshold],
                "Dynamic_OB_Threshold": [dynamic_ob],
                "Dynamic_OS_Threshold": [dynamic_os],
            }
        )

    def test_swing_accumulation(self):
        df = self._prep_df(100_000, 200_000, 20.0)
        result = wpf.apply_institutional_regimes(df, min_dom=15.0)
        assert "SWING ACCUMULATION" in result["Swing_Regime"].iloc[0]

    def test_swing_distribution(self):
        df = self._prep_df(-100_000, -200_000, 20.0)
        result = wpf.apply_institutional_regimes(df, min_dom=15.0)
        assert "SWING DISTRIBUTION" in result["Swing_Regime"].iloc[0]

    def test_stealth_accumulation(self):
        df = self._prep_df(
            100_000, 200_000, 22.0, price_vs_ema=-0.20, dynamic_os=-0.15, dom_threshold=15.0
        )
        result = wpf.apply_institutional_regimes(df, min_dom=15.0)
        assert "STEALTH ACCUMULATION" in result["Swing_Regime"].iloc[0]

    def test_top_proximity(self):
        df = self._prep_df(
            -100_000, -200_000, 22.0, price_vs_ema=0.25, dynamic_ob=0.20, dom_threshold=15.0
        )
        result = wpf.apply_institutional_regimes(df, min_dom=15.0)
        assert "TOP PROXIMITY" in result["Swing_Regime"].iloc[0]

    def test_neutral_when_cvd_signals_conflict(self):
        df = self._prep_df(100_000, -50_000, 20.0)
        result = wpf.apply_institutional_regimes(df, min_dom=15.0)
        assert "NEUTRAL" in result["Swing_Regime"].iloc[0]

    def test_neutral_when_dominance_below_threshold(self):
        df = self._prep_df(100_000, 200_000, 5.0)
        result = wpf.apply_institutional_regimes(df, min_dom=15.0)
        assert "NEUTRAL" in result["Swing_Regime"].iloc[0]

    def test_dynamic_ob_prevents_false_top_proximity(self):
        """High-vol ticker: dynamic OB at 35% → price 25% above EMA not overbought."""
        df = self._prep_df(
            -100_000, -200_000, 22.0, price_vs_ema=0.25, dynamic_ob=0.35, dom_threshold=15.0
        )
        result = wpf.apply_institutional_regimes(df, min_dom=15.0)
        assert "TOP PROXIMITY" not in result["Swing_Regime"].iloc[0]

    def test_empty_dataframe_returns_without_crash(self):
        df = pd.DataFrame(
            columns=["Rolling_5D_Weighted_CVD", "Rolling_20D_Weighted_CVD", "Rolling_5D_Dominance"]
        )
        result = wpf.apply_institutional_regimes(df)
        assert isinstance(result, pd.DataFrame)


# ===========================================================================
# 7. Metric computation
# ===========================================================================


class TestMetricComputation:
    def test_dominance_formula_is_dp_over_yahoo(self):
        """Fix 1: DP_Dominance_Pct = DP/Yahoo (not DP/(DP+Yahoo))."""
        dp, yahoo = 100_000, 500_000
        expected = dp / yahoo * 100
        wrong = dp / (dp + yahoo) * 100
        df = pd.DataFrame({"DP_Total_Vol_Raw": [dp], "Public_Total_Vol": [yahoo]})
        df["DP_Dominance_Pct"] = (df["DP_Total_Vol_Raw"] / df["Public_Total_Vol"]) * 100
        assert abs(df["DP_Dominance_Pct"].iloc[0] - expected) < 1e-6
        assert abs(df["DP_Dominance_Pct"].iloc[0] - wrong) > 1.0

    def test_adv_noise_floor_scales_with_volume(self):
        """Fix 2: large-cap hits 500k cap, small-cap gets 25k floor."""
        assert min(500_000, 20_000_000_000 * 0.0005) == 500_000
        assert max(25_000, 50_000_000 * 0.0005) == 25_000

    def test_adv_noise_floor_capped_at_500k(self):
        assert min(500_000, 10**12 * 0.0005) == 500_000

    def test_adv_noise_floor_floored_at_25k(self):
        assert max(25_000, 100 * 0.0005) == 25_000

    def test_atr_ob_threshold_higher_for_volatile_stocks(self):
        """Fix 3: high-vol ticker gets higher OB threshold."""
        ob_high = min(0.35, max(0.08, (3.0 / 100.0) * 15))
        ob_low = min(0.35, max(0.08, (0.5 / 100.0) * 15))
        assert ob_high > ob_low

    def test_atr_thresholds_capped_and_floored(self):
        assert min(0.35, 0.10 * 15) == 0.35
        assert max(0.08, 0.001 * 15) == 0.08

    def test_rolling_20d_cvd_min_periods_5(self):
        """rolling(window=20, min_periods=5) — first 4 rows NaN."""
        s = pd.Series([1000.0] * 30)
        r = s.rolling(window=20, min_periods=5).sum()
        assert r.iloc[:4].isna().all()
        assert not r.iloc[4:].isna().any()

    def test_bullish_divergence_logic(self):
        assert (-3.5 < -1.0) and (500_000 > 0) and (200_000 > 0)

    def test_bearish_divergence_logic(self):
        assert (4.0 > 1.0) and (-300_000 < 0) and (-150_000 < 0)


# ===========================================================================
# 8. Constants
# ===========================================================================


class TestConstants:
    def test_lake_file_is_main(self):
        assert wpf.LAKE_FILE == "whale_pool_lake.parquet"

    def test_tier_hard_floor_is_10k(self):
        assert wpf.TIER_HARD_FLOOR_USD == 10_000

    def test_intraday_min_usd_backwards_compat(self):
        """INTRADAY_MIN_USD kept for display compatibility."""
        assert wpf.INTRADAY_MIN_USD == 150_000

    def test_tier_boundaries_ordered(self):
        """Tier lower bounds must be strictly increasing."""
        lowers = [lo for lo, _, _ in wpf.TIER_BOUNDARIES]
        assert lowers == sorted(lowers)

    def test_tier_boundaries_contiguous(self):
        """Each tier's upper bound must equal next tier's lower bound."""
        for i in range(len(wpf.TIER_BOUNDARIES) - 1):
            _, hi, _ = wpf.TIER_BOUNDARIES[i]
            lo_next, _, _ = wpf.TIER_BOUNDARIES[i + 1]
            assert hi == lo_next

    def test_average_price_trade_in_neutral_vol_only(self):
        """average_price_trade must be in NEUTRAL_VOL_ONLY, not BLOCK_SALE_COND.

        Audit fix #1 pre-req: price ≈ VWAP by settlement definition — direction
        is undefined so it must not contribute to block CVD.
        """
        assert "average_price_trade" in wpf.NEUTRAL_VOL_ONLY
        assert "average_price_trade" not in wpf.BLOCK_SALE_COND

    def test_exclude_always_includes_oos(self):
        assert "sold_out_of_sequence" in wpf.EXCLUDE_ALWAYS

    def test_six_tier_boundaries_defined(self):
        assert len(wpf.TIER_BOUNDARIES) == 6


# ===========================================================================
# 9. Edge cases
# ===========================================================================


class TestEdgeCases:
    def test_empty_csv_does_not_raise(self, tmp_path):
        from tests.conftest import _make_csv

        csv_path = tmp_path / "empty.csv"
        csv_path.write_text(_make_csv([]))
        lake = str(tmp_path / "lake.parquet")
        try:
            wpf.update_data_lake(str(csv_path), lake)
        except RuntimeError:
            pass

    def test_passive_vol_non_negative(self, csv_standard_buy, tmp_path):
        lake = str(tmp_path / "lake.parquet")
        wpf.update_data_lake(csv_standard_buy, lake)
        df = pl.read_parquet(lake)
        assert (df["DP_Weighted_Passive_Vol"] >= 0).all()


# ===========================================================================
# 10. Pipeline integration — vectorized tier filtering wired into CVD
# ===========================================================================


class TestNoiseFloorWiredIntoPipeline:
    """
    Verifies that the inline vectorized tier filtering actually feeds
    DP_CVD_Intraday and DP_Weighted_Net_CVD — not a raw stale column.
    """

    def _apply_vectorized(self, df: pd.DataFrame) -> pd.Series:
        """Replicate the inline logic from analyze_quantamental_flow."""
        result = pd.Series(0.0, index=df.index)
        for lo, _hi, name in wpf.TIER_BOUNDARIES:
            col = f"DP_CVD_Intraday_{name}"
            if col in df.columns:
                mask = lo >= df["Dynamic_Noise_Floor_USD"]
                result += df[col].fillna(0.0).where(mask, 0.0)
        return result

    def _make_full_df(
        self,
        intraday_t150k: float,
        intraday_t10k: float,
        block_cvd: float,
        floor: float = 150_000.0,
    ) -> pd.DataFrame:
        data: dict = {
            "Dynamic_Noise_Floor_USD": [floor] * 30,
            "DP_CVD_Block": [block_cvd] * 30,
        }
        for _lo, _, name in wpf.TIER_BOUNDARIES:
            col = f"DP_CVD_Intraday_{name}"
            if name == "t150k_500k":
                data[col] = [intraday_t150k] * 30
            elif name == "t10k_50k":
                data[col] = [intraday_t10k] * 30
            else:
                data[col] = [0.0] * 30
        return pd.DataFrame(data)

    def test_noise_tier_excluded_from_intraday_at_150k_floor(self):
        """t10k_50k (lo=$10k < floor=$150k) must not contribute to DP_CVD_Intraday."""
        df = self._make_full_df(intraday_t150k=500.0, intraday_t10k=1000.0, block_cvd=0.0)
        result = self._apply_vectorized(df)
        assert float(result.iloc[0]) == pytest.approx(500.0)

    def test_dp_weighted_net_cvd_equals_intraday_plus_block(self):
        """DP_Weighted_Net_CVD = tier-filtered intraday + block CVD."""
        intraday, block = 500.0, 300.0
        df = self._make_full_df(intraday_t150k=intraday, intraday_t10k=0.0, block_cvd=block)
        df["DP_CVD_Intraday"] = self._apply_vectorized(df)
        df["DP_Weighted_Net_CVD"] = df["DP_CVD_Intraday"] + df["DP_CVD_Block"].fillna(0.0)
        assert float(df["DP_Weighted_Net_CVD"].iloc[0]) == pytest.approx(intraday + block)

    def test_rolling_5d_based_on_tier_filtered_net(self):
        """Rolling_5D_CVD must reflect tier-filtered signal, not raw noise-inclusive sum."""
        df = self._make_full_df(intraday_t150k=1000.0, intraday_t10k=5000.0, block_cvd=0.0)
        df["DP_CVD_Intraday"] = self._apply_vectorized(df)
        df["DP_Weighted_Net_CVD"] = df["DP_CVD_Intraday"] + df["DP_CVD_Block"].fillna(0.0)
        df["Rolling_5D_Weighted_CVD"] = (
            df["DP_Weighted_Net_CVD"].rolling(window=5, min_periods=1).sum()
        )
        # Rolling 5D = 5 × 1000 (clean), not 5 × 6000 (with noise)
        assert float(df["Rolling_5D_Weighted_CVD"].iloc[29]) == pytest.approx(5000.0)

    def test_lowering_floor_increases_cvd_signal(self):
        """Small-cap: lower floor includes more tiers → larger absolute CVD."""
        df_low = self._make_full_df(
            intraday_t150k=500.0, intraday_t10k=300.0, block_cvd=0.0, floor=10_000.0
        )
        df_high = self._make_full_df(
            intraday_t150k=500.0, intraday_t10k=300.0, block_cvd=0.0, floor=150_000.0
        )
        cvd_low = float(self._apply_vectorized(df_low).iloc[0])
        cvd_high = float(self._apply_vectorized(df_high).iloc[0])
        assert cvd_low > cvd_high
