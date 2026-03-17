"""Temporary diagnostic script — lake vs CSV diff."""
import polars as pl
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DATA_DIR = REPO / "dark_pool_feed"
MAIN_LAKE = REPO / "whale_pool_lake.parquet"
LEGACY_LAKE = REPO / "whale_pool_lake_legacy.parquet"

pattern = re.compile(r"dp-eod-report-(\d{4}-\d{2}-\d{2})\.csv$")
csv_dates = sorted(m.group(1) for f in DATA_DIR.iterdir() if (m := pattern.match(f.name)))

main_df = pl.scan_parquet(MAIN_LAKE).select("date").unique().collect()
main_dates = set(main_df["date"].cast(pl.Utf8).to_list())

legacy_df = pl.scan_parquet(LEGACY_LAKE).select("date").unique().collect()
legacy_dates = set(legacy_df["date"].cast(pl.Utf8).to_list())

print(f"CSV files:          {len(csv_dates)}")
print(f"Main lake dates:    {len(main_dates)}")
print(f"Legacy lake dates:  {len(legacy_dates)}")

phantom   = sorted(main_dates - set(csv_dates))
missing   = sorted(set(csv_dates) - main_dates)
only_main = sorted(main_dates - legacy_dates)
only_legacy = sorted(legacy_dates - main_dates)

print(f"\nPhantom dates (in main lake, no CSV):  {phantom}")
print(f"Missing dates  (CSV, not in main lake): {missing}")
print(f"Only in MAIN lake:   {only_main}")
print(f"Only in LEGACY lake: {only_legacy}")
print(f"\nCSV dates    (last 5): {csv_dates[-5:]}")
print(f"Main dates   (last 5): {sorted(main_dates)[-5:]}")
print(f"Legacy dates (last 5): {sorted(legacy_dates)[-5:]}")

