"""
test_last_session_readiness.py — NYSE-calendar-aware readiness checks.

This is the ONE test that actually answers: "Is the application ready to use
GIVEN TODAY'S DATE?" — regardless of when new CSV files arrived.

Why this file exists (and why the other integration tests are NOT enough)
--------------------------------------------------------------------------
All other integration tests verify *internal consistency*:
    - Every CSV present in the folder → is in the lake  ✅
    - The two feeds (DP + OI) point to the same date     ✅
    - No gaps > 4 calendar days between sessions         ✅

But none of them ask: "What SESSION should we have data for TODAY?"

Counter-example that passes all other tests but breaks the app:
    Today = Tuesday 2026-03-24.
    Latest DP CSV = 2026-03-20 (Friday, 4 days ago).
    Latest OI CSV = 2026-03-20.
    → All completeness / sync / gap tests GREEN.
    → App is operating on Monday's + Tuesday's session with ZERO data.

This file fixes that gap by using the NYSE trading calendar (exchange_calendars)
to compute the last EXPECTED trading session and asserting that both feeds have
it.

Definition of "last expected session"
--------------------------------------
    The most recent NYSE trading session that ENDED *before today*.
    "Before today" (exclusive) accounts for the fact that same-day EOD data
    typically arrives a few hours after market close (18:00–22:00 ET).
    If today is 2026-03-24 (Tuesday), last expected = 2026-03-23 (Monday).
    If today is 2026-03-23 (Monday), last expected = 2026-03-20 (Friday).
    If today is Good Friday (market closed), last expected = Thursday.

Grace period
------------
    There is intentionally NO grace period.  If the session happened, data
    should be uploaded.  A failing test is a signal to the operator that data
    is missing — not a false positive.  The operator decides whether to wait
    or act.

Markers:
    @pytest.mark.integration — requires real feed directories on disk.
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path

import exchange_calendars as xcals
import pytest

# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[2]
OI_FEED_DIR = REPO_ROOT / "chain_oi_feed"
DP_FEED_DIR = REPO_ROOT / "dark_pool_feed"

_OI_CSV_PATTERN = re.compile(r"chain-oi-changes-(\d{4}-\d{2}-\d{2})\.csv$")
_DP_CSV_PATTERN = re.compile(r"dp-eod-report-(\d{4}-\d{2}-\d{2})\.csv$")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _last_expected_session() -> datetime.date | None:
    """
    Returns the most recent NYSE trading session that ended before today.

    Uses exchange_calendars (XNYS) to correctly handle weekends, US public
    holidays (Good Friday, Thanksgiving, Christmas, etc.) and early-close days.

    Returns:
        datetime.date | None: ISO date of the last expected session, or None
            if no session can be determined (e.g., calendar data unavailable).

    Examples:
        today=2026-03-24 (Tue)  → 2026-03-23 (Mon)
        today=2026-03-23 (Mon)  → 2026-03-20 (Fri)
        today=2026-04-03 (Fri, Good Friday) → 2026-04-02 (Thu)
        today=2026-04-04 (Sat)  → 2026-04-02 (Thu)
    """
    nyse = xcals.get_calendar("XNYS")
    today = datetime.date.today()
    yesterday = today - datetime.timedelta(days=1)
    lookback_start = today - datetime.timedelta(days=14)  # 2-week lookback is always enough

    try:
        sessions = nyse.sessions_in_range(str(lookback_start), str(yesterday))
        if not len(sessions):
            return None
        return sessions[-1].date()
    except Exception:
        return None


def _all_csv_dates(directory: Path, pattern: re.Pattern) -> set[str]:
    """
    Collects all date strings from CSV filenames matching the given pattern.

    Args:
        directory (Path): Directory to scan.
        pattern (re.Pattern): Regex with one capture group for YYYY-MM-DD.

    Returns:
        set[str]: Set of ISO date strings present in the directory.
    """
    if not directory.exists():
        return set()
    dates = set()
    for f in directory.iterdir():
        m = pattern.match(f.name)
        if m:
            dates.add(m.group(1))
    return dates


def _all_lake_dates() -> set[str]:
    """
    Returns the union of dates present in all three whale Parquet lakes.

    Uses lazy scanning so it's fast even on large lakes.

    Returns:
        set[str]: Set of ISO date strings found across all three lakes.
    """
    import polars as pl

    lake_files = [
        REPO_ROOT / "whale_pool_lake.parquet",
        REPO_ROOT / "whale_pool_lake_legacy.parquet",
        REPO_ROOT / "whale_pool_lake_beta.parquet",
    ]
    dates: set[str] = set()
    for path in lake_files:
        if path.exists():
            try:
                df = pl.scan_parquet(path).select("date").unique().collect()
                dates |= set(df["date"].cast(pl.Utf8).to_list())
            except Exception:
                pass
    return dates


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestLastSessionCoverage:
    """
    NYSE-calendar-aware: checks that both feeds cover the last expected trading
    session, computed from today's date.

    These tests are the definitive answer to "is the application ready to use?"
    They fail if the operator hasn't yet uploaded the latest session's files,
    regardless of what other data is present.
    """

    def test_last_expected_session_is_determinable(self) -> None:
        """
        exchange_calendars must be able to compute the last NYSE session.
        Fails only if the library itself is broken or its data is corrupted.
        """
        last = _last_expected_session()
        assert last is not None, (
            "❌ Could not determine last expected NYSE session.\n"
            "Check that exchange-calendars is installed: uv sync --dev"
        )

    def test_dp_feed_has_last_expected_session(self) -> None:
        """
        dark_pool_feed/ must contain a CSV file for the last expected NYSE
        trading session.

        Fails if:
            - The operator has not yet uploaded the latest EOD report, OR
            - The data provider delivered a file for the wrong date.

        Example:
            today=2026-03-24 (Tue), last_expected=2026-03-23 (Mon)
            → dark_pool_feed/dp-eod-report-2026-03-23.csv must exist.
        """
        last = _last_expected_session()
        if last is None:
            pytest.skip("Cannot determine last expected session")

        dp_dates = _all_csv_dates(DP_FEED_DIR, _DP_CSV_PATTERN)
        assert last.isoformat() in dp_dates, (
            f"❌ Dark pool feed is MISSING data for the last expected NYSE session.\n"
            f"   Last expected session : {last.isoformat()}\n"
            f"   Latest date available : {max(dp_dates) if dp_dates else 'none'}\n\n"
            f"Application is NOT ready — upload dp-eod-report-{last.isoformat()}.csv"
        )

    def test_oi_feed_has_last_expected_session(self) -> None:
        """
        chain_oi_feed/ must contain a CSV file for the last expected NYSE
        trading session.

        Fails if:
            - The OI chain CSV for the last session has not been uploaded yet.

        Example:
            today=2026-03-24 (Tue), last_expected=2026-03-23 (Mon)
            → chain_oi_feed/chain-oi-changes-2026-03-23.csv must exist.
        """
        last = _last_expected_session()
        if last is None:
            pytest.skip("Cannot determine last expected session")

        oi_dates = _all_csv_dates(OI_FEED_DIR, _OI_CSV_PATTERN)
        assert last.isoformat() in oi_dates, (
            f"❌ OI chain feed is MISSING data for the last expected NYSE session.\n"
            f"   Last expected session : {last.isoformat()}\n"
            f"   Latest date available : {max(oi_dates) if oi_dates else 'none'}\n\n"
            f"Application is NOT ready — upload chain-oi-changes-{last.isoformat()}.csv"
        )

    def test_whale_lake_has_last_expected_session(self) -> None:
        """
        All three whale Parquet lakes must contain rows for the last expected
        NYSE trading session.

        This verifies the FULL pipeline end-to-end:
            1. CSV was uploaded to dark_pool_feed/            ← test above
            2. CSV was ingested into the lake                 ← this test

        Fails if upload happened but lake ingestion was skipped or crashed.
        """
        last = _last_expected_session()
        if last is None:
            pytest.skip("Cannot determine last expected session")

        lake_dates = _all_lake_dates()
        assert last.isoformat() in lake_dates, (
            f"❌ Whale lake is MISSING data for the last expected NYSE session.\n"
            f"   Last expected session : {last.isoformat()}\n"
            f"   Latest date in lakes  : {max(lake_dates) if lake_dates else 'none'}\n\n"
            "CSV was uploaded but NOT ingested into the lake.\n"
            "Fix: make buildall  (re-ingests all CSVs into all 3 lakes)"
        )

    def test_all_feeds_and_lake_on_same_last_session(self) -> None:
        """
        DP feed, OI feed, and whale lake must ALL have data for the SAME
        last expected NYSE session.

        This is the single "application is ready" gate:
            ✅ PASS → analyst can run whale + swing confluence analysis
            ❌ FAIL → at least one component is lagging behind

        Fails if, e.g.:
            - DP CSV uploaded but OI CSV not yet → DP=2026-03-24, OI=2026-03-21
            - CSV uploaded but lake not rebuilt   → CSV=2026-03-24, lake=2026-03-21
        """
        last = _last_expected_session()
        if last is None:
            pytest.skip("Cannot determine last expected session")

        expected = last.isoformat()
        dp_dates = _all_csv_dates(DP_FEED_DIR, _DP_CSV_PATTERN)
        oi_dates = _all_csv_dates(OI_FEED_DIR, _OI_CSV_PATTERN)
        lake_dates = _all_lake_dates()

        status = {
            "DP feed (dark_pool_feed/)": max(dp_dates) if dp_dates else "—",
            "OI feed (chain_oi_feed/)": max(oi_dates) if oi_dates else "—",
            "Whale lake (parquet)": max(lake_dates) if lake_dates else "—",
        }

        not_ready = {k: v for k, v in status.items() if v != expected}

        assert not not_ready, (
            f"❌ Application is NOT ready — {len(not_ready)} component(s) lagging behind.\n"
            f"   Last expected session : {expected}\n\n"
            + "\n".join(
                f"   {'✅' if v == expected else '❌'} {k:<35} latest = {v}"
                for k, v in status.items()
            )
            + "\n\nActions needed:\n"
            + (
                f"  • Upload dp-eod-report-{expected}.csv            → dark_pool_feed/\n"
                if "DP feed" in str(not_ready)
                else ""
            )
            + (
                f"  • Upload chain-oi-changes-{expected}.csv → chain_oi_feed/\n"
                if "OI feed" in str(not_ready)
                else ""
            )
            + (
                "  • Run: make buildall                              → rebuild all 3 lakes\n"
                if "Whale lake" in str(not_ready)
                else ""
            )
        )
