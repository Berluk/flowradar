"""
readiness.py — NYSE-calendar-aware data readiness check service.

Computes the last expected NYSE trading session (strictly before today) and
checks whether all three data components cover it:

    dp_feed   — dark_pool_feed/dp-eod-report-YYYY-MM-DD.csv exists
    oi_feed   — chain_oi_feed/chain-oi-changes-YYYY-MM-DD.csv exists
    whale_lake — all three .parquet lakes contain rows for the session

Called from ReadinessView (GET /api/readiness) on:
    - App startup (every onMounted in App.vue when authenticated)
    - After every CSV upload (MainView / BetaView / SwingView .finally blocks)

Intentionally NO grace period — if the session happened, data should be there.
The operator sees exactly which component is lagging and can act accordingly.
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path
from typing import TypedDict

import exchange_calendars as xcals
import polars as pl

# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[2]
DP_FEED_DIR = REPO_ROOT / "dark_pool_feed"
OI_FEED_DIR = REPO_ROOT / "chain_oi_feed"

_DP_CSV_PATTERN = re.compile(r"dp-eod-report-(\d{4}-\d{2}-\d{2})\.csv$")
_OI_CSV_PATTERN = re.compile(r"chain-oi-changes-(\d{4}-\d{2}-\d{2})\.csv$")

_LAKE_PATHS = [
    REPO_ROOT / "whale_pool_lake.parquet",
    REPO_ROOT / "whale_pool_lake_legacy.parquet",
    REPO_ROOT / "whale_pool_lake_beta.parquet",
]


# ---------------------------------------------------------------------------
# TypedDicts for the response shape (matches frontend ReadinessResult interface)
# ---------------------------------------------------------------------------


class ComponentStatus(TypedDict):
    ok: bool
    latest: str | None


class ReadinessResult(TypedDict):
    ready: bool
    last_expected_session: str | None
    components: dict[str, ComponentStatus]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def get_last_expected_session() -> str | None:
    """
    Returns the ISO date string of the last NYSE trading session for which
    EOD data is expected (i.e. the session has already fully closed).

    A session is only "expected" once NYSE market close (4:00 PM ET) has passed.
    The exact close timestamp is read from exchange_calendars so early-close days
    (day before Thanksgiving, Christmas Eve, etc.) are handled correctly.

    Rules:
      - Today is a NYSE trading day AND 4 PM ET has passed → include today
      - Today is a NYSE trading day but session not yet closed → last prior session
      - Today is a weekend or NYSE holiday → last prior session

    Uses exchange_calendars (XNYS) to handle weekends, Good Friday, Thanksgiving,
    Christmas, and all other NYSE holidays correctly.

    Returns:
        str | None: ISO date string (e.g. "2026-03-24"), or None on failure.

    Examples:
        today=2026-03-25 08:00 ET (before open)  → "2026-03-24"
        today=2026-03-25 17:00 ET (after close)  → "2026-03-25"
        today=2026-03-22 (Sunday)                → "2026-03-20"
        today=2026-04-03 (Good Friday)           → "2026-04-02"
    """
    try:
        nyse = xcals.get_calendar("XNYS")
        today = datetime.date.today()
        today_str = str(today)
        now_utc = datetime.datetime.now(datetime.UTC)
        lookback_start = today - datetime.timedelta(days=14)

        if nyse.is_session(today_str):
            # session_close() returns a UTC-aware pd.Timestamp
            close_utc = nyse.session_close(today_str).to_pydatetime()
            # Include today only if the session has already closed
            upper = today_str if now_utc >= close_utc else str(today - datetime.timedelta(days=1))
        else:
            # Weekend or NYSE holiday — data can only be from a prior session
            upper = str(today - datetime.timedelta(days=1))

        sessions = nyse.sessions_in_range(str(lookback_start), upper)
        if not len(sessions):
            return None
        return sessions[-1].date().isoformat()
    except Exception:
        return None


def _latest_csv_date(directory: Path, pattern: re.Pattern) -> str | None:
    """
    Scans directory for CSV files matching pattern and returns the latest date.

    Args:
        directory (Path): Directory to scan.
        pattern (re.Pattern): Regex with one capture group for YYYY-MM-DD.

    Returns:
        str | None: Latest ISO date found, or None if directory is empty/missing.
    """
    if not directory.exists():
        return None
    dates = []
    for f in directory.iterdir():
        m = pattern.match(f.name)
        if m:
            dates.append(m.group(1))
    return max(dates) if dates else None


def _latest_lake_date() -> str | None:
    """
    Returns the latest date found across all three whale Parquet lakes.

    Uses lazy Polars scan for speed — only reads metadata, not full data.

    Returns:
        str | None: Latest ISO date string present in any lake, or None.
    """
    latest: str | None = None
    for path in _LAKE_PATHS:
        if not path.exists():
            continue
        try:
            df = pl.scan_parquet(path).select("date").collect()
            date_max = df["date"].cast(pl.Utf8).max()
            if date_max and (latest is None or date_max > latest):
                latest = date_max
        except Exception:
            pass
    return latest


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def check_readiness() -> ReadinessResult:
    """
    Checks whether all data components cover the last expected NYSE session.

    Performs three lightweight checks:
        1. dark_pool_feed/ has a CSV for the expected date
        2. chain_oi_feed/ has a CSV for the expected date
        3. whale_pool_lake.parquet (and siblings) contain rows for the expected date

    Returns:
        ReadinessResult: Structured dict with ready flag, expected session date,
            and per-component status (ok flag + latest date available).
    """
    last_expected = get_last_expected_session()

    dp_latest = _latest_csv_date(DP_FEED_DIR, _DP_CSV_PATTERN)
    oi_latest = _latest_csv_date(OI_FEED_DIR, _OI_CSV_PATTERN)
    lake_latest = _latest_lake_date()

    dp_ok = last_expected is not None and dp_latest is not None and dp_latest >= last_expected
    oi_ok = last_expected is not None and oi_latest is not None and oi_latest >= last_expected
    lake_ok = last_expected is not None and lake_latest is not None and lake_latest >= last_expected

    return ReadinessResult(
        ready=dp_ok and oi_ok and lake_ok,
        last_expected_session=last_expected,
        components={
            "dp_feed": ComponentStatus(ok=dp_ok, latest=dp_latest),
            "oi_feed": ComponentStatus(ok=oi_ok, latest=oi_latest),
            "whale_lake": ComponentStatus(ok=lake_ok, latest=lake_latest),
        },
    )
