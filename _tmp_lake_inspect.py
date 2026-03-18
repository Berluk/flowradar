import polars as pl
import sys
sys.path.insert(0, ".")

df = pl.read_parquet("whale_pool_lake.parquet")

sessions_per_ticker = (
    df.group_by("ticker")
    .agg(pl.len().alias("sessions"), pl.col("date").max().alias("last_date"))
    .sort("sessions", descending=True)
)
print("Max sessions per ticker:", sessions_per_ticker["sessions"].max())
print("Min sessions per ticker:", sessions_per_ticker["sessions"].min())
print("Tickers >= 10 sessions:", sessions_per_ticker.filter(pl.col("sessions") >= 10).height)
print("Total unique tickers:", df["ticker"].n_unique())
print("date dtype:", df["date"].dtype)
print("date samples:", df["date"].head(3).to_list())

from oi_swing_scanner import scan_oi_anomalies

oi_df = scan_oi_anomalies("chain_oi_feed/chain-oi-changes-2026-03-16.csv")
oi_tickers = set(oi_df["underlying_symbol"].to_list())
lake_tickers = set(df["ticker"].to_list())
overlap = oi_tickers & lake_tickers
print(f"\nOI unique tickers: {len(oi_tickers)}")
print(f"Found in lake:     {len(overlap)} / {len(oi_tickers)}")
print(f"NOT in lake:       {sorted(oi_tickers - lake_tickers)}")

# Show what DP columns look like for TSLA in last 10 sessions
sample = (
    df.filter(pl.col("ticker") == "TSLA")
    .sort("date", descending=True)
    .head(10)
    .select(["ticker", "date", "DP_Weighted_Net_CVD", "DP_CVD_Block", "DP_Total_Vol_Raw"])
)
print("\nTSLA last 10 sessions in lake:")
print(sample)

