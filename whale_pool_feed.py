"""
whale_pool_feed.py — Institutional Dark Pool Flow Tracker

DESIGN PHILOSOPHY — SWING / POSITION TRADING FOCUS:
    Goal: detect when large institutions START building or exiting significant positions
    over days/weeks — NOT intraday scalping signals.

    Two separate CVD streams:

    1. INTRADAY CVD (DP_CVD_Intraday):
       Standard dark pool prints ≥ $150k, direction via hybrid Lee-Ready.
       These are the aggressive executions that happen throughout the session.

    2. BLOCK CVD (DP_CVD_Block):
       average_price_trade + derivative_priced prints ≥ $150k.
       These are VWAP block crossings — the most important swing signal.
       A fund executing 412k shares via average_price_trade is NOT a noise event —
       it is a deliberate position build/exit decision.
       Direction: price vs daily VWAP of that ticker (not NBBO midpoint, which is
       random for post-session block reports).
       price > VWAP → BUY_SIDE (institution paid up to accumulate)
       price < VWAP → SELL_SIDE (institution accepted discount to exit)

    Combined: DP_Weighted_Net_CVD = Intraday CVD + Block CVD
    Both streams contribute to the swing signal.

Changes vs whale_pool_feed.py:
- Correct flag handling using actual UW column names.
- Block trades (average_price_trade, derivative_priced) included with price-vs-VWAP direction.
- Hybrid Lee-Ready + hard NBBO for intraday trades (~70% land inside spread in UW data).
- Noise floor $150k for intraday CVD (empirically balanced below this level).
- Block CVD has no minimum threshold — a $500k VWAP block is always a signal.
- Separate DP_CVD_Intraday / DP_CVD_Block columns in lake for transparency.
- Rolling 20D CVD added for structural swing detection.
- Price/CVD divergence explicitly printed.
- apply_institutional_regimes() fully vectorized (no for loop).
- Corrected dominance formula: DP_Vol / (DP_Vol + Exchange_Vol).
- Uses whale_pool_lake.parquet — main lake, dual-stream schema.
"""

import argparse
import datetime
import glob
import os
import shutil
import warnings
from datetime import timedelta
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import polars as pl
import yfinance as yf

warnings.simplefilter(action="ignore", category=FutureWarning)

LAKE_FILE = "whale_pool_lake.parquet"

# Intraday CVD value tiers stored separately in the lake.
# This solves the "illusory dynamic threshold" problem (Gemini critique):
# Instead of applying a hard $150k floor at ingestion time (destroying data),
# we aggregate CVD into separate buckets per value range.
# At analysis time, apply_dynamic_noise_floor() sums only the tiers above the
# ADV-based dynamic threshold — no lake rebuild needed when threshold changes.
#
# Tier boundaries (USD):
TIER_BOUNDARIES = [
    (10_000, 50_000, "t10k_50k"),  # $10k–$50k:  fragmentation / algo noise
    (50_000, 150_000, "t50k_150k"),  # $50k–$150k: iceberg fragment candidates
    (150_000, 500_000, "t150k_500k"),  # $150k–$500k: standard institutional slice
    (500_000, 2_000_000, "t500k_2m"),  # $500k–$2M:   block trade
    (2_000_000, 5_000_000, "t2m_5m"),  # $2M–$5M:     large block
    (5_000_000, float("inf"), "t5m_plus"),  # $5M+:        whale
]
# Trades < $10k = pure retail/PFOF — excluded entirely (direction is random)
TIER_HARD_FLOOR_USD = 10_000

# Block trade types — use price-vs-VWAP direction, not NBBO midpoint
BLOCK_SALE_COND = [
    "average_price_trade",  # VWAP block crossing — key swing signal
    "contingent_trade",  # Paired/contingent execution — directional at block level
]
BLOCK_TRADE_CODES = [
    "derivative_priced",  # Options-linked equity leg — real position, direction from VWAP
]

# Exclude entirely — no directional information at any timeframe
EXCLUDE_ALWAYS = [
    "sold_out_of_sequence",  # ext_hour_sold_codes: stale out-of-seq report
    "extended_hours_trade_late_or_out_of_seq",  # ext_hour_sold_codes: late AH OOS
    "prior_reference_price",  # sale_cond_codes: reported at prior ref price — stale
]

# Backwards-compatibility alias — analysis code still references this for display
INTRADAY_MIN_USD = 150_000


def clean_old_backups(backup_dir: str = "backups", retention_days: int = 30) -> None:
    """
    Removes backup parquet files older than `retention_days`.

    Args:
        backup_dir (str): Directory containing backup files.
        retention_days (int): Files older than this will be deleted.
    """
    print(f"🧹 [Garbage Collector] Checking backups older than {retention_days} days...")
    if not os.path.exists(backup_dir):
        return

    now = datetime.datetime.now()
    cutoff = now - timedelta(days=retention_days)

    for filepath in glob.glob(os.path.join(backup_dir, "*.parquet")):
        file_mtime = datetime.datetime.fromtimestamp(os.path.getmtime(filepath))
        if file_mtime < cutoff:
            try:
                os.remove(filepath)
                print(f"🗑️  Removed stale backup: {os.path.basename(filepath)}")
            except Exception as e:
                print(f"⚠️  Cannot remove {filepath}: {e}")


# --- 1. DATA LAKE: UPDATE ---
def update_data_lake(csv_filepath: str, lake_filepath: str = LAKE_FILE) -> None:
    """
    Ingests a raw dark pool EOD CSV into the Parquet lake.

    ARCHITECTURE — Tiered CVD storage (solves the illusory dynamic threshold problem):
        Instead of applying a hard $150k noise floor at ingestion (which destroys data
        and makes the Dynamic_Noise_Floor_USD in analyze() a lie), the lake stores
        intraday CVD aggregated into six separate value-tier buckets:

            DP_CVD_Intraday_t10k_50k    — $10k–$50k   (algo/fragmentation noise)
            DP_CVD_Intraday_t50k_150k   — $50k–$150k  (iceberg fragment candidates)
            DP_CVD_Intraday_t150k_500k  — $150k–$500k (standard institutional slice)
            DP_CVD_Intraday_t500k_2m    — $500k–$2M   (block trade)
            DP_CVD_Intraday_t2m_5m      — $2M–$5M     (large block)
            DP_CVD_Intraday_t5m_plus    — $5M+         (whale)

        At analysis time, apply_dynamic_noise_floor() sums only the tiers above the
        ADV-based dynamic threshold — giving a truly dynamic noise floor without
        needing to rebuild the lake when the threshold changes.

        Trades < $10k (pure retail PFOF) are excluded entirely.

    BLOCK stream (average_price_trade, contingent_trade, derivative_priced):
        Stored as DP_CVD_Block — direction via price vs daily VWAP (unchanged).
        No tier split needed: block trades are always institutional by definition.

    Args:
        csv_filepath (str): Path to the raw daily dark pool EOD CSV.
        lake_filepath (str): Path to the Parquet lake file.
    """
    print(f"🌊 [Data Lake] Starting tiered-CVD ingestion: {csv_filepath} ...")

    try:
        df_raw = pl.read_csv(csv_filepath)
        schema = df_raw.columns

        # --- STEP 1: Remove cancelled trades ---
        if "canceled" in schema:
            df_raw = df_raw.filter(pl.col("canceled") != "t")

        # --- STEP 2: Normalize flag columns ---
        for col in ["sale_cond_codes", "ext_hour_sold_codes", "trade_code"]:
            if col in schema:
                df_raw = df_raw.with_columns(pl.col(col).fill_null("").cast(pl.Utf8))
            else:
                df_raw = df_raw.with_columns(pl.lit("").alias(col))

        # --- STEP 3: trade_value ---
        if "premium" in schema:
            df_raw = df_raw.with_columns(pl.col("premium").cast(pl.Float64).alias("trade_value"))
        else:
            df_raw = df_raw.with_columns(
                (pl.col("price").cast(pl.Float64) * pl.col("size").cast(pl.Int64)).alias(
                    "trade_value"
                )
            )

        # --- STEP 4: Stream classification (EXCLUDE / BLOCK / INTRADAY) ---
        df_raw = df_raw.with_columns(
            pl.when(
                pl.col("ext_hour_sold_codes").is_in(EXCLUDE_ALWAYS)
                | pl.col("sale_cond_codes").is_in(EXCLUDE_ALWAYS)
            )
            .then(pl.lit("EXCLUDE"))
            .when(
                pl.col("sale_cond_codes").is_in(BLOCK_SALE_COND)
                | pl.col("trade_code").is_in(BLOCK_TRADE_CODES)
            )
            .then(pl.lit("BLOCK"))
            .otherwise(pl.lit("INTRADAY"))
            .alias("stream")
        )

        # --- STEP 5A: INTRADAY direction — hybrid Lee-Ready, hard floor = $10k only ---
        # No $150k floor here — tiers handle noise separation at analysis time.
        df_raw = df_raw.with_columns(
            ((pl.col("nbbo_ask").cast(pl.Float64) + pl.col("nbbo_bid").cast(pl.Float64)) / 2).alias(
                "_mid"
            )
        )
        df_raw = df_raw.with_columns(
            pl.when(pl.col("stream") != "INTRADAY")
            .then(pl.lit(None, dtype=pl.Int8))
            .when(pl.col("trade_value") < TIER_HARD_FLOOR_USD)
            .then(pl.lit(None, dtype=pl.Int8))
            .when(
                (pl.col("nbbo_ask").cast(pl.Float64) <= 0)
                | (pl.col("nbbo_bid").cast(pl.Float64) <= 0)
            )
            .then(pl.lit(None, dtype=pl.Int8))
            .when(pl.col("price").cast(pl.Float64) >= pl.col("nbbo_ask").cast(pl.Float64))
            .then(pl.lit(1, dtype=pl.Int8))
            .when(pl.col("price").cast(pl.Float64) <= pl.col("nbbo_bid").cast(pl.Float64))
            .then(pl.lit(-1, dtype=pl.Int8))
            .when(pl.col("price").cast(pl.Float64) > pl.col("_mid"))
            .then(pl.lit(1, dtype=pl.Int8))
            .when(pl.col("price").cast(pl.Float64) < pl.col("_mid"))
            .then(pl.lit(-1, dtype=pl.Int8))
            .otherwise(pl.lit(0, dtype=pl.Int8))
            .alias("dir_intraday")
        )

        # --- STEP 5B: BLOCK direction — price vs daily VWAP ---
        vwap = (
            df_raw.filter(pl.col("stream") == "INTRADAY")
            .group_by(["ticker", "date"])
            .agg(
                (pl.col("price").cast(pl.Float64) * pl.col("size").cast(pl.Int64))
                .sum()
                .alias("_pv_sum"),
                pl.col("size").cast(pl.Int64).sum().alias("_v_sum"),
            )
            .with_columns((pl.col("_pv_sum") / pl.col("_v_sum")).alias("daily_vwap"))
            .select(["ticker", "date", "daily_vwap"])
        )
        df_raw = df_raw.join(vwap, on=["ticker", "date"], how="left")

        df_raw = df_raw.with_columns(
            pl.when(pl.col("stream") != "BLOCK")
            .then(pl.lit(None, dtype=pl.Int8))
            .when(pl.col("trade_value") < 50_000)
            .then(pl.lit(None, dtype=pl.Int8))
            .when(pl.col("daily_vwap").is_null())
            .then(pl.lit(None, dtype=pl.Int8))
            .when(pl.col("price").cast(pl.Float64) > pl.col("daily_vwap"))
            .then(pl.lit(1, dtype=pl.Int8))
            .when(pl.col("price").cast(pl.Float64) < pl.col("daily_vwap"))
            .then(pl.lit(-1, dtype=pl.Int8))
            .otherwise(pl.lit(0, dtype=pl.Int8))
            .alias("dir_block")
        )

        # --- STEP 6: Signed volume columns ---
        df_raw = df_raw.with_columns(
            (
                pl.col("size").cast(pl.Float64)
                * pl.col("dir_intraday").cast(pl.Float64).fill_null(0.0)
            ).alias("cvd_intraday"),
            (
                pl.col("size").cast(pl.Float64)
                * pl.col("dir_block").cast(pl.Float64).fill_null(0.0)
            ).alias("cvd_block"),
            pl.when(
                (pl.col("stream") == "INTRADAY")
                & (pl.col("dir_intraday") == 0)
                & (pl.col("trade_value") >= TIER_HARD_FLOOR_USD)
            )
            .then(pl.col("size").cast(pl.Float64))
            .otherwise(pl.lit(0.0))
            .alias("passive_size"),
        )

        # --- STEP 7: Daily aggregation — tiered intraday CVD + block CVD ---
        tier_aggs = []
        for lo, hi, name in TIER_BOUNDARIES:
            col_name = f"DP_CVD_Intraday_{name}"
            hi_expr = (pl.col("trade_value") < hi) if hi != float("inf") else pl.lit(True)
            mask = (
                (pl.col("stream") == "INTRADAY")
                & (pl.col("trade_value") >= lo)
                & hi_expr
                & pl.col("dir_intraday").is_not_null()
            )
            tier_aggs.append(pl.col("cvd_intraday").filter(mask).sum().alias(col_name))

        daily = df_raw.group_by(["ticker", "date"]).agg(
            pl.col("size").cast(pl.Int64).sum().alias("DP_Total_Vol_Raw"),
            pl.col("cvd_block").sum().alias("DP_CVD_Block"),
            pl.col("passive_size").sum().alias("DP_Weighted_Passive_Vol"),
            ((pl.col("stream") == "BLOCK") & (pl.col("trade_value") >= 5_000_000))
            .sum()
            .alias("DP_Whale_Trade_Count"),
            pl.col("size")
            .cast(pl.Int64)
            .filter((pl.col("stream") == "BLOCK") & (pl.col("dir_block") == 1))
            .sum()
            .alias("DP_Block_Buy_Vol"),
            pl.col("size")
            .cast(pl.Int64)
            .filter((pl.col("stream") == "BLOCK") & (pl.col("dir_block") == -1))
            .sum()
            .alias("DP_Block_Sell_Vol"),
            *tier_aggs,
        )

        new_data = daily

        if os.path.exists(lake_filepath):
            backup_dir = "backups"
            os.makedirs(backup_dir, exist_ok=True)
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_path = os.path.join(backup_dir, f"lake_backup_{timestamp}.parquet")
            print(f"🛡️  [Backup] Creating pre-merge backup: {backup_path}")
            shutil.copy2(lake_filepath, backup_path)

            print("📂 [Data Lake] Merging with existing lake, deduplicating by ticker/date...")
            existing_data = pl.read_parquet(lake_filepath)
            combined = pl.concat([existing_data, new_data], how="diagonal").unique(
                subset=["ticker", "date"], keep="last"
            )
        else:
            print("✨ [Data Lake] Creating new Parquet lake...")
            combined = new_data

        combined.write_parquet(lake_filepath)
        print(f"✅ [Data Lake] Saved. Lake contains {len(combined)} daily sessions.")

        clean_old_backups(retention_days=30)

    except Exception as e:
        raise RuntimeError(f"Data lake update failed: {e}") from e


# --- 2. READ FROM LAKE & MARKET CONTEXT ---
def get_data_from_lake(ticker: str, lake_filepath: str = LAKE_FILE) -> pd.DataFrame:
    """
    Reads Dark Pool data for a single ticker from the Parquet lake.

    Backfills all tier columns and legacy columns to 0 for backwards compatibility.

    Args:
        ticker (str): Stock ticker symbol (e.g. 'AAPL').
        lake_filepath (str): Path to the Parquet lake file.

    Returns:
        pd.DataFrame: Daily DP metrics indexed by Date, sorted ascending.
    """
    if not os.path.exists(lake_filepath):
        print(f"❌ Lake file not found: {lake_filepath}")
        return pd.DataFrame()

    # All columns that may be absent in older lake files — backfill with 0
    OPTIONAL_COLS: dict[str, float] = {
        # Legacy single-value intraday CVD (kept for display/backwards compat)
        "DP_CVD_Intraday": 0.0,
        "DP_Weighted_Net_CVD": 0.0,
        # Block stream
        "DP_CVD_Block": 0.0,
        "DP_Whale_Trade_Count": 0.0,
        "DP_Block_Buy_Vol": 0.0,
        "DP_Block_Sell_Vol": 0.0,
        # Tier columns
        **{f"DP_CVD_Intraday_{name}": 0.0 for _, _, name in TIER_BOUNDARIES},
    }

    try:
        df_dp = (
            pl.scan_parquet(lake_filepath).filter(pl.col("ticker") == ticker).collect().to_pandas()
        )
        if df_dp.empty:
            return pd.DataFrame()

        for col, default in OPTIONAL_COLS.items():
            if col not in df_dp.columns:
                df_dp[col] = default

        df_dp["Date"] = pd.to_datetime(df_dp["date"]).dt.tz_localize(None)
        df_dp = df_dp.drop(columns=["date", "ticker"]).sort_values("Date").reset_index(drop=True)
        return df_dp
    except Exception as e:
        print(f"❌ Lake read error: {e}")
        return pd.DataFrame()


def get_public_market_context(
    ticker: str,
    start_date: datetime.datetime,
    end_date: datetime.datetime,
) -> pd.DataFrame:
    """
    Downloads public OHLCV data from Yahoo Finance for a ticker.

    Fetches 300 days before start_date to ensure EMA200 is properly warmed up
    before the analysis window begins.

    Args:
        ticker (str): Stock ticker symbol.
        start_date (datetime.datetime): Start of analysis window.
        end_date (datetime.datetime): End of analysis window.

    Returns:
        pd.DataFrame: DataFrame with columns [Date, Price, Public_Total_Vol].
    """
    start = start_date - timedelta(days=300)
    end = end_date + timedelta(days=5)

    print(
        f"📈 [Yahoo Finance] Fetching public context ({start.strftime('%Y-%m-%d')} → {end.strftime('%Y-%m-%d')})..."
    )

    try:
        df_yf = yf.download(ticker, start=start, end=end, progress=False, auto_adjust=False)
        if df_yf.empty:
            return pd.DataFrame()

        if isinstance(df_yf.columns, pd.MultiIndex):
            try:
                df_yf = df_yf.xs(ticker, axis=1, level=1)
            except Exception:
                pass
            if isinstance(df_yf.columns, pd.MultiIndex):
                df_yf.columns = ["_".join(col).strip() for col in df_yf.columns.values]
                df_yf = df_yf.rename(columns={c: c.split("_")[0] for c in df_yf.columns})

        df_yf = df_yf.reset_index()
        if "Adj Close" in df_yf.columns and "Close" not in df_yf.columns:
            df_yf = df_yf.rename(columns={"Adj Close": "Close"})

        df = df_yf[["Date", "Close", "Volume"]].rename(
            columns={"Close": "Price", "Volume": "Public_Total_Vol"}
        )
        df["Date"] = pd.to_datetime(df["Date"]).dt.tz_localize(None)
        df["Price"] = pd.to_numeric(df["Price"], errors="coerce")
        df["Public_Total_Vol"] = pd.to_numeric(df["Public_Total_Vol"], errors="coerce")
        return df

    except Exception as e:
        print(f"❌ Yahoo Finance fetch failed: {e}")
        return pd.DataFrame()


# --- 3. REGIME CLASSIFICATION (vectorized) ---
def apply_institutional_regimes(df: pd.DataFrame, min_dom: float = 15.0) -> pd.DataFrame:
    """
    Classifies each session into an institutional swing regime using vectorized np.select.

    Regime logic:
        - Uses Rolling_5D_Weighted_CVD (short-term pressure) AND
          Rolling_20D_Weighted_CVD (structural bias) together.
        - Extreme dominance = Dynamic_Dom_Threshold + 3%.
        - Overbought/Oversold: uses Dynamic_OB_Threshold / Dynamic_OS_Threshold (ATR-based)
          if present in df, otherwise falls back to fixed +20% / -15% from EMA200.
          This prevents false TOP PROXIMITY signals on high-volatility stocks.

    Args:
        df (pd.DataFrame): DataFrame with required rolling metrics.
        min_dom (float): Minimum DP dominance % to qualify as institutional activity.

    Returns:
        pd.DataFrame: Input DataFrame with added 'Swing_Regime' column.
    """
    try:
        dom_threshold = df.get("Dynamic_Dom_Threshold", pd.Series(min_dom, index=df.index)).fillna(
            min_dom
        )
        extreme_dom = dom_threshold + 3.0

        price_vs_ema = df.get("Price_vs_EMA200", pd.Series(0.0, index=df.index)).fillna(0)

        # Use ATR-based dynamic thresholds if available (Fix 3), else fixed fallback
        if "Dynamic_OB_Threshold" in df.columns and "Dynamic_OS_Threshold" in df.columns:
            is_overbought = price_vs_ema > df["Dynamic_OB_Threshold"].fillna(0.20)
            is_oversold = price_vs_ema < df["Dynamic_OS_Threshold"].fillna(-0.15)
        else:
            is_overbought = price_vs_ema > 0.20
            is_oversold = price_vs_ema < -0.15

        roll_cvd_5d = df.get("Rolling_5D_Weighted_CVD", pd.Series(0.0, index=df.index)).fillna(0)
        roll_cvd_20d = df.get("Rolling_20D_Weighted_CVD", pd.Series(0.0, index=df.index)).fillna(0)
        roll_dom = df.get("Rolling_5D_Dominance", pd.Series(0.0, index=df.index)).fillna(0)

        # Both 5D and 20D CVD must agree for a structural call
        structural_buy = (roll_cvd_5d > 0) & (roll_cvd_20d > 0)
        structural_sell = (roll_cvd_5d < 0) & (roll_cvd_20d < 0)

        conditions = [
            structural_buy & (roll_dom > extreme_dom) & is_oversold,
            structural_sell & (roll_dom > extreme_dom) & is_overbought,
            structural_buy & (roll_dom > dom_threshold),
            structural_sell & (roll_dom > dom_threshold),
            # Conflicting 5D vs 20D signal = noise
        ]
        choices = [
            "🕵️  STEALTH ACCUMULATION (Swing Bottom)",
            "🌋 TOP PROXIMITY (Distribution)",
            "SWING ACCUMULATION 🟢",
            "SWING DISTRIBUTION 🔴",
        ]

        df["Swing_Regime"] = np.select(conditions, choices, default="NEUTRAL / NOISE ⚖️")
        return df

    except Exception as e:
        raise RuntimeError(f"Regime classification failed: {e}") from e


# --- 3b. SILENT SUMMARY COMPUTATION ---


def compute_flow_summary(ticker: str, min_dom: float = 15.0) -> dict:
    """
    Runs the full metrics pipeline silently and returns structured key metrics.

    Designed to be called server-side after analyze_quantamental_flow() completes,
    to produce the summary_json blob sent to the AI interpretation endpoint.
    No stdout output is generated.

    Args:
        ticker (str): Stock ticker symbol.
        min_dom (float): Minimum DP dominance % threshold.

    Returns:
        dict: Key metrics including regime, CVD sums, block flow, dominance.
              Returns a minimal dict on any failure.
    """
    try:
        import contextlib
        import io as _io

        df_dp = get_data_from_lake(ticker)
        if df_dp.empty:
            return {"ticker": ticker, "min_dom": min_dom, "error": "no_lake_data"}

        min_date = df_dp["Date"].min()
        max_date = df_dp["Date"].max()

        # Suppress yfinance stdout/warnings — data already fetched during main run
        with contextlib.redirect_stdout(_io.StringIO()):
            df_public = get_public_market_context(ticker, min_date, max_date)
        if df_public.empty:
            return {"ticker": ticker, "min_dom": min_dom, "error": "no_market_data"}

        df_public["EMA200"] = df_public["Price"].ewm(span=200, adjust=False).mean()
        df = (
            pd.merge(df_public, df_dp, on="Date", how="inner")
            .sort_values("Date")
            .reset_index(drop=True)
        )
        if df.empty:
            return {"ticker": ticker, "min_dom": min_dom, "error": "no_overlap"}

        df["DP_Dominance_Pct"] = (df["DP_Total_Vol_Raw"] / df["Public_Total_Vol"]) * 100
        df["Price_vs_EMA200"] = (df["Price"] - df["EMA200"]) / df["EMA200"]

        adv_usd = (df["Price"] * df["Public_Total_Vol"]).rolling(window=20, min_periods=5).mean()
        adv_floor_raw = adv_usd * 0.0005
        adv_soft_cap = (adv_usd * 0.05).clip(upper=50_000_000)
        df["Dynamic_Noise_Floor_USD"] = (
            adv_floor_raw.clip(lower=25_000)
            .where(adv_floor_raw <= adv_soft_cap, adv_soft_cap)
            .clip(lower=25_000, upper=50_000_000)
        )

        df["DP_CVD_Intraday"] = 0.0
        for lo, _hi, name in TIER_BOUNDARIES:
            col_name = f"DP_CVD_Intraday_{name}"
            if col_name in df.columns:
                mask = lo >= df["Dynamic_Noise_Floor_USD"]
                df["DP_CVD_Intraday"] += df[col_name].fillna(0.0).where(mask, 0.0)

        df["DP_Weighted_Net_CVD"] = df["DP_CVD_Intraday"] + df["DP_CVD_Block"].fillna(0.0)

        df["Daily_Range"] = df["Price"].diff().abs()
        atr_20d = df["Daily_Range"].rolling(window=20, min_periods=5).mean()
        atr_pct = (atr_20d / df["Price"]).fillna(0.01)
        df["Dynamic_OB_Threshold"] = (atr_pct * 15).clip(lower=0.08, upper=0.35)
        df["Dynamic_OS_Threshold"] = -(atr_pct * 15).clip(lower=0.08, upper=0.35)

        df["Rolling_5D_Weighted_CVD"] = (
            df["DP_Weighted_Net_CVD"].rolling(window=5, min_periods=1).sum()
        )
        df["Rolling_20D_Weighted_CVD"] = (
            df["DP_Weighted_Net_CVD"].rolling(window=20, min_periods=5).sum()
        )
        df["Rolling_5D_Total_Vol_Raw"] = (
            df["DP_Total_Vol_Raw"].rolling(window=5, min_periods=1).sum()
        )
        df["Rolling_5D_Public_Vol"] = df["Public_Total_Vol"].rolling(window=5, min_periods=1).sum()
        df["Rolling_5D_Dominance"] = (
            df["Rolling_5D_Total_Vol_Raw"] / df["Rolling_5D_Public_Vol"]
        ) * 100
        df["Rolling_30D_Avg_Dom"] = df["DP_Dominance_Pct"].rolling(window=30, min_periods=5).mean()
        df["Dynamic_Dom_Threshold"] = (df["Rolling_30D_Avg_Dom"] * 0.9).clip(lower=10.0)

        df = apply_institutional_regimes(df, min_dom=min_dom)

        recent_20d = df.tail(20)
        current_regime = str(df["Swing_Regime"].iloc[-1])

        regime_series = df["Swing_Regime"].values[::-1]
        _diff_mask = np.not_equal(regime_series, current_regime)
        regime_streak = int(np.argmax(_diff_mask)) if bool(_diff_mask.any()) else len(regime_series)

        last_price = float(df["Price"].iloc[-1])
        price_change_20d = float(
            (recent_20d["Price"].iloc[-1] / recent_20d["Price"].iloc[0] - 1) * 100
        )
        cvd_20d = float(recent_20d["DP_Weighted_Net_CVD"].sum())
        cvd_intra_20d = (
            float(recent_20d["DP_CVD_Intraday"].sum())
            if "DP_CVD_Intraday" in recent_20d.columns
            else 0.0
        )
        cvd_block_20d = (
            float(recent_20d["DP_CVD_Block"].sum()) if "DP_CVD_Block" in recent_20d.columns else 0.0
        )
        block_buy_20d = (
            float(recent_20d["DP_Block_Buy_Vol"].sum())
            if "DP_Block_Buy_Vol" in recent_20d.columns
            else 0.0
        )
        block_sell_20d = (
            float(recent_20d["DP_Block_Sell_Vol"].sum())
            if "DP_Block_Sell_Vol" in recent_20d.columns
            else 0.0
        )
        passive_20d = float(recent_20d["DP_Weighted_Passive_Vol"].sum())
        whale_20d = (
            int(recent_20d["DP_Whale_Trade_Count"].sum())
            if "DP_Whale_Trade_Count" in recent_20d.columns
            else 0
        )
        avg_dom_20d = float(recent_20d["DP_Dominance_Pct"].mean())
        dom_5d = float(df["Rolling_5D_Dominance"].iloc[-1])
        structural_cvd = float(df["Rolling_20D_Weighted_CVD"].iloc[-1])
        dp_total_vol = int(df["DP_Total_Vol_Raw"].iloc[-1])
        last_date = str(df["Date"].iloc[-1].date())
        noise_floor = (
            float(df["Dynamic_Noise_Floor_USD"].iloc[-1])
            if "Dynamic_Noise_Floor_USD" in df.columns
            else 150_000.0
        )

        block_net_20d = block_buy_20d - block_sell_20d
        block_bias = (
            "ACCUMULATION"
            if block_net_20d > 0
            else "DISTRIBUTION"
            if block_net_20d < 0
            else "NEUTRAL"
        )

        return {
            "ticker": ticker.upper(),
            "min_dom": min_dom,
            "last_date": last_date,
            "last_price": last_price,
            "regime": current_regime,
            "regime_streak_sessions": regime_streak,
            "price_change_20d_pct": round(price_change_20d, 2),
            "cvd_combined_20d": round(cvd_20d, 0),
            "cvd_intraday_20d": round(cvd_intra_20d, 0),
            "cvd_block_20d": round(cvd_block_20d, 0),
            "structural_cvd_20d": round(structural_cvd, 0),
            "block_buy_vol_20d": round(block_buy_20d, 0),
            "block_sell_vol_20d": round(block_sell_20d, 0),
            "block_net_vol_20d": round(block_net_20d, 0),
            "block_bias": block_bias,
            "passive_vol_20d": round(passive_20d, 0),
            "whale_trades_20d": whale_20d,
            "avg_dp_dominance_20d_pct": round(avg_dom_20d, 1),
            "dp_dominance_5d_pct": round(dom_5d, 1),
            "dynamic_noise_floor_usd": round(noise_floor, 0),
            "dp_total_vol": dp_total_vol,
        }
    except Exception as exc:
        return {"ticker": ticker, "min_dom": min_dom, "error": str(exc)}


# --- 4. MAIN ANALYSIS ---
def analyze_quantamental_flow(ticker: str, min_dom: float = 15.0) -> None:
    """
    Full analysis pipeline: load lake data → merge with public context →
    compute metrics → classify regimes → print tear sheet → save chart.

    Key metrics computed:
        - DP_Dominance_Pct: corrected formula = DP_Vol / (DP_Vol + Exchange_Vol)
        - Rolling_5D_Weighted_CVD: short-term tactical pressure
        - Rolling_20D_Weighted_CVD: structural accumulation/distribution bias
        - Price/CVD divergence: explicitly flagged when price and CVD disagree

    Args:
        ticker (str): Stock ticker symbol.
        min_dom (float): Minimum DP dominance % threshold.
    """
    print(f"\n🔍 WHALE FLOW ANALYSIS: {ticker}  (Dominance threshold: {min_dom}%)")
    print("-" * 110)

    df_dp = get_data_from_lake(ticker)
    if df_dp.empty:
        print(f"❌ No data for {ticker} in lake. Load data with --update_file first.")
        return

    min_date = df_dp["Date"].min()
    max_date = df_dp["Date"].max()

    df_public = get_public_market_context(ticker, min_date, max_date)
    if df_public.empty:
        return

    # EMA200 computed on full Yahoo history BEFORE inner join (avoids warm-up distortion)
    df_public["EMA200"] = df_public["Price"].ewm(span=200, adjust=False).mean()

    df = (
        pd.merge(df_public, df_dp, on="Date", how="inner")
        .sort_values("Date")
        .reset_index(drop=True)
    )

    if df.empty:
        print("❌ No overlapping dates between Dark Pool lake and public market data.")
        return

    # --- METRICS ---

    # DP Dominance: Yahoo Finance Volume IS the consolidated tape (lit + dark + TRF).
    # Dark pool volume is already a subset of Yahoo Volume — do NOT add them.
    df["DP_Dominance_Pct"] = (df["DP_Total_Vol_Raw"] / df["Public_Total_Vol"]) * 100

    df["Price_vs_EMA200"] = (df["Price"] - df["EMA200"]) / df["EMA200"]

    # --- ADV-based dynamic noise floor (computed BEFORE CVD metrics) ---
    # 0.05% of 20D avg daily traded value — scales per ticker liquidity over time.
    # NVDA 2 years ago vs today will have different floors organically.
    adv_usd = (df["Price"] * df["Public_Total_Vol"]).rolling(window=20, min_periods=5).mean()

    # FIX (Gemini audit): hard upper=500_000 clip was destroying signal resolution for
    # mega-caps and high-volume ETFs. Audit results:
    #   SPY:  raw floor=$30M  -> clipped to $500k -> 98.3% signal resolution lost
    #   NVDA: raw floor=$17M  -> clipped to $500k -> 97.1% signal resolution lost
    #   TSLA: raw floor=$12M  -> clipped to $500k -> 96.0% signal resolution lost
    #
    # New approach: noise floor = 0.05% ADV, capped at 5% ADV (max $50M absolute).
    # This preserves proportionality across all market-cap tiers:
    #   Small-cap  ($5M ADV):    floor = $25k    (hard floor active)
    #   Mid-cap    ($50M ADV):   floor = $25k    (hard floor active)
    #   Large-cap  ($500M ADV):  floor = $250k   (proportional)
    #   Mega-cap   ($5B ADV):    floor = $2.5M   (proportional)
    #   SPY/NVDA   ($35B+ ADV):  floor = $17.5M  (5% ADV cap active)
    adv_floor_raw = adv_usd * 0.0005
    adv_soft_cap = (adv_usd * 0.05).clip(upper=50_000_000)
    df["Dynamic_Noise_Floor_USD"] = (
        adv_floor_raw.clip(lower=25_000)
        .where(adv_floor_raw <= adv_soft_cap, adv_soft_cap)
        .clip(lower=25_000, upper=50_000_000)
    )

    # --- CORE: fully vectorized day-by-day tier filtering (no median, no scalar collapse) ---
    # For each tier bucket, include its CVD contribution only on days when the bucket's
    # lower bound >= that day's ADV-based noise floor. Pure Pandas .where() — zero Python loops
    # over rows, O(n) vectorized per tier column.
    #
    # Example: on a day NVDA's floor = $450k, only t500k_2m, t2m_5m, t5m_plus contribute.
    #          on a day small-cap floor = $30k, all six tiers contribute.
    df["DP_CVD_Intraday"] = 0.0
    for lo, _hi, name in TIER_BOUNDARIES:
        col_name = f"DP_CVD_Intraday_{name}"
        if col_name in df.columns:
            # mask[i] = True when this tier's lower bound >= today's noise floor
            mask = lo >= df["Dynamic_Noise_Floor_USD"]
            df["DP_CVD_Intraday"] += df[col_name].fillna(0.0).where(mask, 0.0)

    # DP_Weighted_Net_CVD = tier-filtered intraday CVD + block CVD
    df["DP_Weighted_Net_CVD"] = df["DP_CVD_Intraday"] + df["DP_CVD_Block"].fillna(0.0)

    # --- ATR-based dynamic EMA200 overbought/oversold thresholds ---
    # Prevents false TOP PROXIMITY on high-vol stocks (biotech, speculative tech).
    df["Daily_Range"] = df["Price"].diff().abs()
    atr_20d = df["Daily_Range"].rolling(window=20, min_periods=5).mean()
    atr_pct = (atr_20d / df["Price"]).fillna(0.01)
    df["Dynamic_OB_Threshold"] = (atr_pct * 15).clip(lower=0.08, upper=0.35)
    df["Dynamic_OS_Threshold"] = -(atr_pct * 15).clip(lower=0.08, upper=0.35)

    # --- ROLLING CVD METRICS (now use tier-filtered DP_Weighted_Net_CVD) ---
    df["Cumulative_Weighted_CVD"] = df["DP_Weighted_Net_CVD"].cumsum()
    df["Rolling_5D_Weighted_CVD"] = df["DP_Weighted_Net_CVD"].rolling(window=5, min_periods=1).sum()
    df["Rolling_20D_Weighted_CVD"] = (
        df["DP_Weighted_Net_CVD"].rolling(window=20, min_periods=5).sum()
    )

    df["Rolling_5D_Total_Vol_Raw"] = df["DP_Total_Vol_Raw"].rolling(window=5, min_periods=1).sum()
    df["Rolling_5D_Public_Vol"] = df["Public_Total_Vol"].rolling(window=5, min_periods=1).sum()
    df["Rolling_5D_Dominance"] = (
        df["Rolling_5D_Total_Vol_Raw"] / df["Rolling_5D_Public_Vol"]
    ) * 100
    df["Rolling_5D_Passive_Vol"] = (
        df["DP_Weighted_Passive_Vol"].rolling(window=5, min_periods=1).sum()
    )

    if "DP_Frag_Buy_Count" in df.columns and "DP_Frag_Sell_Count" in df.columns:
        df["Rolling_5D_Frag_Buy"] = df["DP_Frag_Buy_Count"].rolling(window=5, min_periods=1).sum()
        df["Rolling_5D_Frag_Sell"] = df["DP_Frag_Sell_Count"].rolling(window=5, min_periods=1).sum()
        df["Frag_Bias"] = df["Rolling_5D_Frag_Buy"] - df["Rolling_5D_Frag_Sell"]
    else:
        df["Frag_Bias"] = 0.0

    # Dynamic dominance threshold (90% of 30D average, floor at 10%)
    df["Rolling_30D_Avg_Dom"] = df["DP_Dominance_Pct"].rolling(window=30, min_periods=5).mean()
    df["Dynamic_Dom_Threshold"] = (df["Rolling_30D_Avg_Dom"] * 0.9).clip(lower=10.0)

    df = apply_institutional_regimes(df, min_dom=min_dom)
    recent_20d = df.tail(20)
    current_regime = df["Swing_Regime"].iloc[-1]

    # Regime streak count (vectorized)
    regime_series = df["Swing_Regime"].values[::-1]
    _diff_mask: np.ndarray = np.not_equal(regime_series, current_regime)
    regime_duration = int(np.argmax(_diff_mask)) if bool(_diff_mask.any()) else len(regime_series)

    price_change_20d = (recent_20d["Price"].iloc[-1] / recent_20d["Price"].iloc[0] - 1) * 100
    cvd_sum_20d = recent_20d["DP_Weighted_Net_CVD"].sum()
    cvd_intraday_20d = (
        recent_20d["DP_CVD_Intraday"].sum() if "DP_CVD_Intraday" in recent_20d.columns else 0
    )
    cvd_block_20d = recent_20d["DP_CVD_Block"].sum() if "DP_CVD_Block" in recent_20d.columns else 0
    block_buy_20d = (
        recent_20d["DP_Block_Buy_Vol"].sum() if "DP_Block_Buy_Vol" in recent_20d.columns else 0
    )
    block_sell_20d = (
        recent_20d["DP_Block_Sell_Vol"].sum() if "DP_Block_Sell_Vol" in recent_20d.columns else 0
    )
    passive_vol_20d = recent_20d["DP_Weighted_Passive_Vol"].sum()
    whale_trades_20d = (
        recent_20d["DP_Whale_Trade_Count"].sum()
        if "DP_Whale_Trade_Count" in recent_20d.columns
        else 0
    )

    avg_dom_20d = recent_20d["DP_Dominance_Pct"].mean()
    current_dom_5d = df["Rolling_5D_Dominance"].iloc[-1]
    structural_cvd_20d = df["Rolling_20D_Weighted_CVD"].iloc[-1]

    # Dynamic thresholds — show actual values in effect for this ticker
    noise_floor_now = (
        df["Dynamic_Noise_Floor_USD"].iloc[-1]
        if "Dynamic_Noise_Floor_USD" in df.columns
        else 150_000
    )
    ob_threshold_now = (
        df["Dynamic_OB_Threshold"].iloc[-1] if "Dynamic_OB_Threshold" in df.columns else 0.20
    )
    os_threshold_now = (
        df["Dynamic_OS_Threshold"].iloc[-1] if "Dynamic_OS_Threshold" in df.columns else -0.15
    )

    # Block bias: net shares moved via VWAP blocks over 20 sessions
    block_net_20d = block_buy_20d - block_sell_20d
    block_bias_label = (
        ("ACCUMULATION ▲" if block_net_20d > 0 else "DISTRIBUTION ▼")
        if (block_buy_20d + block_sell_20d) > 0
        else "NO BLOCKS"
    )

    print("\n" + "=" * 125)
    print(f"🎯 WHALE FLOW SUMMARY — {ticker} (LAST 20 SESSIONS)")
    print("=" * 125)
    print(f"🔹 Current regime:        {current_regime}  (streak: {regime_duration} sessions)")
    print(f"🔹 Price change (20D):    {price_change_20d:+.2f}%")
    print(f"🔹 Combined CVD (20D):    {cvd_sum_20d:+,.0f} shares")
    print(f"   ├─ Intraday CVD:       {cvd_intraday_20d:+,.0f} shares  (aggressive ≥$150k prints)")
    print(
        f"   └─ Block CVD:          {cvd_block_20d:+,.0f} shares  ← KEY SWING SIGNAL (VWAP crossings)"
    )
    print(
        f"🔹 Block flow (20D):      BUY={block_buy_20d:,.0f} sh  SELL={block_sell_20d:,.0f} sh  NET={block_net_20d:+,.0f} sh  [{block_bias_label}]"
    )
    print(f"🔹 Structural CVD (20D):  {structural_cvd_20d:+,.0f}  (rolling 20D bias)")
    print(f"🔹 Passive vol (20D):     {passive_vol_20d:,.0f}  (stealth midpoint absorption)")
    print(f"🔹 Whale trades (20D):    {whale_trades_20d:,.0f} blocks ≥ $5M")
    print(
        f"🔹 Avg DP dominance:      {avg_dom_20d:.1f}% (20D)  |  {current_dom_5d:.1f}% (5D rolling)"
    )
    print(
        f"🔹 Dynamic calibration:   Noise floor=${noise_floor_now:,.0f}  |  OB={ob_threshold_now:+.1%}  OS={os_threshold_now:+.1%} from EMA200"
    )

    # Explicit divergence detection — missing in whale_pool_feed.py
    print()
    if price_change_20d < -1.0 and cvd_sum_20d > 0 and structural_cvd_20d > 0:
        print(
            "⚠️  BULLISH DIVERGENCE: Price falling while DP shows sustained institutional accumulation."
        )
        print("    → Large players absorbing supply. Watch for reversal confirmation.")
    elif price_change_20d > 1.0 and cvd_sum_20d < 0 and structural_cvd_20d < 0:
        print(
            "⚠️  BEARISH DIVERGENCE: Price rising while DP shows sustained institutional distribution."
        )
        print("    → Large players unloading into retail strength. Watch for topping pattern.")
    elif price_change_20d < -1.0 and cvd_sum_20d < 0:
        print(
            "✅  CONFIRMED SELL PRESSURE: Price decline backed by institutional distribution in DP."
        )
    elif price_change_20d > 1.0 and cvd_sum_20d > 0:
        print("✅  CONFIRMED BUY PRESSURE: Price rise backed by institutional accumulation in DP.")
    else:
        print("➖  NO STRONG SIGNAL: Price and DP flows are not confirming each other clearly.")

    print("\n" + "=" * 125)
    print(f"📊 SESSION DETAIL — {ticker} (LAST 10 SESSIONS)")
    print("=" * 125)

    latest = df.tail(10).copy().sort_values("Date", ascending=False)
    latest["Date_Fmt"] = latest["Date"].dt.strftime("%Y-%m-%d")
    latest["Price_Fmt"] = latest["Price"].map(lambda x: f"${x:.2f}")
    latest["Intra_Fmt"] = (
        latest["DP_CVD_Intraday"].map(lambda x: f"{x:+,.0f}")
        if "DP_CVD_Intraday" in latest.columns
        else "n/a"
    )
    latest["Block_Fmt"] = (
        latest["DP_CVD_Block"].map(lambda x: f"{x:+,.0f}")
        if "DP_CVD_Block" in latest.columns
        else "n/a"
    )
    latest["CVD_20D_Fmt"] = latest["Rolling_20D_Weighted_CVD"].map(lambda x: f"{x:+,.0f}")
    latest["Dom_Fmt"] = latest["Rolling_5D_Dominance"].map(lambda x: f"{x:.1f}%")

    view_df = latest[
        [
            "Date_Fmt",
            "Price_Fmt",
            "Intra_Fmt",
            "Block_Fmt",
            "CVD_20D_Fmt",
            "Dom_Fmt",
            "Swing_Regime",
        ]
    ]
    view_df.columns = [
        "Session",
        "Price",
        "CVD Intraday",
        "CVD Block ★",
        "CVD 20D",
        "Dom 5D",
        "REGIME",
    ]

    print(view_df.to_string(index=False, justify="right"))
    print("-" * 125)
    print(
        "  ★ CVD Block = VWAP block crossings direction. Persistent negative = distribution. Persistent positive = accumulation."
    )

    plot_whale_cvd(df, ticker)


# --- 5. CHART ---
def _load_vp_bars(
    ticker: str,
    days: int = 30,
    bucket: float = 1.0,
) -> tuple[list, float] | tuple[None, None]:
    """
    Loads the last ``days`` EOD CSVs and returns Dark Pool Volume Profile bars.

    Runs synchronously — safe to call from matplotlib chart functions.
    Returns (None, None) on any failure so the chart renders without the VP panel.

    Args:
        ticker: Equity ticker symbol.
        days:   Number of most-recent trading-day CSVs to include.
        bucket: Price bin width in dollars.

    Returns:
        Tuple of (bars_list, poc_price) or (None, None) on failure.
    """
    try:
        from services.volume_profile_service import _compute

        payload = _compute(ticker, days, bucket, feed_dir=Path("dark_pool_feed"))
        return payload["bars"], payload["poc_price"]
    except Exception as exc:
        print(f"⚠️  Volume Profile skipped: {exc}")
        return None, None


def plot_whale_cvd(df: pd.DataFrame, ticker: str) -> None:
    """
    Renders a 4-panel Dark Pool chart:
        Panel 1: Cumulative Weighted CVD vs Public Price + EMA200
        Panel 2: Rolling 20D CVD (structural bias ribbon)
        Panel 3: Daily net CVD bars (buy/sell pressure)
        Panel 4 (right column): Dark Pool Volume Profile — horizontal VAP histogram

    Output saved to charts_whale/ directory.

    Args:
        df (pd.DataFrame): Merged analysis DataFrame.
        ticker (str): Stock ticker symbol.
    """
    try:
        from matplotlib.gridspec import GridSpec

        # ── Load Volume Profile data (best-effort — chart renders even on failure) ──
        vp_bars, vp_poc = _load_vp_bars(ticker, days=30, bucket=1.0)

        plt.style.use("dark_background")

        has_vp = vp_bars is not None and len(vp_bars) > 0

        if has_vp:
            fig = plt.figure(figsize=(19, 11), constrained_layout=True)
            gs = GridSpec(
                3,
                2,
                figure=fig,
                height_ratios=[3, 1, 1],
                width_ratios=[5, 1],
                hspace=0.05,
                wspace=0.04,
            )
            ax1 = fig.add_subplot(gs[0, 0])
            ax2 = fig.add_subplot(gs[1, 0], sharex=ax1)
            ax3 = fig.add_subplot(gs[2, 0], sharex=ax1)
            ax_vp = fig.add_subplot(gs[:, 1])
        else:
            fig, (ax1, ax2, ax3) = plt.subplots(
                3,
                1,
                figsize=(16, 11),
                gridspec_kw={"height_ratios": [3, 1, 1]},
                sharex=True,
                constrained_layout=True,
            )
            ax_vp = None

        dates = df["Date"]
        df["CVD_Zeroed"] = df["Cumulative_Weighted_CVD"] - df["Cumulative_Weighted_CVD"].iloc[0]

        # --- Panel 1: Cumulative CVD + Price + EMA200 ---
        ax1.plot(
            dates, df["CVD_Zeroed"], color="#00ffcc", linewidth=2, label="Cumulative Weighted CVD"
        )
        ax1.fill_between(
            dates, df["CVD_Zeroed"], 0, where=(df["CVD_Zeroed"] > 0), color="#00ffcc", alpha=0.12
        )
        ax1.fill_between(
            dates, df["CVD_Zeroed"], 0, where=(df["CVD_Zeroed"] < 0), color="#ff0044", alpha=0.12
        )
        ax1.axhline(0, color="white", linewidth=0.8, linestyle="--")
        ax1.set_ylabel("Cumulative CVD (institutional pressure)", color="#00ffcc")
        ax1.set_title(
            f"{ticker} — Institutional Dark Pool Flow  |  Tiered Weights ($10k–$5M+)  |  Flags: .X/.Z excluded",
            fontsize=13,
        )

        ax1_r = ax1.twinx()
        ax1_r.plot(
            dates, df["Price"], color="white", linewidth=1.5, alpha=0.9, label="Public Price"
        )
        ax1_r.plot(
            dates,
            df["EMA200"],
            color="#ffaa00",
            linewidth=1.0,
            alpha=0.7,
            linestyle="--",
            label="EMA200",
        )
        ax1_r.set_ylabel("Price ($)", color="white")

        lines_l, labels_l = ax1.get_legend_handles_labels()
        lines_r, labels_r = ax1_r.get_legend_handles_labels()
        ax1.legend(
            lines_l + lines_r, labels_l + labels_r, loc="upper left", framealpha=0.2, fontsize=9
        )

        # --- Panel 2: Rolling 20D CVD ribbon (structural bias) ---
        cvd_20d = df["Rolling_20D_Weighted_CVD"].fillna(0)
        ax2.fill_between(
            dates,
            cvd_20d,
            0,
            where=(cvd_20d > 0),
            color="#00ffcc",
            alpha=0.5,
            label="20D Structural Acc.",
        )
        ax2.fill_between(
            dates,
            cvd_20d,
            0,
            where=(cvd_20d < 0),
            color="#ff0044",
            alpha=0.5,
            label="20D Structural Dist.",
        )
        ax2.axhline(0, color="white", linewidth=0.5, linestyle="--")
        ax2.set_ylabel("Rolling 20D CVD", color="white", fontsize=9)
        ax2.legend(loc="upper left", framealpha=0.2, fontsize=8)

        # --- Panel 3: Daily net CVD bars ---
        colors = ["#00ffcc" if v > 0 else "#ff0044" for v in df["DP_Weighted_Net_CVD"]]
        ax3.bar(dates, df["DP_Weighted_Net_CVD"], color=colors, alpha=0.75)
        ax3.axhline(0, color="white", linewidth=0.5, linestyle="--")
        ax3.set_ylabel("Daily CVD", color="white", fontsize=9)

        ax3.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
        plt.xticks(rotation=45)

        # --- Panel 4 (right): Dark Pool Volume Profile ---
        if has_vp and ax_vp is not None and vp_bars is not None:
            _current_price = float(df["Price"].iloc[-1]) if not df.empty else None
            _draw_vp_panel(
                ax_vp, vp_bars, vp_poc, bucket=1.0, price_ax=ax1_r, current_price=_current_price
            )

        os.makedirs("charts_whale", exist_ok=True)
        current_time = datetime.datetime.now().strftime("%Y-%m-%d")
        filename = f"charts_whale/{ticker}_WHALE_CVD_{current_time}.png"
        plt.savefig(filename, dpi=300, bbox_inches="tight")
        print(f"✅ Chart saved: {filename}")
        plt.show()

    except Exception as e:
        print(f"❌ Chart rendering failed: {e}")


def _draw_vp_panel(
    ax_vp,
    bars: list,
    poc_price: float,
    bucket: float,
    price_ax,
    current_price: float | None = None,
) -> None:
    """
    Draws a horizontal Dark Pool Volume-at-Price histogram onto ``ax_vp``.

    Color logic (intuitive at a glance):
      - All bars: blue gradient — opacity proportional to dark pool volume intensity
        (brighter = more institutional activity at that price level)
      - POC bar: gold (#f59e0b) — hottest concentration zone, distinct from CVD cyan
      - Current price: white dashed "NOW" line — where price is relative to DP clusters

    The Y axis is aligned to the price range of ``price_ax`` so bars line up
    with the price line in Panel 1.

    Args:
        ax_vp:         Matplotlib axes to draw into (the right VP column).
        bars:          List of VolumeProfileBar dicts from _load_vp_bars().
        poc_price:     Price bucket with highest dark pool volume (Point of Control).
        bucket:        Price bin width used when computing the profile.
        price_ax:      The twinx price axes from Panel 1 — used to sync Y limits.
        current_price: Last closing price — drawn as a white "NOW" reference line.
    """
    sizes = [b["dp_size"] for b in bars]
    max_size = max(sizes) if sizes else 1

    for bar in bars:
        intensity = bar["dp_size"] / max_size  # 0.0 → 1.0

        if bar["is_poc"]:
            color = "#f59e0b"  # gold — POC, hottest DP concentration zone
            alpha = 1.0
        else:
            color = "#1d4ed8"  # blue — normal DP activity
            alpha = 0.25 + 0.65 * intensity  # dim bars = low vol, bright = high vol

        ax_vp.barh(
            bar["price"],
            bar["dp_size"],
            height=bucket * 0.82,
            color=color,
            alpha=alpha,
            align="edge",
        )

    # ── POC marker — gold dashed line + label centered inside the bar ────────
    poc_center = poc_price + bucket / 2
    poc_bar_size = next((b["dp_size"] for b in bars if b["is_poc"]), max_size)
    ax_vp.axhline(poc_center, color="#f59e0b", linewidth=1.2, linestyle="--", alpha=0.95)
    # Label sits in the middle of the gold bar — black text for contrast
    ax_vp.text(
        poc_bar_size * 0.5,
        poc_price + bucket * 0.41,
        f"POC ${poc_price:.0f}",
        color="black",
        fontsize=6,
        ha="center",
        va="center",
        fontweight="bold",
    )

    # ── Last Price — white line, label on left edge ───────────────────────────
    if current_price is not None:
        ax_vp.axhline(current_price, color="white", linewidth=1.1, linestyle="-", alpha=0.85)
        ax_vp.text(
            max_size * 0.02,
            current_price + bucket * 0.12,
            f"Last Price ${current_price:.2f}",
            color="white",
            fontsize=6,
            ha="left",
            va="bottom",
            fontweight="bold",
        )

    # ── Sync Y axis to price panel ────────────────────────────────────────────
    y_min, y_max = price_ax.get_ylim()
    ax_vp.set_ylim(y_min, y_max)

    # ── Formatting ────────────────────────────────────────────────────────────
    ax_vp.set_xlim(0, max_size * 1.18)
    ax_vp.set_facecolor("#0a0a0f")
    ax_vp.tick_params(axis="y", labelsize=6, labelcolor="#666677", length=2)
    ax_vp.tick_params(axis="x", labelbottom=False, length=0)
    ax_vp.set_title("DP Vol\n30d", fontsize=7, color="#666677", pad=4)
    ax_vp.spines["top"].set_visible(False)
    ax_vp.spines["right"].set_visible(False)
    ax_vp.spines["bottom"].set_visible(False)
    ax_vp.spines["left"].set_color("#333344")


# --- ENTRY POINT ---
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Whale Dark Pool Flow Tracker v2 — institutional signal, noise filtered"
    )
    parser.add_argument("ticker", nargs="?", help="Ticker symbol to analyze from the lake")
    parser.add_argument("--update_file", help="Path to new daily dark pool EOD CSV file")
    parser.add_argument(
        "--min_dom",
        type=float,
        default=15.0,
        help="Minimum DP dominance %% threshold (default: 15.0)",
    )

    args = parser.parse_args()

    if args.update_file:
        update_data_lake(args.update_file)

    if args.ticker:
        # Sanitize common input mistakes: "TICKER=NOW" → "NOW", "ticker=now" → "NOW"
        raw = args.ticker.strip()
        if "=" in raw:
            raw = raw.split("=", 1)[-1]
        analyze_quantamental_flow(raw.upper(), min_dom=args.min_dom)
