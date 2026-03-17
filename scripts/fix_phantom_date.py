"""
fix_phantom_date.py — One-shot script to remove phantom dates from whale lakes.

A phantom date exists in the lake but has no corresponding source CSV in
dark_pool_feed/. This causes lake-completeness integrity checks to fail.

Usage:
    python scripts/fix_phantom_date.py              # dry-run (no changes)
    python scripts/fix_phantom_date.py --apply      # apply fix + create backup

Root cause:
    CSV files uploaded via the FE were previously not persisted to dark_pool_feed/.
    Fixed in lake.py → _persist_csv_to_feed_dir().

    Run this script ONCE to clean the existing phantom, then re-upload the
    missing CSV through the FE to restore both data and source file.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

import polars as pl

# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "dark_pool_feed"
MAIN_LAKE = REPO_ROOT / "whale_pool_lake.parquet"
LEGACY_LAKE = REPO_ROOT / "whale_pool_lake_legacy.parquet"
BACKUP_DIR = REPO_ROOT / "backups"

_DATE_PATTERN = re.compile(r"dp-eod-report-(\d{4}-\d{2}-\d{2})\.csv$")


def _csv_dates() -> set[str]:
    """Returns the set of dates present in dark_pool_feed/ CSV filenames."""
    if not DATA_DIR.exists():
        return set()
    return {
        m.group(1)
        for f in DATA_DIR.iterdir()
        if (m := _DATE_PATTERN.match(f.name))
    }


def _lake_dates(lake_path: Path) -> set[str]:
    """Returns all unique date strings present in a Parquet lake."""
    if not lake_path.exists():
        return set()
    try:
        df = pl.scan_parquet(lake_path).select("date").unique().collect()
        return set(df["date"].cast(pl.Utf8).to_list())
    except Exception as exc:
        print(f"❌ Failed to read {lake_path.name}: {exc}")
        return set()


def _backup(lake_path: Path) -> Path:
    """Creates a timestamped backup of a lake file. Returns backup path."""
    BACKUP_DIR.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = BACKUP_DIR / f"{lake_path.stem}_phantom_fix_{ts}.parquet"
    shutil.copy2(lake_path, dest)
    return dest


def _remove_dates(lake_path: Path, dates_to_remove: set[str], apply: bool) -> None:
    """
    Removes all rows matching phantom dates from a lake file.

    Args:
        lake_path (Path): Target lake file.
        dates_to_remove (set[str]): Dates to drop.
        apply (bool): If False, only prints what would be done.
    """
    if not lake_path.exists() or not dates_to_remove:
        return

    df = pl.read_parquet(lake_path)
    before = len(df.select("date").unique())

    df_clean = df.filter(~pl.col("date").cast(pl.Utf8).is_in(list(dates_to_remove)))
    after = len(df_clean.select("date").unique())

    removed_rows = len(df) - len(df_clean)
    print(
        f"  {'[DRY-RUN] ' if not apply else ''}  {lake_path.name}: "
        f"{before} → {after} dates, {removed_rows} rows removed"
        f" ({', '.join(sorted(dates_to_remove))})"
    )

    if apply:
        backup_path = _backup(lake_path)
        print(f"  🛡️  Backup: {backup_path}")
        df_clean.write_parquet(lake_path)
        print(f"  ✅ {lake_path.name} cleaned.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply the fix. Without this flag the script runs in dry-run mode.",
    )
    args = parser.parse_args()

    csv_dates = _csv_dates()
    main_dates = _lake_dates(MAIN_LAKE)
    legacy_dates = _lake_dates(LEGACY_LAKE)

    main_phantoms = main_dates - csv_dates
    legacy_phantoms = legacy_dates - csv_dates

    print("=" * 60)
    print(f"CSV files:         {len(csv_dates)}")
    print(f"Main lake dates:   {len(main_dates)}")
    print(f"Legacy lake dates: {len(legacy_dates)}")
    print(f"Main phantoms:     {sorted(main_phantoms)}")
    print(f"Legacy phantoms:   {sorted(legacy_phantoms)}")
    print("=" * 60)

    if not main_phantoms and not legacy_phantoms:
        print("✅ No phantom dates found — lakes are clean.")
        sys.exit(0)

    if not args.apply:
        print("\n⚠️  DRY-RUN mode. Pass --apply to actually remove phantom dates.")
        print("   After cleanup, re-upload the missing CSV via the FE to restore data.")

    if main_phantoms:
        print("\n[MAIN lake]")
        _remove_dates(MAIN_LAKE, main_phantoms, apply=args.apply)

    if legacy_phantoms:
        print("\n[LEGACY lake]")
        _remove_dates(LEGACY_LAKE, legacy_phantoms, apply=args.apply)

    if args.apply:
        print(
            "\n📋 Next step: re-upload the missing CSV(s) via the FE to restore "
            "ingested data AND anchor the source file in dark_pool_feed/."
        )
    print()


if __name__ == "__main__":
    main()

