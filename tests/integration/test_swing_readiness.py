"""
test_swing_readiness.py — Integration tests: OI Swing Scanner post-upload readiness.

After uploading chain-oi-changes-YYYY-MM-DD.csv to chain_oi_feed/, these tests
verify the application is ready for swing analysis:

    Feed checks (TestSwingFeedReadiness):
        - chain_oi_feed/ directory exists with at least one CSV
        - Latest OI CSV is not stale (warn if > 7 calendar days old)
        - Latest OI CSV date matches latest dark_pool_feed/ date (feeds in sync)

    Scanner checks (TestSwingScannerReadiness):
        - Latest OI CSV is readable and non-empty
        - scan_oi_anomalies() completes without raising an exception
        - Scanner output has the correct output schema (_OUTPUT_COLUMNS)
        - scan_date in output matches the filename date
        - scan_summary() returns a valid dict with all required keys
        - Swing scan date matches the latest dark pool feed date

Run with:
    pytest tests/integration/ -m integration -v --tb=short
    make check-after-upload

Markers:
    @pytest.mark.integration — requires real chain_oi_feed/ files on disk.
"""

from __future__ import annotations

import datetime
import re
import warnings
from pathlib import Path

import polars as pl
import pytest

import oi_swing_scanner as scanner

# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[2]
OI_FEED_DIR = REPO_ROOT / "chain_oi_feed"
DP_FEED_DIR = REPO_ROOT / "dark_pool_feed"

_OI_CSV_PATTERN = re.compile(r"chain-oi-changes-(\d{4}-\d{2}-\d{2})\.csv$")
_DP_CSV_PATTERN = re.compile(r"dp-eod-report-(\d{4}-\d{2}-\d{2})\.csv$")

# Maximum calendar days allowed before raising a stale-feed warning.
MAX_STALE_DAYS = 7


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _latest_csv_date(directory: Path, pattern: re.Pattern) -> str | None:
    """
    Finds the latest date from CSV filenames matching the given pattern.

    Args:
        directory (Path): Directory to search.
        pattern (re.Pattern): Compiled regex with one capture group for YYYY-MM-DD.

    Returns:
        str | None: Latest ISO date string, or None if no matching files exist.
    """
    if not directory.exists():
        return None
    dates = []
    for f in directory.iterdir():
        m = pattern.match(f.name)
        if m:
            dates.append(m.group(1))
    return max(dates) if dates else None


def _latest_oi_csv_path() -> Path | None:
    """
    Returns the absolute Path to the latest chain-oi-changes CSV, or None.

    Returns:
        Path | None: Path object for the latest OI CSV, or None if not found.
    """
    latest_date = _latest_csv_date(OI_FEED_DIR, _OI_CSV_PATTERN)
    if not latest_date:
        return None
    return OI_FEED_DIR / f"chain-oi-changes-{latest_date}.csv"


# ---------------------------------------------------------------------------
# Tests — feed readiness
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestSwingFeedReadiness:
    """Verifies chain_oi_feed/ has valid data for the swing scanner to operate."""

    def test_oi_feed_directory_exists(self) -> None:
        """chain_oi_feed/ directory must exist on disk."""
        assert OI_FEED_DIR.exists(), (
            f"❌ OI feed directory not found: {OI_FEED_DIR}\n"
            "Upload a chain-oi-changes-YYYY-MM-DD.csv to proceed."
        )

    def test_oi_feed_has_at_least_one_csv(self) -> None:
        """At least one chain-oi-changes-YYYY-MM-DD.csv file must be present."""
        latest = _latest_csv_date(OI_FEED_DIR, _OI_CSV_PATTERN)
        assert latest is not None, (
            f"❌ No OI chain CSV files found in {OI_FEED_DIR}\n"
            "Expected filename pattern: chain-oi-changes-YYYY-MM-DD.csv"
        )

    def test_latest_oi_csv_not_stale(self) -> None:
        """
        Latest OI CSV should not be more than MAX_STALE_DAYS calendar days old.

        Emits a UserWarning rather than failing — on weekends and holidays the
        feed legitimately lags by up to 3 days.  Anything over 7 days is
        suspicious and should prompt a manual check.
        """
        latest = _latest_csv_date(OI_FEED_DIR, _OI_CSV_PATTERN)
        if not latest:
            pytest.skip("No OI CSV files found")

        today = datetime.date.today()
        latest_date = datetime.date.fromisoformat(latest)
        days_stale = (today - latest_date).days

        if days_stale > MAX_STALE_DAYS:
            warnings.warn(
                f"⚠️  OI chain feed is {days_stale} days stale — latest file: {latest}.\n"
                "Upload a newer chain-oi-changes-YYYY-MM-DD.csv to refresh the swing scanner.",
                UserWarning,
                stacklevel=2,
            )

    def test_oi_feed_in_sync_with_dp_feed(self) -> None:
        """
        Latest chain-oi-changes date must equal the latest dp-eod-report date.

        A mismatch means the whale (dark pool) and swing (OI chain) feeds are
        operating on different trading sessions — confluence analysis is invalid.
        """
        latest_oi = _latest_csv_date(OI_FEED_DIR, _OI_CSV_PATTERN)
        latest_dp = _latest_csv_date(DP_FEED_DIR, _DP_CSV_PATTERN)

        if not latest_oi or not latest_dp:
            pytest.skip("Cannot compare — one or both feed directories are empty")

        assert latest_oi == latest_dp, (
            f"❌ Feed date mismatch:\n"
            f"  dark_pool_feed (Whale) latest : {latest_dp}\n"
            f"  chain_oi_feed  (Swing) latest : {latest_oi}\n"
            "Upload the missing file to synchronize both feeds."
        )


# ---------------------------------------------------------------------------
# Tests — scanner readiness
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestSwingScannerReadiness:
    """Verifies the OI swing scanner can successfully process the latest CSV."""

    def test_latest_oi_csv_is_readable(self) -> None:
        """Latest OI CSV must exist on disk and have non-zero file size."""
        csv_path = _latest_oi_csv_path()
        if csv_path is None:
            pytest.skip("No OI CSV files found")

        assert csv_path.exists(), f"❌ OI CSV not found at expected path: {csv_path}"
        size = csv_path.stat().st_size
        assert size > 0, f"❌ OI CSV is empty (0 bytes): {csv_path}"

    def test_scanner_runs_without_error(self) -> None:
        """
        scan_oi_anomalies() must complete without raising an exception.

        An empty DataFrame (0 setups) is a valid result — it means no contracts
        qualified for the mid-term anomaly criteria on that session.
        """
        csv_path = _latest_oi_csv_path()
        if csv_path is None:
            pytest.skip("No OI CSV files found")

        result = scanner.scan_oi_anomalies(str(csv_path))
        assert isinstance(result, pl.DataFrame), (
            f"❌ scan_oi_anomalies() returned {type(result)} instead of pl.DataFrame"
        )

    def test_scanner_output_has_correct_schema(self) -> None:
        """
        All columns defined in oi_swing_scanner._OUTPUT_COLUMNS must be present
        in the result, even when the DataFrame is empty (0 qualified setups).
        """
        csv_path = _latest_oi_csv_path()
        if csv_path is None:
            pytest.skip("No OI CSV files found")

        result = scanner.scan_oi_anomalies(str(csv_path))
        missing_cols = [c for c in scanner._OUTPUT_COLUMNS if c not in result.columns]
        assert not missing_cols, (
            "❌ Scanner output is missing expected columns:\n"
            + "\n".join(f"  • {c}" for c in missing_cols)
            + "\n\nCheck _OUTPUT_COLUMNS in oi_swing_scanner.py."
        )

    def test_scanner_returns_correct_scan_date(self) -> None:
        """
        scan_date column in every output row must match the CSV filename date.
        A mismatch means _parse_scan_date() fell back to an unexpected value.
        """
        csv_path = _latest_oi_csv_path()
        if csv_path is None:
            pytest.skip("No OI CSV files found")

        expected_date = _latest_csv_date(OI_FEED_DIR, _OI_CSV_PATTERN)
        result = scanner.scan_oi_anomalies(str(csv_path))

        if result.is_empty():
            pytest.skip("Scanner returned 0 setups — cannot check scan_date column value")

        actual_dates = result["scan_date"].unique().to_list()
        assert actual_dates == [expected_date], (
            f"❌ scan_date values in output: {actual_dates}\n"
            f"   Expected                  : [{expected_date}]"
        )

    def test_scan_summary_is_valid(self) -> None:
        """
        scan_summary() must return a dict containing all required keys.
        Missing keys indicate a breaking API change in the scanner.
        """
        csv_path = _latest_oi_csv_path()
        if csv_path is None:
            pytest.skip("No OI CSV files found")

        result = scanner.scan_oi_anomalies(str(csv_path))
        summary = scanner.scan_summary(result)

        required_keys = [
            "total_setups",
            "scan_date",
            "by_spike_tier",
            "by_option_type",
            "by_directional_bias",
            "near_earnings_count",
            "etf_count",
            "bullish_calls",
            "bearish_puts",
        ]
        missing_keys = [k for k in required_keys if k not in summary]
        assert not missing_keys, (
            f"❌ scan_summary() is missing keys: {missing_keys}\n"
            "Check scan_summary() return dict in oi_swing_scanner.py."
        )

    def test_scan_date_matches_latest_dp_feed(self) -> None:
        """
        Swing scan_date must match the latest dark pool feed date.

        If they differ, whale and swing scanners are analyzing different trading
        sessions — any confluence signal between them is invalid.
        """
        csv_path = _latest_oi_csv_path()
        if csv_path is None:
            pytest.skip("No OI CSV files found")

        latest_dp = _latest_csv_date(DP_FEED_DIR, _DP_CSV_PATTERN)
        if not latest_dp:
            pytest.skip("No dark pool CSV files found")

        result = scanner.scan_oi_anomalies(str(csv_path))
        summary = scanner.scan_summary(result)
        scan_date = summary.get("scan_date")

        assert scan_date == latest_dp, (
            f"❌ Session mismatch — application is NOT ready:\n"
            f"  Swing scan date           : {scan_date}\n"
            f"  Dark pool feed latest date: {latest_dp}\n"
            "Upload the missing OI chain CSV to match the whale feed."
        )
