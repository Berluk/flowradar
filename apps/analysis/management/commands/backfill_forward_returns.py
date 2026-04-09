"""
backfill_forward_returns.py — Management command to auto-fill forward price returns.

For every AnalysisFeedback record where forward_Nd is NULL and enough trading
sessions have passed since analysis_date, fetches closing prices via yfinance
and computes % returns.  Also sets was_correct based on regime direction vs
forward_10d return direction.

Usage:
    python manage.py backfill_forward_returns
    python manage.py backfill_forward_returns --dry-run
    python manage.py backfill_forward_returns --ticker SPY
"""

from __future__ import annotations

import datetime
import warnings
from typing import Any

import pandas as pd
import yfinance as yf
from django.core.management.base import BaseCommand

from apps.analysis.models import AnalysisFeedback

# Number of calendar days to wait before fetching each forward window.
# We use calendar days (not trading sessions) because yfinance works in calendar
# time; 7 calendar days safely covers 5 trading sessions, 15 covers 10, 30 covers 20.
_WINDOW_CALENDAR_DAYS: dict[str, int] = {
    "forward_5d": 7,
    "forward_10d": 15,
    "forward_20d": 30,
}

# Minimum forward_10d magnitude to mark was_correct (avoids noise for flat weeks)
_FLAT_THRESHOLD_PCT = 0.1


class Command(BaseCommand):
    """Backfills forward_5d, forward_10d, forward_20d and was_correct on AnalysisFeedback."""

    help = (
        "Backfills forward price returns on AnalysisFeedback records where "
        "forward_Nd IS NULL and enough time has elapsed since analysis_date."
    )

    def add_arguments(self, parser: Any) -> None:
        """
        Adds command-line arguments.

        Args:
            parser (Any): ArgumentParser instance.
        """
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print what would be updated without saving to the database.",
        )
        parser.add_argument(
            "--ticker",
            type=str,
            default=None,
            help="Limit backfill to a single ticker (e.g. SPY).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        """
        Runs the backfill.

        Args:
            *args (Any): Positional arguments (unused).
            **options (Any): Options from add_arguments.
        """
        dry_run: bool = options["dry_run"]
        ticker_filter: str | None = options["ticker"]
        today = datetime.date.today()

        if dry_run:
            self.stdout.write(self.style.WARNING("DRY RUN — no database writes."))

        qs = AnalysisFeedback.objects.filter(forward_5d__isnull=True)
        if ticker_filter:
            qs = qs.filter(ticker=ticker_filter.upper())

        records = list(qs.select_related(None))
        if not records:
            self.stdout.write("No records pending backfill.")
            return

        self.stdout.write(f"Found {len(records)} record(s) pending backfill.")

        # Group by ticker to minimise yfinance API calls
        by_ticker: dict[str, list[AnalysisFeedback]] = {}
        for rec in records:
            by_ticker.setdefault(rec.ticker, []).append(rec)

        updated = 0
        skipped = 0

        for ticker, recs in by_ticker.items():
            # Find the earliest analysis_date for this ticker to set download range
            earliest = min(r.analysis_date for r in recs)
            # Download enough history to cover all forward windows (+35 calendar days)
            start = earliest - datetime.timedelta(days=1)
            end = today + datetime.timedelta(days=1)

            prices = self._fetch_prices(ticker, start, end)
            if prices is None or prices.empty:
                self.stdout.write(
                    self.style.WARNING(f"  {ticker}: no price data from yfinance — skipping.")
                )
                skipped += len(recs)
                continue

            for rec in recs:
                changed = self._fill_record(rec, prices, today, dry_run)
                if changed:
                    updated += 1
                else:
                    skipped += 1

        self.stdout.write(
            self.style.SUCCESS(f"Done. Updated: {updated} | Skipped (not yet due): {skipped}")
        )

    def _fetch_prices(
        self,
        ticker: str,
        start: datetime.date,
        end: datetime.date,
    ) -> pd.Series | None:
        """
        Downloads daily closing prices for a ticker via yfinance.

        Args:
            ticker (str): Stock ticker symbol.
            start (datetime.date): Start of download range.
            end (datetime.date): End of download range (exclusive).

        Returns:
            pd.Series | None: Indexed by date (datetime.date), or None on failure.
        """
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                df = yf.download(
                    ticker,
                    start=start.isoformat(),
                    end=end.isoformat(),
                    progress=False,
                    auto_adjust=True,
                )
            except Exception as exc:
                self.stdout.write(self.style.WARNING(f"  {ticker}: yfinance error — {exc}"))
                return None

        if df is None or df.empty:
            return None

        close = df["Close"]
        if isinstance(close, pd.DataFrame):
            close = close[close.columns[0]]  # single-column DF from multi-ticker download

        close.index = pd.to_datetime(close.index).date  # type: ignore[assignment]
        return close

    def _fill_record(
        self,
        rec: AnalysisFeedback,
        prices: pd.Series,
        today: datetime.date,
        dry_run: bool,
    ) -> bool:
        """
        Fills forward return fields on a single AnalysisFeedback record.

        Returns True if the record was updated (or would be in dry-run mode),
        False if it was skipped because not enough time has passed.

        Args:
            rec (AnalysisFeedback): The feedback record to update.
            prices (pd.Series): Daily close prices indexed by datetime.date.
            today (datetime.date): Current date.
            dry_run (bool): If True, do not save.

        Returns:
            bool: Whether the record was (or would be) updated.
        """
        # Find the price on analysis_date or the next available trading day
        base_price = self._price_on_or_after(prices, rec.analysis_date)
        if base_price is None:
            self.stdout.write(
                self.style.WARNING(f"  {rec.ticker} {rec.analysis_date}: no base price — skipping.")
            )
            return False

        any_filled = False

        for field, min_calendar_days in _WINDOW_CALENDAR_DAYS.items():
            if getattr(rec, field) is not None:
                continue  # already filled

            target_date = rec.analysis_date + datetime.timedelta(days=min_calendar_days)
            if today < target_date:
                continue  # not enough time has passed yet

            fwd_price = self._price_on_or_after(prices, target_date)
            if fwd_price is None:
                continue  # price data not available yet

            pct_return = round((fwd_price - base_price) / base_price * 100, 4)
            setattr(rec, field, pct_return)
            any_filled = True

            self.stdout.write(
                f"  {rec.ticker} {rec.analysis_date} {field}: "
                f"{base_price:.2f} → {fwd_price:.2f} = {pct_return:+.2f}%"
            )

        if not any_filled:
            return False

        # Set was_correct once forward_10d is available
        if rec.forward_10d is not None and rec.was_correct is None:
            rec.was_correct = self._evaluate_correctness(rec.regime, rec.forward_10d)

        if not dry_run:
            rec.save()

        return True

    def _price_on_or_after(self, prices: pd.Series, target: datetime.date) -> float | None:
        """
        Returns the closing price on target date, or the next available trading day.

        Args:
            prices (pd.Series): Close prices indexed by datetime.date.
            target (datetime.date): Desired date.

        Returns:
            float | None: Closing price, or None if no data found within 5 days.
        """
        for offset in range(5):
            candidate = target + datetime.timedelta(days=offset)
            if candidate in prices.index:
                val = prices[candidate]
                if pd.notna(val):
                    return float(val)
        return None

    def _evaluate_correctness(self, regime: str, forward_10d: float) -> bool | None:
        """
        Determines whether the regime signal matched the 10-session price direction.

        Flat moves (abs < _FLAT_THRESHOLD_PCT) are not evaluated (returns None).

        Args:
            regime (str): ACCUMULATION, DISTRIBUTION, or NEUTRAL.
            forward_10d (float): % price change over 10 sessions.

        Returns:
            bool | None: True if correct, False if wrong, None if flat/neutral.
        """
        if abs(forward_10d) < _FLAT_THRESHOLD_PCT:
            return None
        if regime == AnalysisFeedback.REGIME_ACCUMULATION:
            return forward_10d > 0
        if regime == AnalysisFeedback.REGIME_DISTRIBUTION:
            return forward_10d < 0
        return None  # NEUTRAL — not evaluated
