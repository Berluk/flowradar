"""
tests/test_volume_profile_service.py

Unit tests for services/volume_profile_service.py — Task 6: adaptive bucket size.

All tests run without live CSV files by injecting a minimal temp feed directory.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from services.volume_profile_service import _VALID_BUCKETS, _compute

# ---------------------------------------------------------------------------
# Helper — minimal feed CSV factory
# ---------------------------------------------------------------------------


def _write_csv(path: Path, rows: list[dict]) -> None:
    """Write a minimal dark-pool EOD CSV with required columns."""
    fieldnames = ["ticker", "price", "size", "premium"]
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _make_feed(tmp_path: Path, prices: list[float], ticker: str = "TEST") -> Path:
    """Creates a feed directory with one CSV file containing the given prices."""
    feed_dir = tmp_path / "dark_pool_feed"
    feed_dir.mkdir()
    csv_file = feed_dir / "dp-eod-report-2026-04-14.csv"
    rows = [
        {"ticker": ticker, "price": str(p), "size": "1000", "premium": str(p * 1000)}
        for p in prices
    ]
    _write_csv(csv_file, rows)
    return feed_dir


# ---------------------------------------------------------------------------
# auto-bucket tests (bucket=0.0)
# ---------------------------------------------------------------------------


class TestAutoBucket:
    """Tests for auto-bucket mode (bucket=0.0)."""

    def test_high_price_stock_gets_larger_bucket(self, tmp_path):
        """$500 stock: 0.5% × $500 = $2.50 bucket (rounded to nearest $0.25)."""
        feed_dir = _make_feed(tmp_path, prices=[500.0] * 10)
        result = _compute("TEST", days=1, bucket=0.0, feed_dir=feed_dir)
        assert result["bucket"] == pytest.approx(2.50, abs=0.01)

    def test_mid_price_stock_gets_floor_bucket(self, tmp_path):
        """$100 stock: 0.5% × $100 = $0.50 bucket (at floor)."""
        feed_dir = _make_feed(tmp_path, prices=[100.0] * 10)
        result = _compute("TEST", days=1, bucket=0.0, feed_dir=feed_dir)
        assert result["bucket"] == pytest.approx(0.50, abs=0.01)

    def test_low_price_stock_hits_floor(self, tmp_path):
        """$15 stock: 0.5% × $15 = $0.075 → floored to $0.50."""
        feed_dir = _make_feed(tmp_path, prices=[15.0] * 10)
        result = _compute("TEST", days=1, bucket=0.0, feed_dir=feed_dir)
        assert result["bucket"] == pytest.approx(0.50, abs=0.01)

    def test_auto_bucket_rounds_to_quarter(self, tmp_path):
        """$200 stock: 0.5% × $200 = $1.00 → rounds to $1.00 (nearest $0.25)."""
        feed_dir = _make_feed(tmp_path, prices=[200.0] * 10)
        result = _compute("TEST", days=1, bucket=0.0, feed_dir=feed_dir)
        assert result["bucket"] == pytest.approx(1.00, abs=0.01)

    def test_auto_mode_produces_bars(self, tmp_path):
        """Auto-mode must still return at least one bar."""
        feed_dir = _make_feed(tmp_path, prices=[150.0, 151.0, 152.0])
        result = _compute("TEST", days=1, bucket=0.0, feed_dir=feed_dir)
        assert len(result["bars"]) >= 1


# ---------------------------------------------------------------------------
# Explicit bucket override still works
# ---------------------------------------------------------------------------


class TestExplicitBucketOverride:
    """Passing an explicit bucket (0.5, 1.0, 2.0) must not trigger auto-mode."""

    @pytest.mark.parametrize("explicit_bucket", [0.5, 1.0, 2.0])
    def test_explicit_bucket_preserved(self, tmp_path, explicit_bucket):
        """Explicit bucket values must be stored verbatim in the payload."""
        feed_dir = _make_feed(tmp_path, prices=[100.0, 100.5, 101.0])
        result = _compute("TEST", days=1, bucket=explicit_bucket, feed_dir=feed_dir)
        assert result["bucket"] == pytest.approx(explicit_bucket, abs=0.001)


# ---------------------------------------------------------------------------
# _VALID_BUCKETS includes 0.0
# ---------------------------------------------------------------------------


class TestValidBuckets:
    def test_zero_is_valid_bucket(self):
        """0.0 must be in _VALID_BUCKETS to pass validation in get_volume_profile()."""
        assert 0.0 in _VALID_BUCKETS
