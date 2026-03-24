"""
test_lake_upload_api.py - Integration tests for the CSV upload endpoint.

Verifies that POST /api/lake/upload/ correctly:
  - Rejects missing files with an SSE error event
  - Rejects non-CSV files with an SSE error event
  - Accepts a valid CSV and streams SSE events (log -> integrity -> done)
  - Emits the final done event with session counts for all 3 lakes (Main/Legacy/Beta)
  - Emits [MAIN], [LEGACY], [BETA] log events -- universal ingestion invariant
  - Emits an integrity event with a pass/fail verdict

Synthetic CSV uploads use a far-future date (2099-*) so they never overlap
real data. A module-scoped autouse fixture cleans up those rows from all three
Parquet lakes after the test session completes, preventing gap-detection
false positives in test_lake_calendar_integrity.py.

Markers:
    @pytest.mark.integration - requires Django settings and writable filesystem.
"""

from __future__ import annotations

import io
from pathlib import Path

import polars as pl
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

_LAKES = [
    REPO_ROOT / "whale_pool_lake.parquet",
    REPO_ROOT / "whale_pool_lake_legacy.parquet",
    REPO_ROOT / "whale_pool_lake_beta.parquet",
]

_SYNTHETIC_DATE_PREFIX = "2099-"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_sse(raw: bytes) -> list[dict[str, str]]:
    """
    Parses raw SSE bytes into a list of event dicts.

    Args:
        raw (bytes): Raw SSE response body.

    Returns:
        list[dict[str, str]]: Ordered list of {'event': ..., 'data': ...} dicts.
    """
    text = raw.decode("utf-8", errors="replace")
    events = []
    for block in text.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        event_type = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_type = line.removeprefix("event:").strip()
            elif line.startswith("data:"):
                data_lines.append(line.removeprefix("data:").strip())
        if data_lines:
            events.append({"event": event_type, "data": "\n".join(data_lines)})
    return events


def _make_minimal_csv(date: str = "2099-01-01") -> bytes:
    """
    Builds a minimal dark pool EOD CSV with a single synthetic whale trade.

    Uses a far-future date so it never overlaps real lake data.
    size=5000 shares at $20 = $100k premium -- qualifies as a whale trade.

    Args:
        date (str): Trading date in YYYY-MM-DD format.

    Returns:
        bytes: UTF-8 encoded CSV content.
    """
    header = (
        "ticker,date,time,price,size,premium,"
        "nbbo_bid,nbbo_ask,sale_cond_codes,ext_hour_sold_codes,trade_code,canceled\n"
    )
    row = f"TEST,{date},10:00:00,20.00,5000,100000.00,19.90,20.10,,,,f\n"
    return (header + row).encode("utf-8")


def _remove_synthetic_rows_from_lakes() -> None:
    """
    Removes all rows with dates starting with _SYNTHETIC_DATE_PREFIX from all 3 lakes
    and deletes the corresponding CSV files from dark_pool_feed/.

    Called by the cleanup fixture after each test module run.
    """
    # Clean Parquet lakes
    for lake_path in _LAKES:
        if not lake_path.exists():
            continue
        try:
            df = pl.read_parquet(lake_path)
            cleaned = df.filter(~pl.col("date").str.starts_with(_SYNTHETIC_DATE_PREFIX))
            if len(cleaned) < len(df):
                cleaned.write_parquet(lake_path)
        except Exception:
            pass

    # Clean synthetic CSVs from dark_pool_feed/
    feed_dir = REPO_ROOT / "dark_pool_feed"
    if feed_dir.exists():
        for csv_file in feed_dir.glob(f"dp-eod-report-{_SYNTHETIC_DATE_PREFIX}*.csv"):
            try:
                csv_file.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module", autouse=True)
def cleanup_synthetic_lake_dates():
    """
    Removes synthetic 2099-* rows from all Parquet lakes after the test module finishes.

    Prevents synthetic test data from polluting real lake files and breaking
    gap-detection tests in test_lake_calendar_integrity.py.
    """
    yield
    _remove_synthetic_rows_from_lakes()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
@pytest.mark.integration
class TestLakeUploadEndpoint:
    """Tests for POST /api/lake/upload/ SSE streaming endpoint."""

    @pytest.fixture(autouse=True)
    def _client(self, async_client):
        """Provide Django async test client."""
        self.client = async_client

    @pytest.mark.asyncio
    async def test_upload_rejects_missing_file(self) -> None:
        """POST without a file must stream an SSE error event."""
        # Empty data dict -- Django test client builds a valid multipart form
        # with no file key; the endpoint checks request.FILES and yields error.
        response = await self.client.post("/api/lake/upload/main", data={})
        assert response.status_code == 200  # SSE always 200; errors live in stream
        raw = b"".join([chunk async for chunk in response.streaming_content])
        events = _parse_sse(raw)
        error_events = [e for e in events if e["event"] == "error"]
        assert error_events, (
            "Upload without file should yield SSE 'error' event.\nGot events: " + str(events)
        )

    @pytest.mark.asyncio
    async def test_upload_rejects_non_csv(self) -> None:
        """POST with a .txt file must stream an SSE error event."""
        fake_txt = io.BytesIO(b"this is not a csv")
        fake_txt.name = "report.txt"
        response = await self.client.post("/api/lake/upload/main", data={"file": fake_txt})
        assert response.status_code == 200
        raw = b"".join([chunk async for chunk in response.streaming_content])
        events = _parse_sse(raw)
        error_events = [e for e in events if e["event"] == "error"]
        assert error_events, (
            "Upload of .txt file should yield SSE 'error' event.\nGot events: " + str(events)
        )

    @pytest.mark.asyncio
    async def test_upload_valid_csv_streams_done_event(self) -> None:
        """
        POST a minimal valid CSV -- stream must end with a 'done' event
        reporting session counts for all 3 lakes: Main, Legacy, Beta.
        """
        csv_file = io.BytesIO(_make_minimal_csv(date="2099-01-01"))
        csv_file.name = "dp-eod-report-2099-01-01.csv"

        response = await self.client.post("/api/lake/upload/main", data={"file": csv_file})
        assert response.status_code == 200
        raw = b"".join([chunk async for chunk in response.streaming_content])
        events = _parse_sse(raw)

        assert "done" in [e["event"] for e in events], (
            "Upload stream must end with a 'done' event.\n"
            "Got event types: " + str([e["event"] for e in events])
        )
        done_event = next(e for e in events if e["event"] == "done")
        for label in ("Main:", "Legacy:", "Beta:"):
            assert label in done_event["data"], (
                f"'done' event must report counts for all 3 lakes (missing '{label}').\n"
                f"Got: {done_event['data']}"
            )

    @pytest.mark.asyncio
    async def test_upload_streams_log_events_for_all_lakes(self) -> None:
        """
        Each of the 3 lake ingestion phases must emit at least one 'log' event
        labelled [MAIN], [LEGACY], and [BETA].

        This is the SSE-level assertion of the universal ingestion invariant:
        one upload must always ingest all three lakes.
        """
        csv_file = io.BytesIO(_make_minimal_csv(date="2099-01-02"))
        csv_file.name = "dp-eod-report-2099-01-02.csv"

        response = await self.client.post("/api/lake/upload/main", data={"file": csv_file})
        raw = b"".join([chunk async for chunk in response.streaming_content])
        events = _parse_sse(raw)

        log_data = " ".join(e["data"] for e in events if e["event"] == "log")
        for label in ("[MAIN]", "[LEGACY]", "[BETA]"):
            assert label in log_data, (
                f"No 'log' event with label {label} in stream -- "
                f"universal ingestion invariant violated.\n"
                f"Log data (first 400 chars): {log_data[:400]}"
            )

    @pytest.mark.asyncio
    async def test_upload_streams_integrity_event(self) -> None:
        """
        After successful ingestion an 'integrity' event must be emitted
        with a pass/fail verdict -- confirms post-ingest checks ran.
        """
        csv_file = io.BytesIO(_make_minimal_csv(date="2099-01-03"))
        csv_file.name = "dp-eod-report-2099-01-03.csv"

        response = await self.client.post("/api/lake/upload/main", data={"file": csv_file})
        raw = b"".join([chunk async for chunk in response.streaming_content])
        events = _parse_sse(raw)

        integrity_events = [e for e in events if e["event"] == "integrity"]
        assert integrity_events, (
            "No 'integrity' event emitted after upload -- post-ingest checks not running.\n"
            "Got event types: " + str([e["event"] for e in events])
        )
        final = integrity_events[-1]["data"]
        has_verdict = (
            "passed" in final.lower()
            or "failed" in final.lower()
            or "\u2705" in final  # ✅
            or "\u274c" in final  # ❌
        )
        assert has_verdict, f"Final integrity event must contain a pass/fail verdict.\nGot: {final}"
