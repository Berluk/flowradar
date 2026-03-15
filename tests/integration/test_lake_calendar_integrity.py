"""
test_lake_calendar_integrity.py — Integration tests: trading calendar continuity.

Detects "holes" in the lake timeline — days where data should exist (trading day)
but is absent. A gap > 3 calendar days between consecutive lake dates is suspicious
(weekends = 2 days max, Monday holiday = 3 days max; >3 = likely missing session).

This is critical for rolling 20D CVD accuracy: a missing session causes the window
to silently shrink, producing a weaker or inverted signal.

Markers:
    @pytest.mark.integration — requires real lake files on disk.
"""

from __future__ import annotations

import datetime
from pathlib import Path

import polars as pl
import pytest

# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[2]
MAIN_LAKE = REPO_ROOT / "whale_pool_lake.parquet"
LEGACY_LAKE = REPO_ROOT / "whale_pool_lake_legacy.parquet"

# Max calendar days allowed between consecutive trading sessions.
# Standard: Fri→Mon = 3. US holiday Monday = 3. Two consecutive holidays rare = 4.
# We use 4 to avoid false positives on long weekends.
MAX_GAP_DAYS = 4


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------
def _sorted_unique_dates(lake_path: Path) -> list[datetime.date]:
    """
    Reads unique dates from a Parquet lake, returns sorted list of date objects.

    Args:
        lake_path (Path): Path to the .parquet lake file.

    Returns:
        list[datetime.date]: Sorted list of trading dates in the lake.
    """
    if not lake_path.exists():
        return []
    try:
        df = (
            pl.scan_parquet(lake_path)
            .select("date")
            .unique()
            .collect()
        )
        raw = df["date"].cast(pl.Utf8).to_list()
        dates = []
        for d in raw:
            try:
                dates.append(datetime.date.fromisoformat(str(d)[:10]))
            except ValueError:
                pass
        return sorted(dates)
    except Exception:
        return []


def _find_gaps(dates: list[datetime.date], max_gap: int = MAX_GAP_DAYS) -> list[dict]:
    """
    Finds consecutive date pairs with a gap larger than max_gap calendar days.

    Args:
        dates (list[datetime.date]): Sorted list of trading dates.
        max_gap (int): Maximum allowed gap in calendar days.

    Returns:
        list[dict]: Each dict has keys: 'from', 'to', 'gap_days'.
    """
    gaps = []
    for i in range(1, len(dates)):
        delta = (dates[i] - dates[i - 1]).days
        if delta > max_gap:
            gaps.append({
                "from": dates[i - 1].isoformat(),
                "to": dates[i].isoformat(),
                "gap_days": delta,
            })
    return gaps


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
@pytest.mark.integration
class TestMainLakeCalendar:
    """Verifies temporal continuity of the MAIN whale lake."""

    def test_main_lake_has_dates(self) -> None:
        """Lake must contain at least one date after ingestion."""
        dates = _sorted_unique_dates(MAIN_LAKE)
        assert len(dates) > 0, f"❌ No dates found in {MAIN_LAKE}"

    def test_no_suspicious_gaps_in_main_lake(self) -> None:
        """
        No gap between consecutive trading sessions should exceed MAX_GAP_DAYS.
        A gap > 4 calendar days almost certainly means a missing session file.
        This directly corrupts rolling 20D CVD calculations.
        """
        dates = _sorted_unique_dates(MAIN_LAKE)
        if len(dates) < 2:
            pytest.skip("Not enough dates to check gaps (need ≥ 2)")

        gaps = _find_gaps(dates)
        if gaps:
            report_lines = [
                f"  • {g['from']} → {g['to']}  ({g['gap_days']} calendar days)"
                for g in gaps
            ]
            pytest.fail(
                f"❌ {len(gaps)} suspicious gap(s) in whale_pool_lake.parquet "
                f"(> {MAX_GAP_DAYS} calendar days):\n"
                + "\n".join(report_lines)
                + "\n\nPossibly missing CSV files. Check dark_pool_feed/ directory."
            )

    def test_main_lake_date_range_is_sane(self) -> None:
        """
        Earliest date must not be in the future.
        Latest date must not be more than 7 days in the past (stale data warning).
        """
        dates = _sorted_unique_dates(MAIN_LAKE)
        if not dates:
            pytest.skip("No dates in lake")

        today = datetime.date.today()
        oldest = dates[0]
        newest = dates[-1]

        assert oldest <= today, f"❌ Oldest date {oldest} is in the future — data corruption"

        days_stale = (today - newest).days
        # Warn but don't fail — on weekends/holidays lake legitimately lags
        if days_stale > 7:
            pytest.warns(
                UserWarning,
                match=f"Lake data is {days_stale} days stale",
            )


@pytest.mark.integration
class TestLegacyLakeCalendar:
    """Verifies temporal continuity of the LEGACY whale lake."""

    def test_no_suspicious_gaps_in_legacy_lake(self) -> None:
        """No gap between consecutive sessions should exceed MAX_GAP_DAYS."""
        dates = _sorted_unique_dates(LEGACY_LAKE)
        if len(dates) < 2:
            pytest.skip("Not enough dates in legacy lake (need ≥ 2)")

        gaps = _find_gaps(dates)
        if gaps:
            report_lines = [
                f"  • {g['from']} → {g['to']}  ({g['gap_days']} calendar days)"
                for g in gaps
            ]
            pytest.fail(
                f"❌ {len(gaps)} suspicious gap(s) in whale_pool_lake_legacy.parquet:\n"
                + "\n".join(report_lines)
            )

    def test_main_and_legacy_have_same_date_range(self) -> None:
        """
        Main and legacy lakes should cover the same trading sessions.
        A mismatch means one lake was built with different source files.
        """
        main_dates = set(d.isoformat() for d in _sorted_unique_dates(MAIN_LAKE))
        legacy_dates = set(d.isoformat() for d in _sorted_unique_dates(LEGACY_LAKE))

        only_in_main = sorted(main_dates - legacy_dates)
        only_in_legacy = sorted(legacy_dates - main_dates)

        lines = []
        if only_in_main:
            lines.append(
                f"  In MAIN only ({len(only_in_main)}): "
                + ", ".join(only_in_main[:5])
                + ("..." if len(only_in_main) > 5 else "")
            )
        if only_in_legacy:
            lines.append(
                f"  In LEGACY only ({len(only_in_legacy)}): "
                + ", ".join(only_in_legacy[:5])
                + ("..." if len(only_in_legacy) > 5 else "")
            )

        assert not lines, (
            "⚠️  Date range mismatch between main and legacy lakes:\n"
            + "\n".join(lines)
            + "\n\nFix: make buildall  (rebuilds both lakes from same CSV set)"
        )

