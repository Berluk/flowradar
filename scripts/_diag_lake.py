"""Temporary diagnostic script — lake vs CSV diff."""

import re
from pathlib import Path

import polars as pl

REPO = Path(__file__).resolve().parents[1]
DATA_DIR = REPO / "dark_pool_feed"
MAIN_LAKE = REPO / "whale_pool_lake.parquet"
BETA_LAKE = REPO / "whale_pool_lake_beta.parquet"

pattern = re.compile(r"dp-eod-report-(\d{4}-\d{2}-\d{2})\.csv$")
csv_dates = sorted(m.group(1) for f in DATA_DIR.iterdir() if (m := pattern.match(f.name)))

main_df = pl.scan_parquet(MAIN_LAKE).select("date").unique().collect()
main_dates = set(main_df["date"].cast(pl.Utf8).to_list())

beta_df = pl.scan_parquet(BETA_LAKE).select("date").unique().collect()
beta_dates = set(beta_df["date"].cast(pl.Utf8).to_list())

print(f"CSV files:         {len(csv_dates)}")
print(f"Main lake dates:   {len(main_dates)}")
print(f"Beta lake dates:   {len(beta_dates)}")

phantom = sorted(main_dates - set(csv_dates))
missing = sorted(set(csv_dates) - main_dates)
only_main = sorted(main_dates - beta_dates)
only_beta = sorted(beta_dates - main_dates)

print(f"\nPhantom dates (in main lake, no CSV):  {phantom}")
print(f"Missing dates  (CSV, not in main lake): {missing}")
print(f"Only in MAIN lake: {only_main}")
print(f"Only in BETA lake: {only_beta}")
print(f"\nCSV dates    (last 5): {csv_dates[-5:]}")
print(f"Main dates   (last 5): {sorted(main_dates)[-5:]}")
print(f"Beta dates   (last 5): {sorted(beta_dates)[-5:]}")
