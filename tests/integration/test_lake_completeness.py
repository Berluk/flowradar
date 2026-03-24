"""
test_lake_completeness.py — Integration tests: CSV files vs Data Lake completeness.

Verifies that every CSV file present in dark_pool_feed/ has been correctly
ingested into the lakes. This is the PRIMARY data-integrity guardrail —
a missing session silently corrupts rolling 20D CVD and all regime signals.

Run modes:
    pytest tests/integration/              (uses --integration marker, skipped in unit CI)
    pytest tests/integration/ -m integration --no-header

Markers:
    @pytest.mark.integration — requires real dark_pool_feed/ and lake files on disk.
"""

import re
from pathlib import Path

import polars as pl
import pytest

# ---------------------------------------------------------------------------
# Resolve repo root regardless of CWD
# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "dark_pool_feed"

MAIN_LAKE = REPO_ROOT / "whale_pool_lake.parquet"
LEGACY_LAKE = REPO_ROOT / "whale_pool_lake_legacy.parquet"
BETA_LAKE = REPO_ROOT / "whale_pool_lake_beta.parquet"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
_DATE_PATTERN = re.compile(r"dp-eod-report-(\d{4}-\d{2}-\d{2})\.csv$")


def _csv_dates() -> list[str]:
    """
    Parses all dp-eod-report-YYYY-MM-DD.csv filenames and returns sorted dates.

    Returns:
        list[str]: Sorted list of date strings, e.g. ['2026-02-02', '2026-02-03', ...]
    """
    if not DATA_DIR.exists():
        return []
    dates = []
    for fname in sorted(DATA_DIR.iterdir()):
        m = _DATE_PATTERN.match(fname.name)
        if m:
            dates.append(m.group(1))
    return sorted(dates)


def _lake_dates(lake_path: Path) -> set[str]:
    """
    Reads unique dates from a Parquet lake file.

    Args:
        lake_path (Path): Path to the .parquet lake file.

    Returns:
        set[str]: Set of date strings present in the lake.
    """
    if not lake_path.exists():
        return set()
    try:
        df = pl.scan_parquet(lake_path).select("date").unique().collect()
        return set(df["date"].cast(pl.Utf8).to_list())
    except Exception:
        return set()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def csv_dates() -> list[str]:
    """All dates extracted from CSV filenames in dark_pool_feed/."""
    return _csv_dates()


@pytest.fixture(scope="module")
def main_lake_dates() -> set[str]:
    """All dates present in whale_pool_lake.parquet."""
    return _lake_dates(MAIN_LAKE)


@pytest.fixture(scope="module")
def legacy_lake_dates() -> set[str]:
    """All dates present in whale_pool_lake_legacy.parquet."""
    return _lake_dates(LEGACY_LAKE)


@pytest.fixture(scope="module")
def beta_lake_dates() -> set[str]:
    """All dates present in whale_pool_lake_beta.parquet."""
    return _lake_dates(BETA_LAKE)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
@pytest.mark.integration
class TestMainLakeCompleteness:
    """Checks that every CSV date is present in the MAIN whale lake."""

    def test_main_lake_exists(self) -> None:
        """whale_pool_lake.parquet must exist after any ingestion."""
        assert MAIN_LAKE.exists(), f"❌ Main lake not found: {MAIN_LAKE}\nRun: make build"

    def test_csv_files_found(self, csv_dates: list[str]) -> None:
        """At least one CSV file must exist in dark_pool_feed/."""
        assert len(csv_dates) > 0, (
            f"❌ No CSV files found in {DATA_DIR}\nExpected pattern: dp-eod-report-YYYY-MM-DD.csv"
        )

    def test_all_csv_dates_in_main_lake(
        self, csv_dates: list[str], main_lake_dates: set[str]
    ) -> None:
        """
        Every date from a CSV filename must have a corresponding row in the main lake.
        Missing dates = sessions that were not ingested (silent data corruption).
        """
        missing = sorted(set(csv_dates) - main_lake_dates)
        assert not missing, (
            f"❌ {len(missing)} CSV date(s) missing from whale_pool_lake.parquet:\n"
            + "\n".join(f"  • {d}" for d in missing)
            + "\n\nFix: make build  (re-ingests all CSVs)"
        )

    def test_main_lake_has_no_extra_phantom_dates(
        self, csv_dates: list[str], main_lake_dates: set[str]
    ) -> None:
        """
        Lake must not contain dates for which no source CSV exists.
        Phantom dates = corrupted or manually inserted rows.
        """
        phantom = sorted(main_lake_dates - set(csv_dates))
        assert not phantom, (
            f"⚠️  {len(phantom)} phantom date(s) in lake (no source CSV):\n"
            + "\n".join(f"  • {d}" for d in phantom)
        )

    def test_session_count_matches_csv_count(
        self, csv_dates: list[str], main_lake_dates: set[str]
    ) -> None:
        """
        Number of unique dates in lake must equal number of CSV files.
        Quick sanity check: 1 CSV = 1 trading session.
        """
        n_csv = len(csv_dates)
        n_lake = len(main_lake_dates)
        assert n_csv == n_lake, (
            f"❌ Session count mismatch: {n_csv} CSV files vs {n_lake} lake dates.\n"
            "Run test_all_csv_dates_in_main_lake for details."
        )


@pytest.mark.integration
class TestLegacyLakeCompleteness:
    """Checks that every CSV date is present in the LEGACY whale lake."""

    def test_legacy_lake_exists(self) -> None:
        """whale_pool_lake_legacy.parquet must exist after ingestion."""
        assert LEGACY_LAKE.exists(), f"❌ Legacy lake not found: {LEGACY_LAKE}\nRun: make buildall"

    def test_all_csv_dates_in_legacy_lake(
        self, csv_dates: list[str], legacy_lake_dates: set[str]
    ) -> None:
        """Every CSV date must appear in the legacy lake."""
        missing = sorted(set(csv_dates) - legacy_lake_dates)
        assert not missing, (
            f"❌ {len(missing)} CSV date(s) missing from whale_pool_lake_legacy.parquet:\n"
            + "\n".join(f"  • {d}" for d in missing)
            + "\n\nFix: make buildall"
        )


@pytest.mark.integration
class TestBetaLakeCompleteness:
    """Checks that every CSV date is present in the BETA whale lake."""

    def test_beta_lake_exists(self) -> None:
        """whale_pool_lake_beta.parquet must exist after ingestion."""
        assert BETA_LAKE.exists(), f"❌ Beta lake not found: {BETA_LAKE}\nRun: make buildall"

    def test_all_csv_dates_in_beta_lake(
        self, csv_dates: list[str], beta_lake_dates: set[str]
    ) -> None:
        """
        Every date from a CSV filename must have a corresponding row in the beta lake.
        stream_all_lakes() always ingests into all three lakes — a missing beta date
        means ingestion silently failed for the beta engine on that session.
        """
        missing = sorted(set(csv_dates) - beta_lake_dates)
        assert not missing, (
            f"❌ {len(missing)} CSV date(s) missing from whale_pool_lake_beta.parquet:\n"
            + "\n".join(f"  • {d}" for d in missing)
            + "\n\nFix: make buildall  (re-ingests all CSVs into all 3 lakes)"
        )

    def test_beta_lake_has_no_extra_phantom_dates(
        self, csv_dates: list[str], beta_lake_dates: set[str]
    ) -> None:
        """Beta lake must not contain dates for which no source CSV exists."""
        phantom = sorted(beta_lake_dates - set(csv_dates))
        assert not phantom, (
            f"⚠️  {len(phantom)} phantom date(s) in beta lake (no source CSV):\n"
            + "\n".join(f"  • {d}" for d in phantom)
        )

    def test_all_three_lakes_in_sync(
        self,
        main_lake_dates: set[str],
        legacy_lake_dates: set[str],
        beta_lake_dates: set[str],
    ) -> None:
        """
        Main, legacy, and beta lakes must cover exactly the same trading sessions.
        A mismatch means stream_all_lakes() partially failed or was bypassed —
        violating the universal ingestion invariant.
        """
        only_main = sorted(main_lake_dates - beta_lake_dates - legacy_lake_dates)
        only_legacy = sorted(legacy_lake_dates - main_lake_dates - beta_lake_dates)
        only_beta = sorted(beta_lake_dates - main_lake_dates - legacy_lake_dates)

        lines = []
        if only_main:
            lines.append(
                f"  In MAIN only ({len(only_main)}): "
                + ", ".join(only_main[:5])
                + ("..." if len(only_main) > 5 else "")
            )
        if only_legacy:
            lines.append(
                f"  In LEGACY only ({len(only_legacy)}): "
                + ", ".join(only_legacy[:5])
                + ("..." if len(only_legacy) > 5 else "")
            )
        if only_beta:
            lines.append(
                f"  In BETA only ({len(only_beta)}): "
                + ", ".join(only_beta[:5])
                + ("..." if len(only_beta) > 5 else "")
            )

        assert not lines, (
            "⚠️  Date mismatch across lakes — universal ingestion invariant violated:\n"
            + "\n".join(lines)
            + "\n\nFix: make buildall  (rebuilds all 3 lakes from same CSV set)"
        )
