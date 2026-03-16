import glob
import os
import argparse
import whale_pool_feed as wpf
import whale_pool_feed_legacy as wpf_legacy
import whale_pool_feed_beta as wpf_beta
from lake_integrity import run_integrity_checks

# Folder containing raw CSV files from Unusual Whales
DATA_DIR = "dark_pool_feed"


def _get_sorted_files() -> list[str]:
    """Returns chronologically sorted list of all CSV files in DATA_DIR."""
    pattern = os.path.join(DATA_DIR, "dp-eod-report-*.csv")
    files = sorted(glob.glob(pattern))
    if not files:
        print(f"❌ No files found matching pattern: {pattern}")
    return files


def bulk_load_main() -> None:
    """
    Loads all CSV files into the MAIN lake (whale_pool_lake.parquet).
    Dual-stream ingestion: Intraday CVD + Block VWAP CVD.
    Used by: make build
    """
    files = _get_sorted_files()
    if not files:
        return

    print(f"🚀 Found {len(files)} CSV file(s). Loading into main lake (dual-stream)...")

    for i, file in enumerate(files, 1):
        print(f"\n{'='*50}")
        print(f"⏳ [{i}/{len(files)}] {os.path.basename(file)}")
        print("="*50)
        wpf.update_data_lake(file)

    print("\n✅ Bulk import complete! whale_pool_lake.parquet updated.")
    run_integrity_checks(verbose=True)


def bulk_load_beta() -> None:
    """
    Loads all CSV files into the BETA lake (whale_pool_lake_beta.parquet).
    Identical ingestion schema to main — ADV log-scaled noise floor at analysis time.
    Used by: make buildbeta
    """
    files = _get_sorted_files()
    if not files:
        return

    print(f"🚀 Found {len(files)} CSV file(s). Loading into BETA lake...")

    for i, file in enumerate(files, 1):
        print(f"\n{'='*50}")
        print(f"⏳ [{i}/{len(files)}] {os.path.basename(file)}")
        print("="*50)
        wpf_beta.update_data_lake_beta(file)

    print("\n✅ Beta bulk import complete! whale_pool_lake_beta.parquet updated.")


def bulk_load_all() -> None:
    """
    Loads all CSV files into ALL active lakes:
        1. whale_pool_lake.parquet          (main dual-stream)
        2. whale_pool_lake_legacy.parquet   (legacy weighted CVD)
        3. whale_pool_lake_beta.parquet     (beta — ADV log-scaled floor)
    Used by: make buildall
    """
    files = _get_sorted_files()
    if not files:
        return

    print(f"🚀 Found {len(files)} CSV file(s). Loading into ALL lakes...")

    for i, file in enumerate(files, 1):
        print(f"\n{'='*50}")
        print(f"⏳ [{i}/{len(files)}] {os.path.basename(file)}")
        print("="*50)

        print("👉 Step 1/3: whale_pool_lake (dual-stream VWAP — main)...")
        wpf.update_data_lake(file)

        print("👉 Step 2/3: whale_pool_lake_legacy (weighted CVD — legacy)...")
        wpf_legacy.update_data_lake(file)

        print("👉 Step 3/3: whale_pool_lake_beta (ADV log-scaled — beta)...")
        wpf_beta.update_data_lake_beta(file)

    print("\n✅ Bulk import complete! All 3 lakes updated.")
    run_integrity_checks(verbose=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Bulk CSV ingestion into Dark Pool data lakes."
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Load into ALL lakes (main + legacy + beta)",
    )
    parser.add_argument(
        "--beta",
        action="store_true",
        help="Load into BETA lake only (whale_pool_lake_beta.parquet)",
    )
    args = parser.parse_args()

    if args.all:
        bulk_load_all()
    elif args.beta:
        bulk_load_beta()
    else:
        bulk_load_main()
