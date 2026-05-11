"""
Shared pytest fixtures for whale_pool_feed (main) tests.

All fixtures that produce raw CSV-like data or DataFrames are defined here
so both test suites can reuse them without duplication.
"""

import io

import pandas as pd
import pytest

# ---------------------------------------------------------------------------
# Raw CSV helpers — build minimal dark pool EOD CSVs in-memory
# ---------------------------------------------------------------------------


def _make_csv(rows: list[dict]) -> str:
    """Renders a list of row dicts to a CSV string with dark pool EOD column names."""
    import csv

    fieldnames = [
        "ticker",
        "date",
        "time",
        "price",
        "size",
        "premium",
        "nbbo_bid",
        "nbbo_ask",
        "sale_cond_codes",
        "ext_hour_sold_codes",
        "trade_code",
        "canceled",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        full = dict.fromkeys(fieldnames, "")
        full.update(row)
        writer.writerow(full)
    return buf.getvalue()


def _base_row(**kwargs) -> dict:
    """Returns a sane default trade row; override any field via kwargs."""
    defaults = {
        "ticker": "TEST",
        "date": "2026-03-10",
        "time": "15:35:00",  # within the 30-min close window → stays INTRADAY after LATE_ASYNC guard
        "price": "100.00",
        "size": "1000",
        "premium": "100000.00",  # price * size = $100k
        "nbbo_bid": "99.90",
        "nbbo_ask": "100.10",
        "sale_cond_codes": "",
        "ext_hour_sold_codes": "",
        "trade_code": "",
        "canceled": "f",
    }
    defaults.update(kwargs)
    return defaults


# ---------------------------------------------------------------------------
# CSV file fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def tmp_csv_path(tmp_path):
    """Factory: call with rows list → returns path to a temp CSV file."""

    def _make(rows):
        p = tmp_path / "test_dp.csv"
        p.write_text(_make_csv(rows))
        return str(p)

    return _make


@pytest.fixture()
def csv_standard_buy(tmp_csv_path):
    """Single aggressive BUY: price above ask, $200k premium → intraday signal."""
    return tmp_csv_path(
        [
            _base_row(
                ticker="AAPL",
                price="100.15",
                size="2000",
                premium="200300.00",
                nbbo_bid="99.90",
                nbbo_ask="100.10",
            ),
        ]
    )


@pytest.fixture()
def csv_standard_sell(tmp_csv_path):
    """Single aggressive SELL: price below bid."""
    return tmp_csv_path(
        [
            _base_row(
                ticker="AAPL",
                price="99.80",
                size="2000",
                premium="199600.00",
                nbbo_bid="99.90",
                nbbo_ask="100.10",
            ),
        ]
    )


@pytest.fixture()
def csv_cancelled_trade(tmp_csv_path):
    """Cancelled trade — must be excluded from all CVD metrics."""
    return tmp_csv_path(
        [
            _base_row(
                ticker="AAPL", price="100.15", size="5000", premium="500750.00", canceled="t"
            ),
        ]
    )


@pytest.fixture()
def csv_average_price_trade(tmp_csv_path):
    """
    One average_price_trade block (VWAP crossing) + standard intraday trades.
    The block should land in BLOCK stream; standards in INTRADAY stream.
    """
    return tmp_csv_path(
        [
            # Standard intraday trades to establish VWAP
            _base_row(
                ticker="NOW",
                price="110.00",
                size="5000",
                premium="550000.00",
                nbbo_bid="109.90",
                nbbo_ask="110.10",
            ),
            _base_row(
                ticker="NOW",
                price="110.00",
                size="5000",
                premium="550000.00",
                nbbo_bid="109.90",
                nbbo_ask="110.10",
            ),
            # Block crossing — price 109.00 < VWAP 110.00 → SELL_SIDE
            _base_row(
                ticker="NOW",
                price="109.00",
                size="10000",
                premium="1090000.00",
                sale_cond_codes="average_price_trade",
            ),
        ]
    )


@pytest.fixture()
def csv_derivative_priced(tmp_csv_path):
    """derivative_priced trade — must land in BLOCK stream.

    Uses a fake ticker (ZZTEST) so Yahoo Finance returns no data and the
    consolidated-VWAP fallback (DP-only VWAP) is used — making the test
    deterministic regardless of real market prices.
    """
    return tmp_csv_path(
        [
            _base_row(
                ticker="ZZTEST",
                price="120.00",
                size="3000",
                premium="360000.00",
                nbbo_bid="119.90",
                nbbo_ask="120.10",
            ),
            _base_row(
                ticker="ZZTEST",
                price="121.00",
                size="500",
                premium="60500.00",
                trade_code="derivative_priced",
            ),
        ]
    )


@pytest.fixture()
def csv_oos_excluded(tmp_csv_path):
    """sold_out_of_sequence — must be fully EXCLUDED, not reach CVD."""
    return tmp_csv_path(
        [
            _base_row(
                ticker="TSLA",
                price="200.00",
                size="10000",
                premium="2000000.00",
                ext_hour_sold_codes="sold_out_of_sequence",
            ),
        ]
    )


@pytest.fixture()
def csv_prior_reference_excluded(tmp_csv_path):
    """prior_reference_price — must be fully EXCLUDED."""
    return tmp_csv_path(
        [
            _base_row(
                ticker="TSLA",
                price="200.00",
                size="10000",
                premium="2000000.00",
                sale_cond_codes="prior_reference_price",
            ),
        ]
    )


@pytest.fixture()
def csv_zero_nbbo(tmp_csv_path):
    """Trade with NBBO bid/ask = 0 — direction must be null/excluded from intraday CVD."""
    return tmp_csv_path(
        [
            _base_row(
                ticker="XYZ",
                price="50.00",
                size="3000",
                premium="150000.00",
                nbbo_bid="0",
                nbbo_ask="0",
            ),
        ]
    )


@pytest.fixture()
def csv_below_noise_floor(tmp_csv_path):
    """Trade with premium < $150k — must NOT contribute to intraday CVD."""
    return tmp_csv_path(
        [
            _base_row(
                ticker="XYZ",
                price="10.00",
                size="100",
                premium="1000.00",
                nbbo_bid="9.90",
                nbbo_ask="10.10",
            ),
        ]
    )


@pytest.fixture()
def csv_multi_ticker(tmp_csv_path):
    """Two tickers in same file — aggregation must separate them correctly."""
    return tmp_csv_path(
        [
            _base_row(
                ticker="AAPL",
                price="170.15",
                size="2000",
                premium="340300.00",
                nbbo_bid="170.00",
                nbbo_ask="170.10",
            ),
            _base_row(
                ticker="MSFT",
                price="399.80",
                size="1000",
                premium="399800.00",
                nbbo_bid="399.90",
                nbbo_ask="400.10",
            ),
        ]
    )


@pytest.fixture()
def csv_multi_day(tmp_csv_path):
    """Same ticker across two dates — lake must keep both rows after dedup."""
    return tmp_csv_path(
        [
            _base_row(
                ticker="SPY", date="2026-03-10", price="500.00", size="1000", premium="500000.00"
            ),
            _base_row(
                ticker="SPY", date="2026-03-11", price="502.00", size="1000", premium="502000.00"
            ),
        ]
    )


@pytest.fixture()
def csv_intraday_t10m_25m_buy(tmp_csv_path):
    """Aggressive BUY with $15M premium — lands in t10m_25m tier, INTRADAY stream (15:35:00)."""
    return tmp_csv_path(
        [
            _base_row(
                ticker="NVDA",
                time="15:35:00",
                price="150.15",  # above ask=150.10 → dir_intraday=+1
                size="100000",
                premium="15000000.00",
                nbbo_bid="149.90",
                nbbo_ask="150.10",
            ),
        ]
    )


@pytest.fixture()
def csv_intraday_t25m_plus_buy(tmp_csv_path):
    """Aggressive BUY with $30M premium — lands in t25m_plus tier, INTRADAY stream (15:35:00)."""
    return tmp_csv_path(
        [
            _base_row(
                ticker="SPY",
                time="15:35:00",
                price="300.15",  # above ask=300.10 → dir_intraday=+1
                size="100000",
                premium="30000000.00",
                nbbo_bid="299.90",
                nbbo_ask="300.10",
            ),
        ]
    )


@pytest.fixture()
def csv_late_async_t10m_25m_buy(tmp_csv_path):
    """Aggressive BUY with $15M premium at 11:00:00 — LATE_ASYNC stream (5 hrs before close)."""
    return tmp_csv_path(
        [
            _base_row(
                ticker="NVDA",
                time="11:00:00",
                price="150.15",  # above ask=150.10 → dir_intraday=+1
                size="100000",
                premium="15000000.00",
                nbbo_bid="149.90",
                nbbo_ask="150.10",
            ),
        ]
    )


@pytest.fixture()
def csv_late_async_t25m_plus_buy(tmp_csv_path):
    """Aggressive BUY with $30M premium at 11:00:00 — LATE_ASYNC stream (5 hrs before close)."""
    return tmp_csv_path(
        [
            _base_row(
                ticker="SPY",
                time="11:00:00",
                price="300.15",  # above ask=300.10 → dir_intraday=+1
                size="100000",
                premium="30000000.00",
                nbbo_bid="299.90",
                nbbo_ask="300.10",
            ),
        ]
    )


@pytest.fixture()
def csv_whale_block(tmp_csv_path):
    """Single trade >= $5M — must increment DP_Whale_Trade_Count in main script."""
    return tmp_csv_path(
        [
            # Standard trades to anchor VWAP
            _base_row(
                ticker="META",
                price="600.00",
                size="10000",
                premium="6000000.00",
                nbbo_bid="599.90",
                nbbo_ask="600.10",
            ),
            # Whale block above VWAP → BUY_SIDE block CVD
            _base_row(
                ticker="META",
                price="601.00",
                size="10000",
                premium="6010000.00",
                sale_cond_codes="average_price_trade",
            ),
        ]
    )


@pytest.fixture()
def csv_stale_print(tmp_csv_path):
    """Stale midday print at 11:00:00 — executed 5 hours before the regular session close.

    A large aggressive BUY (price above ask) with trade value $300,450 landing in
    the t150k_500k tier.  After the LATE_ASYNC guard patch this row must be
    classified as LATE_ASYNC, keeping DP_CVD_Intraday_t* clean and uncontaminated.
    """
    return tmp_csv_path(
        [
            _base_row(
                ticker="AAPL",
                time="11:00:00",
                price="100.15",
                size="3000",
                premium="300450.00",
                nbbo_bid="99.90",
                nbbo_ask="100.10",
            ),
        ]
    )


@pytest.fixture()
def csv_close_window_buy(tmp_csv_path):
    """Legitimate aggressive BUY at 15:45:00 — 15 minutes before the session close.

    Trade time is within the 30-minute close threshold
    (LATE_ASYNC_MIN_SECONDS_FROM_CLOSE = 1800 s), so this row must NOT be
    classified as LATE_ASYNC and must remain in the clean INTRADAY stream.
    """
    return tmp_csv_path(
        [
            _base_row(
                ticker="AAPL",
                time="15:45:00",
                price="100.15",
                size="3000",
                premium="300450.00",
                nbbo_bid="99.90",
                nbbo_ask="100.10",
            ),
        ]
    )


# ---------------------------------------------------------------------------
# Pre-built pandas DataFrames for regime / metric tests
# ---------------------------------------------------------------------------


def _make_analysis_df(
    n: int = 30,
    price_start: float = 100.0,
    cvd_values: list[float] | None = None,
    dom_values: list[float] | None = None,
) -> pd.DataFrame:
    """
    Builds a minimal merged DataFrame as produce by analyze_quantamental_flow.
    Useful for testing regime classification and metric computation in isolation.
    """
    dates = pd.date_range("2026-01-01", periods=n, freq="B")
    prices = [price_start + i * 0.5 for i in range(n)]
    cvd = cvd_values if cvd_values is not None else [float(i * 1000) for i in range(n)]
    dom = dom_values if dom_values is not None else [20.0] * n

    df = pd.DataFrame(
        {
            "Date": dates,
            "Price": prices,
            "Public_Total_Vol": [1_000_000] * n,
            "EMA200": [price_start * 0.9] * n,
            "DP_Total_Vol_Raw": [int(d * 10_000) for d in dom],
            "DP_Weighted_Net_CVD": cvd,
            "DP_CVD_Intraday": [c * 0.6 for c in cvd],
            "DP_CVD_Block": [c * 0.4 for c in cvd],
            "DP_Weighted_Passive_Vol": [50_000.0] * n,
            "DP_Whale_Trade_Count": [0] * n,
            "DP_Block_Buy_Vol": [10_000] * n,
            "DP_Block_Sell_Vol": [5_000] * n,
        }
    )
    return df
