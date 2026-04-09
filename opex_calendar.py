"""
opex_calendar.py — OpEx (Options Expiration) calendar utilities.

Provides deterministic computation of standard US equity options expiration
dates relative to any given scan date.  No external API calls — purely
date arithmetic (no third-party dependencies).

Standard US equity option expiration schedule
─────────────────────────────────────────────
  Monthly options  : 3rd Friday of every calendar month (the dominant cycle).
  Weekly options   : Every Friday — now the most liquid cycle for large-cap
                     names (SPY, QQQ, AAPL, NVDA, TSLA…).
  Quarterly "Big 4": 3rd Friday of March, June, September, December.
                     Also called "Quad Witching" — simultaneous expiry of
                     stock options, index futures, index options, and single-
                     stock futures.  Highest intraday volatility of the year.

WHY THIS MATTERS FOR 30–45 DTE SETUPS (Premium Selling)
─────────────────────────────────────────────────────────
The OI swing scanner now operates on a 30–45 DTE window targeting credit spreads
and premium-selling strategies.  Key considerations:

  • A monthly OpEx will almost ALWAYS fall within a 30-45 DTE window — that is
    a mathematical near-certainty, not an edge case.  We do NOT alert on this.
    Position holders should expect OI churn around that monthly expiry date.

  • What DOES matter is whether the SCAN DAY itself falls in OpEx week
    (is_current_week_opex).  Large OI spikes detected during OpEx week are
    often roll activity — institutions closing expiring contracts and opening
    new ones in the next cycle.  These should be treated with scepticism.

  • Quad Witching within the position window (is_quad_witching_near) is a
    genuine risk event: simultaneous expiry of multiple derivatives classes
    causes elevated intraday volatility and forced position adjustments that
    can spike IV mid-position — bad for credit spread holders.

Public API
──────────
    get_opex_context(scan_date: str) → dict[str, Any]
        The single entry point.  Returns the full OpEx context node ready
        for injection into enriched OI swing setup payloads.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

# Months that produce quarterly "Quad Witching" expirations.
_QUAD_WITCHING_MONTHS: frozenset[int] = frozenset({3, 6, 9, 12})

_MONTH_NAMES: dict[int, str] = {
    1: "January",
    2: "February",
    3: "March",
    4: "April",
    5: "May",
    6: "June",
    7: "July",
    8: "August",
    9: "September",
    10: "October",
    11: "November",
    12: "December",
}


# ---------------------------------------------------------------------------
# Internal date helpers
# ---------------------------------------------------------------------------


def _third_friday(year: int, month: int) -> date:
    """
    Returns the date of the 3rd Friday of a given calendar year/month.

    The 3rd Friday is the standard monthly options expiration day for US
    equity options (since 2015 the settlement is the Friday itself for most
    equity options, not the following Saturday).

    Args:
        year (int): Calendar year (e.g. 2026).
        month (int): Calendar month 1–12.

    Returns:
        date: The exact date of the 3rd Friday.
    """
    first_day = date(year, month, 1)
    # weekday(): Mon=0, Tue=1, Wed=2, Thu=3, Fri=4, Sat=5, Sun=6
    days_to_first_friday = (4 - first_day.weekday()) % 7
    first_friday = first_day + timedelta(days=days_to_first_friday)
    return first_friday + timedelta(weeks=2)  # 3rd Friday = 1st Friday + 14 days


def _next_friday_on_or_after(from_date: date) -> date:
    """
    Returns the nearest Friday on or after ``from_date``.

    Args:
        from_date (date): Reference date.

    Returns:
        date: Closest upcoming Friday (same day if ``from_date`` is Friday).
    """
    days_ahead = (4 - from_date.weekday()) % 7  # 4 = Friday
    return from_date + timedelta(days=days_ahead)


def _advance_one_month(year: int, month: int) -> tuple[int, int]:
    """
    Returns (year, month) for the month immediately following the input.

    Args:
        year (int): Current year.
        month (int): Current month 1–12.

    Returns:
        tuple[int, int]: (next_year, next_month).
    """
    if month == 12:
        return year + 1, 1
    return year, month + 1


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_opex_context(scan_date: str) -> dict[str, Any]:
    """
    Computes the full OpEx calendar context relative to a given scan date.

    Determines the next monthly expiration (3rd Friday), the next weekly
    expiration (nearest Friday), days until each, and risk-relevant boolean
    flags for the LLM to reason about.

    The returned dict is designed to be injected directly into an enriched
    OI swing setup payload as the ``opex_context`` node.

    For 30–45 DTE premium-selling setups the two key flags are:
        is_current_week_opex  — scan_date itself falls in an OpEx week;
                                 OI spikes today may be roll activity, not
                                 fresh directional positioning.
        is_quad_witching_near — a Quad Witching monthly expiry (Mar/Jun/Sep/Dec)
                                 falls within the next 45 calendar days; elevated
                                 intraday volatility and IV spikes are possible
                                 during the position's lifetime.

    Args:
        scan_date (str): ISO date string ``YYYY-MM-DD`` representing the date
            the OI chain CSV was generated (typically the trading day close).

    Returns:
        dict[str, Any]: OpEx context node with the following keys:

            next_monthly_opex_date   (str)  : ISO date of the next 3rd-Friday expiry.
            next_weekly_opex_date    (str)  : ISO date of the next Friday expiry.
            days_to_monthly_opex     (int)  : Calendar days from scan_date to
                                              next_monthly_opex_date (0 = today).
            days_to_weekly_opex      (int)  : Calendar days from scan_date to
                                              next_weekly_opex_date (0 = today is Fri).
            is_opex_week             (bool) : True when scan_date falls in the same
                                              Mon–Fri week as the monthly expiration.
                                              Alias: is_current_week_opex.
            is_current_week_opex     (bool) : Primary flag for 30-45 DTE strategies.
                                              True when today is in an OpEx week —
                                              treat OI spikes with scepticism (likely
                                              roll activity, not fresh positioning).
            is_near_monthly_opex     (bool) : True when days_to_monthly_opex <= 5.
            is_quarterly_opex        (bool) : True when the upcoming monthly OpEx
                                              falls in Mar / Jun / Sep / Dec
                                              (Quad Witching week).
            is_quad_witching_near    (bool) : True when any Quad Witching monthly
                                              OpEx falls within the next 45 calendar
                                              days (may affect the lifetime of a
                                              30-45 DTE credit spread opened today).
            quarterly_note           (str|None): Plain-English explanation of Quad
                                              Witching dynamics, or None if not
                                              applicable within the 45-day window.

    Raises:
        ValueError: If ``scan_date`` cannot be parsed as ``YYYY-MM-DD``.

    Example::

        >>> ctx = get_opex_context("2026-03-19")
        >>> ctx["days_to_monthly_opex"]
        1                           # March 2026 monthly = 2026-03-20
        >>> ctx["is_current_week_opex"]
        True                        # March 16–20 is OpEx week
        >>> ctx["is_quad_witching_near"]
        True                        # March is a Quad Witching month
    """
    try:
        ref = date.fromisoformat(scan_date)
    except ValueError as exc:
        raise ValueError(
            f"Cannot parse scan_date {scan_date!r}. Expected ISO format YYYY-MM-DD."
        ) from exc

    # ── Next monthly OpEx (3rd Friday of current or next month) ──────────
    monthly_this_month = _third_friday(ref.year, ref.month)
    if monthly_this_month < ref:
        # This month's OpEx has already passed → roll to next month
        ny, nm = _advance_one_month(ref.year, ref.month)
        monthly_opex = _third_friday(ny, nm)
    else:
        monthly_opex = monthly_this_month

    # ── Next weekly OpEx (nearest upcoming Friday) ────────────────────────
    weekly_opex = _next_friday_on_or_after(ref)

    days_to_monthly = (monthly_opex - ref).days
    days_to_weekly = (weekly_opex - ref).days

    # is_opex_week / is_current_week_opex: scan_date shares the ISO calendar
    # week with monthly OpEx.
    ref_iso = ref.isocalendar()
    opex_iso = monthly_opex.isocalendar()
    is_opex_week = (ref_iso.year == opex_iso.year) and (ref_iso.week == opex_iso.week)

    is_near_monthly_opex = days_to_monthly <= 5
    is_quarterly_opex = monthly_opex.month in _QUAD_WITCHING_MONTHS

    # ── is_quad_witching_near: any monthly OpEx within 45 days is Quad Witching ─
    # Check next monthly AND the one after (a 45-day window can span two monthlies).
    _PREMIUM_SELLING_WINDOW: int = 45
    is_quad_witching_near = False
    _check_opex = monthly_opex
    while (_check_opex - ref).days <= _PREMIUM_SELLING_WINDOW:
        if _check_opex.month in _QUAD_WITCHING_MONTHS:
            is_quad_witching_near = True
            break
        ny, nm = _advance_one_month(_check_opex.year, _check_opex.month)
        _check_opex = _third_friday(ny, nm)

    # quarterly_note: use the first Quad Witching event found in the window
    quarterly_note: str | None = None
    if is_quad_witching_near or is_quarterly_opex:
        # Find the relevant Quad Witching opex date for the note
        _qw_opex = monthly_opex
        if _qw_opex.month not in _QUAD_WITCHING_MONTHS:
            ny2, nm2 = _advance_one_month(_qw_opex.year, _qw_opex.month)
            _next_opex = _third_friday(ny2, nm2)
            if (_next_opex - ref).days <= _PREMIUM_SELLING_WINDOW:
                _qw_opex = _next_opex
        mname = _MONTH_NAMES[_qw_opex.month]
        quarterly_note = (
            f"{mname} Quad Witching ({_qw_opex.isoformat()}) — simultaneous "
            "expiry of stock options, index futures, index options, and "
            "single-stock futures. For active credit spread positions this means "
            "elevated intraday volatility and potential IV spike mid-position. "
            "Monitor Vega exposure closely in the week before Quad Witching."
        )

    return {
        "next_monthly_opex_date": monthly_opex.isoformat(),
        "next_weekly_opex_date": weekly_opex.isoformat(),
        "days_to_monthly_opex": days_to_monthly,
        "days_to_weekly_opex": days_to_weekly,
        "is_opex_week": is_opex_week,
        "is_current_week_opex": is_opex_week,  # primary flag for 30-45 DTE context
        "is_near_monthly_opex": is_near_monthly_opex,
        "is_quarterly_opex": is_quarterly_opex,
        "is_quad_witching_near": is_quad_witching_near,
        "quarterly_note": quarterly_note,
    }


# ---------------------------------------------------------------------------
# CLI smoke test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    test_dates = [
        "2026-03-16",  # Mon before March OpEx (3rd Fri = 2026-03-20)
        "2026-03-19",  # Thu — 1 day before March OpEx
        "2026-03-20",  # OpEx Friday itself
        "2026-03-23",  # Week after March OpEx → next monthly = April
        "2026-06-17",  # June Quad Witching — day before
        "2026-07-01",  # Non-OpEx week, non-quarterly
    ]

    if len(sys.argv) > 1:
        test_dates = sys.argv[1:]

    sep = "─" * 60
    print(f"\n{sep}")
    print("  opex_calendar.py — smoke test")
    print(f"{sep}\n")

    for d in test_dates:
        ctx = get_opex_context(d)
        print(f"  scan_date              : {d}")
        print(
            f"  next_monthly_opex      : {ctx['next_monthly_opex_date']}  "
            f"({ctx['days_to_monthly_opex']}d away)"
        )
        print(
            f"  next_weekly_opex       : {ctx['next_weekly_opex_date']}  "
            f"({ctx['days_to_weekly_opex']}d away)"
        )
        print(f"  is_current_week_opex   : {ctx['is_current_week_opex']}")
        print(f"  is_near_monthly        : {ctx['is_near_monthly_opex']}")
        print(f"  is_quarterly           : {ctx['is_quarterly_opex']}")
        print(f"  is_quad_witching_near  : {ctx['is_quad_witching_near']}")
        if ctx["quarterly_note"]:
            print(f"  quarterly_note         : {ctx['quarterly_note'][:80]}…")
        print()
