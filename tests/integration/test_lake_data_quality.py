"""
test_lake_data_quality.py — Integration tests: schema, duplicates, null values.

Validates that after ingestion the lake files are internally consistent:
  - No duplicate (ticker, date) rows (would double-count volume/CVD)
  - All required columns present (schema completeness)
  - No all-null rows in critical columns
  - Volume values are positive (no zero-volume phantom sessions)

Markers:
    @pytest.mark.integration — requires real lake files on disk.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[2]
MAIN_LAKE = REPO_ROOT / "whale_pool_lake.parquet"
LEGACY_LAKE = REPO_ROOT / "whale_pool_lake_legacy.parquet"
BETA_LAKE = REPO_ROOT / "whale_pool_lake_beta.parquet"

# Required columns for MAIN lake (dual-stream tiered CVD schema)
MAIN_REQUIRED_COLUMNS = [
    "ticker",
    "date",
    "DP_Total_Vol_Raw",
    "DP_CVD_Block",
    "DP_Block_Buy_Vol",
    "DP_Block_Sell_Vol",
    "DP_Whale_Trade_Count",
    # Intraday CVD tiers — these are the core innovation, must all be present
    "DP_CVD_Intraday_t10k_50k",
    "DP_CVD_Intraday_t50k_150k",
    "DP_CVD_Intraday_t150k_500k",
    "DP_CVD_Intraday_t500k_2m",
    "DP_CVD_Intraday_t2m_5m",
    "DP_CVD_Intraday_t5m_plus",
]

# Required columns for LEGACY lake (weighted CVD v1 schema)
LEGACY_REQUIRED_COLUMNS = [
    "ticker",
    "date",
    "DP_Weighted_Net_CVD",
    "DP_Weighted_Passive_Vol",
    "DP_Total_Vol_Raw",
]

# Required columns for BETA lake (experimental tiered CVD schema — no DP_CVD_Intraday aggregate)
BETA_REQUIRED_COLUMNS = [
    "ticker",
    "date",
    "DP_Total_Vol_Raw",
    "DP_CVD_Block",
    "DP_Block_Buy_Vol",
    "DP_Block_Sell_Vol",
    "DP_Whale_Trade_Count",
    "DP_CVD_Intraday_t10k_50k",
    "DP_CVD_Intraday_t50k_150k",
    "DP_CVD_Intraday_t150k_500k",
    "DP_CVD_Intraday_t500k_2m",
    "DP_CVD_Intraday_t2m_5m",
    "DP_CVD_Intraday_t5m_plus",
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _load_lake(lake_path: Path) -> pl.DataFrame | None:
    """
    Loads a Parquet lake file into a DataFrame.

    Args:
        lake_path (Path): Path to the .parquet lake file.

    Returns:
        pl.DataFrame | None: DataFrame or None if file missing/unreadable.
    """
    if not lake_path.exists():
        return None
    try:
        return pl.read_parquet(lake_path)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Tests — MAIN lake
# ---------------------------------------------------------------------------
@pytest.mark.integration
class TestMainLakeDataQuality:
    """Schema, duplicate, and null checks for the MAIN whale lake."""

    def test_main_lake_readable(self) -> None:
        """Lake file must be readable as a valid Parquet file."""
        df = _load_lake(MAIN_LAKE)
        assert df is not None, f"❌ Cannot read {MAIN_LAKE} — corrupted or missing"

    def test_main_lake_schema_complete(self) -> None:
        """All required columns must be present in the main lake schema."""
        df = _load_lake(MAIN_LAKE)
        if df is None:
            pytest.skip("Lake not found")

        missing_cols = [c for c in MAIN_REQUIRED_COLUMNS if c not in df.columns]
        assert not missing_cols, (
            "❌ Missing columns in whale_pool_lake.parquet:\n"
            + "\n".join(f"  • {c}" for c in missing_cols)
            + "\n\nSchema mismatch — run: make build  to rebuild lake"
        )

    def test_main_lake_no_ticker_date_duplicates(self) -> None:
        """
        No (ticker, date) pair may appear more than once.
        Duplicates mean update_data_lake() deduplication failed — volume is double-counted.
        """
        df = _load_lake(MAIN_LAKE)
        if df is None:
            pytest.skip("Lake not found")

        dup_count = len(df) - len(df.unique(subset=["ticker", "date"]))
        assert dup_count == 0, (
            f"❌ {dup_count} duplicate (ticker, date) rows in whale_pool_lake.parquet.\n"
            "Volume and CVD are being DOUBLE-COUNTED for these sessions."
        )

    def test_main_lake_no_null_volume(self) -> None:
        """DP_Total_Vol_Raw must never be null — every session has some volume."""
        df = _load_lake(MAIN_LAKE)
        if df is None:
            pytest.skip("Lake not found")
        if "DP_Total_Vol_Raw" not in df.columns:
            pytest.skip("Column DP_Total_Vol_Raw missing")

        null_count = df["DP_Total_Vol_Raw"].null_count()
        assert null_count == 0, (
            f"❌ {null_count} null values in DP_Total_Vol_Raw — phantom sessions detected"
        )

    def test_main_lake_no_zero_volume_sessions(self) -> None:
        """
        DP_Total_Vol_Raw must be > 0 for every row.
        Zero-volume sessions indicate a failed or empty CSV was ingested.
        """
        df = _load_lake(MAIN_LAKE)
        if df is None:
            pytest.skip("Lake not found")
        if "DP_Total_Vol_Raw" not in df.columns:
            pytest.skip("Column DP_Total_Vol_Raw missing")

        zero_rows = df.filter(pl.col("DP_Total_Vol_Raw") <= 0)
        if len(zero_rows) > 0:
            sample = zero_rows.select(["ticker", "date", "DP_Total_Vol_Raw"]).head(5)
            pytest.fail(f"❌ {len(zero_rows)} zero/negative volume row(s) in lake:\n{sample}")

    def test_main_lake_tier_columns_not_all_zero(self) -> None:
        """
        At least some tier columns must have non-zero values.
        All-zero tiers = ingestion silently failed to classify any trades.
        """
        df = _load_lake(MAIN_LAKE)
        if df is None:
            pytest.skip("Lake not found")

        tier_cols = [c for c in MAIN_REQUIRED_COLUMNS if "CVD_Intraday" in c]
        all_zero_tiers = []
        for col in tier_cols:
            if col in df.columns:
                total = df[col].abs().sum()
                if total == 0:
                    all_zero_tiers.append(col)

        # Warn if ALL intraday tiers are zero — but only fail if > 80% are zero
        if len(all_zero_tiers) >= len(tier_cols) * 0.8:
            pytest.fail(
                f"❌ {len(all_zero_tiers)}/{len(tier_cols)} intraday CVD tier columns "
                f"are entirely zero:\n"
                + "\n".join(f"  • {c}" for c in all_zero_tiers)
                + "\n\nIngestion may have failed to classify trades into tiers."
            )


# ---------------------------------------------------------------------------
# Tests — LEGACY lake
# ---------------------------------------------------------------------------
@pytest.mark.integration
class TestLegacyLakeDataQuality:
    """Schema, duplicate, and null checks for the LEGACY whale lake."""

    def test_legacy_lake_readable(self) -> None:
        """Legacy lake file must be readable as a valid Parquet file."""
        df = _load_lake(LEGACY_LAKE)
        assert df is not None, f"❌ Cannot read {LEGACY_LAKE}"

    def test_legacy_lake_schema_complete(self) -> None:
        """All required legacy columns must be present."""
        df = _load_lake(LEGACY_LAKE)
        if df is None:
            pytest.skip("Legacy lake not found")

        missing_cols = [c for c in LEGACY_REQUIRED_COLUMNS if c not in df.columns]
        assert not missing_cols, (
            "❌ Missing columns in whale_pool_lake_legacy.parquet:\n"
            + "\n".join(f"  • {c}" for c in missing_cols)
        )

    def test_legacy_lake_no_ticker_date_duplicates(self) -> None:
        """No (ticker, date) duplicates in legacy lake."""
        df = _load_lake(LEGACY_LAKE)
        if df is None:
            pytest.skip("Legacy lake not found")

        dup_count = len(df) - len(df.unique(subset=["ticker", "date"]))
        assert dup_count == 0, f"❌ {dup_count} duplicate (ticker, date) rows in legacy lake."

    def test_legacy_lake_weighted_cvd_not_all_null(self) -> None:
        """DP_Weighted_Net_CVD must have at least some non-null values."""
        df = _load_lake(LEGACY_LAKE)
        if df is None:
            pytest.skip("Legacy lake not found")
        if "DP_Weighted_Net_CVD" not in df.columns:
            pytest.skip("Column missing")

        non_null = len(df) - df["DP_Weighted_Net_CVD"].null_count()
        assert non_null > 0, "❌ DP_Weighted_Net_CVD is entirely null in legacy lake"


# ---------------------------------------------------------------------------
# Tests — BETA lake
# ---------------------------------------------------------------------------
@pytest.mark.integration
class TestBetaLakeDataQuality:
    """Schema, duplicate, and null checks for the BETA whale lake."""

    def test_beta_lake_readable(self) -> None:
        """Beta lake file must be readable as a valid Parquet file."""
        df = _load_lake(BETA_LAKE)
        assert df is not None, f"❌ Cannot read {BETA_LAKE} — corrupted or missing"

    def test_beta_lake_schema_complete(self) -> None:
        """All required beta columns must be present."""
        df = _load_lake(BETA_LAKE)
        if df is None:
            pytest.skip("Beta lake not found")

        missing_cols = [c for c in BETA_REQUIRED_COLUMNS if c not in df.columns]
        assert not missing_cols, (
            "❌ Missing columns in whale_pool_lake_beta.parquet:\n"
            + "\n".join(f"  • {c}" for c in missing_cols)
            + "\n\nSchema mismatch — run: make buildall  to rebuild lake"
        )

    def test_beta_lake_no_ticker_date_duplicates(self) -> None:
        """No (ticker, date) duplicates in beta lake."""
        df = _load_lake(BETA_LAKE)
        if df is None:
            pytest.skip("Beta lake not found")

        dup_count = len(df) - len(df.unique(subset=["ticker", "date"]))
        assert dup_count == 0, (
            f"❌ {dup_count} duplicate (ticker, date) rows in whale_pool_lake_beta.parquet.\n"
            "Volume and CVD are being DOUBLE-COUNTED for these sessions."
        )

    def test_beta_lake_no_null_volume(self) -> None:
        """DP_Total_Vol_Raw must never be null in beta lake."""
        df = _load_lake(BETA_LAKE)
        if df is None:
            pytest.skip("Beta lake not found")
        if "DP_Total_Vol_Raw" not in df.columns:
            pytest.skip("Column DP_Total_Vol_Raw missing")

        null_count = df["DP_Total_Vol_Raw"].null_count()
        assert null_count == 0, (
            f"❌ {null_count} null values in DP_Total_Vol_Raw in beta lake — phantom sessions detected"
        )

    def test_beta_lake_no_zero_volume_sessions(self) -> None:
        """DP_Total_Vol_Raw must be > 0 for every row in beta lake."""
        df = _load_lake(BETA_LAKE)
        if df is None:
            pytest.skip("Beta lake not found")
        if "DP_Total_Vol_Raw" not in df.columns:
            pytest.skip("Column DP_Total_Vol_Raw missing")

        zero_rows = df.filter(pl.col("DP_Total_Vol_Raw") <= 0)
        if len(zero_rows) > 0:
            sample = zero_rows.select(["ticker", "date", "DP_Total_Vol_Raw"]).head(5)
            pytest.fail(f"❌ {len(zero_rows)} zero/negative volume row(s) in beta lake:\n{sample}")

    def test_beta_lake_tier_columns_not_all_zero(self) -> None:
        """
        At least some beta tier columns must have non-zero values.
        All-zero tiers = beta ingestion silently failed to classify any trades.
        """
        df = _load_lake(BETA_LAKE)
        if df is None:
            pytest.skip("Beta lake not found")

        tier_cols = [c for c in BETA_REQUIRED_COLUMNS if "CVD_Intraday" in c]
        all_zero_tiers = []
        for col in tier_cols:
            if col in df.columns:
                total = df[col].abs().sum()
                if total == 0:
                    all_zero_tiers.append(col)

        if len(all_zero_tiers) >= len(tier_cols) * 0.8:
            pytest.fail(
                f"❌ {len(all_zero_tiers)}/{len(tier_cols)} intraday CVD tier columns "
                f"are entirely zero in beta lake:\n"
                + "\n".join(f"  • {c}" for c in all_zero_tiers)
                + "\n\nBeta ingestion may have failed to classify trades into tiers."
            )
