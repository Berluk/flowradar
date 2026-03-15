import os
import logging
from pathlib import Path
from collections import defaultdict
from typing import List, Dict

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

def cleanup_charts(charts_dir: str, max_files_per_ticker: int = 2) -> None:
    """
    Scans the specified directory and removes older charts for each ticker,
    keeping only the 'max_files_per_ticker' most recent files.
    """
    dir_path = Path(charts_dir)

    if not dir_path.exists():
        logger.warning(f"Directory {charts_dir} does not exist. Skipping.")
        return

    # Dictionary to group files by ticker
    ticker_files: Dict[str, List[Path]] = defaultdict(list)

    # Iterate over all png files
    for file_path in dir_path.glob("*.png"):
        if not file_path.is_file():
            continue

        try:
            filename = file_path.name
            parts = filename.split('_')

            # Validation to ensure we have at least Ticker and Date part
            if len(parts) < 2:
                continue

            ticker = parts[0]
            ticker_files[ticker].append(file_path)

        except Exception as e:
            logger.error(f"Error processing filename {file_path.name}: {e}")

    # Process each ticker
    files_deleted_count = 0

    for ticker, files in ticker_files.items():
        if len(files) > max_files_per_ticker:
            # Sort files by name
            files.sort(key=lambda p: p.name)

            num_to_delete = len(files) - max_files_per_ticker
            files_to_delete = files[:num_to_delete]

            logger.info(f"[{charts_dir}] Processing {ticker}: found {len(files)} files. Keeping the most recent.")

            for file_to_remove in files_to_delete:
                try:
                    os.remove(file_to_remove)
                    logger.info(f"[{charts_dir}] Removed old chart: {file_to_remove.name}")
                    files_deleted_count += 1
                except OSError as e:
                    logger.error(f"Failed to remove {file_to_remove.name}: {e}")

    if files_deleted_count == 0:
        logger.info(f"[{charts_dir}] No files required removal.")
    else:
        logger.info(f"[{charts_dir}] Cleanup complete. Removed: {files_deleted_count} file(s).")

if __name__ == "__main__":
    # Chart directories and per-ticker limits:
    #   charts_whale        — whale_pool_feed.py (main dual-stream)
    #   charts_whale_legacy — whale_pool_feed_legacy.py (legacy v1)
    directories_to_clean = [
        ("charts_whale",        2),
        ("charts_whale_legacy", 2),
    ]

    for directory, max_files in directories_to_clean:
        logger.info(f"\n--- Scanning directory: {directory} (max {max_files} per ticker) ---")
        cleanup_charts(charts_dir=directory, max_files_per_ticker=max_files)
