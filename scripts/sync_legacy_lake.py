"""
sync_legacy_lake.py — Syncs legacy lake with any CSV dates present in main lake but missing from legacy.

Usage:
    python scripts/sync_legacy_lake.py              # dry-run
    python scripts/sync_legacy_lake.py --apply      # apply ingestion
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import polars as pl

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "dark_pool_feed"
MAIN_LAKE = REPO_ROOT / "whale_pool_lake.parquet"
LEGACY_LAKE = REPO_ROOT / "whale_pool_lake_legacy.parquet"

_DATE_PATTERN = re.compile(r"dp-eod-report-(\d{4}-\d{2}-\d{2})\.csv$")


def _csv_map() -> dict[str, Path]:
    """Returns {date_str: csv_path} for all files in dark_pool_feed/."""
    result = {}
    for f in DATA_DIR.iterdir():
        m = _DATE_PATTERN.match(f.name)
        if m:
            result[m.group(1)] = f
    return result


def _lake_dates(lake_path: Path) -> set[str]:
    if not lake_path.exists():
        return set()
    df = pl.scan_parquet(lake_path).select("date").unique().collect()
    return set(df["date"].cast(pl.Utf8).to_list())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.show = lambda: None  # type: ignore[assignment]

    sys.path.insert(0, str(REPO_ROOT))
    import whale_pool_feed_legacy as _legacy

    csv_map = _csv_map()
    legacy_dates = _lake_dates(LEGACY_LAKE)
    missing = sorted(set(csv_map) - legacy_dates)

    if not missing:
        print("✅ Legacy lake is already in sync — nothing to do.")
        sys.exit(0)

    print(f"{'[DRY-RUN] ' if not args.apply else ''}Missing from legacy lake: {missing}")

    if not args.apply:
        print("\nPass --apply to ingest the missing CSV(s) into legacy lake.")
        sys.exit(0)

    for date_str in missing:
        csv_path = csv_map[date_str]
        print(f"\n📥 Ingesting {csv_path.name} → legacy lake...")
        _legacy.update_data_lake(str(csv_path))

    final = _lake_dates(LEGACY_LAKE)
    still_missing = sorted(set(csv_map) - final)
    if still_missing:
        print(f"\n❌ Still missing after sync: {still_missing}")
        sys.exit(1)
    else:
        print(f"\n✅ Legacy lake synced. Dates: {len(final)}")


if __name__ == "__main__":
    main()
