"""
test_oi_swing_router.py — HTTP contract tests for backend/routers/oi_swing.py

Coverage:
    POST /api/v1/swing/scan
        — non-CSV file → 400
        — pipeline success → 200 with scan_summary + setups keys
        — pipeline raises → 422

    POST /api/v1/swing/analyze/batch
        — empty setups body → 400
        — SSE stream emits chunk / done events

    POST /api/v1/swing/analyze/ticker
        — missing dark_pool_context → 400
        — missing ticker fields → 400
        — SSE stream emits chunk / done events

All expensive I/O (Polars lake reads, Gemini API) is mocked at the module
boundary so tests are fast, deterministic, and require no real data files.
"""
from __future__ import annotations

import io
import json
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from backend.main import app

client = TestClient(app, raise_server_exceptions=False)

# ---------------------------------------------------------------------------
# Shared mock payloads
# ---------------------------------------------------------------------------

_MOCK_SCAN_RESULT = {
    "scan_summary": {
        "scan_date": "2026-03-16",
        "total_qualified": 2,
        "bullish_count": 1,
        "bearish_count": 1,
        "convergent_count": 1,
        "divergent_count": 1,
        "new_position_count": 0,
    },
    "setups": [
        {
            "underlying_symbol": "AAPL",
            "option_type": "CALL",
            "strike": 200.0,
            "dte": 4,
            "scan_date": "2026-03-16",
            "spike_tier": "1000%+",
            "directional_bias": "BULLISH",
            "ask_ratio": 0.71,
            "prev_total_premium": 750_000.0,
            "near_earnings": False,
            "is_etf": False,
            "oi_diff_plain": 5500,
            "curr_oi": 6000,
            "last_oi": 500,
            "dark_pool_context": {
                "status": "FOUND",
                "confluence_status": "CONVERGENT",
                "dp_bias_label": "BULLISH",
                "dp_computed_net_cvd": 5_000_000.0,
                "dp_whale_trades": 37,
                "dp_total_vol": 16_000_000,
                "sessions_found": 3,
            },
        }
    ],
}

_VALID_SETUP = _MOCK_SCAN_RESULT["setups"][0]

_CSV_BYTES = (
    b"option_symbol,underlying_symbol,strike,dte,curr_oi,last_oi,oi_diff_plain\n"
    b"AAPL260420C00200000,AAPL,200.0,35,6000,500,5500\n"
)


# ===========================================================================
# POST /api/v1/swing/scan
# ===========================================================================

class TestScanEndpoint:

    def test_rejects_non_csv_file(self):
        res = client.post(
            "/api/v1/swing/scan",
            files={"file": ("report.xlsx", b"data", "application/octet-stream")},
        )
        assert res.status_code == 400
        assert "csv" in res.json()["detail"].lower()

    def test_returns_200_with_valid_csv_and_mocked_pipeline(self):
        with patch(
            "backend.routers.oi_swing.anyio.to_thread.run_sync",
            new_callable=AsyncMock,
            return_value=_MOCK_SCAN_RESULT,
        ):
            res = client.post(
                "/api/v1/swing/scan",
                files={"file": ("chain-oi-changes-2026-03-16.csv",
                                _CSV_BYTES, "text/csv")},
            )
        assert res.status_code == 200
        data = res.json()
        assert "scan_summary" in data
        assert "setups" in data
        assert data["scan_summary"]["scan_date"] == "2026-03-16"

    def test_scan_summary_structure_correct(self):
        with patch(
            "backend.routers.oi_swing.anyio.to_thread.run_sync",
            new_callable=AsyncMock,
            return_value=_MOCK_SCAN_RESULT,
        ):
            res = client.post(
                "/api/v1/swing/scan",
                files={"file": ("chain-oi-changes-2026-03-16.csv",
                                _CSV_BYTES, "text/csv")},
            )
        summary = res.json()["scan_summary"]
        assert summary["total_qualified"] == 2
        assert "bullish_count" in summary
        assert "bearish_count" in summary

    def test_pipeline_exception_returns_422(self):
        with patch(
            "backend.routers.oi_swing.anyio.to_thread.run_sync",
            new_callable=AsyncMock,
            side_effect=Exception("Polars schema mismatch"),
        ):
            res = client.post(
                "/api/v1/swing/scan",
                files={"file": ("chain-oi-changes-2026-03-16.csv",
                                _CSV_BYTES, "text/csv")},
            )
        assert res.status_code == 422
        assert "Scan pipeline failed" in res.json()["detail"]

    def test_top_n_query_param_accepted(self):
        with patch(
            "backend.routers.oi_swing.anyio.to_thread.run_sync",
            new_callable=AsyncMock,
            return_value=_MOCK_SCAN_RESULT,
        ):
            res = client.post(
                "/api/v1/swing/scan?top_n=25",
                files={"file": ("chain-oi-changes-2026-03-16.csv",
                                _CSV_BYTES, "text/csv")},
            )
        assert res.status_code == 200

    def test_top_n_above_max_rejected(self):
        res = client.post(
            "/api/v1/swing/scan?top_n=201",
            files={"file": ("chain-oi-changes-2026-03-16.csv",
                            _CSV_BYTES, "text/csv")},
        )
        assert res.status_code == 422   # FastAPI validation


# ===========================================================================
# POST /api/v1/swing/analyze/batch
# ===========================================================================

class TestAnalyzeBatchEndpoint:

    def test_empty_setups_returns_400(self):
        res = client.post(
            "/api/v1/swing/analyze/batch",
            json={"setups": [], "locale": "en"},
        )
        assert res.status_code == 400
        assert "empty" in res.json()["detail"].lower()

    def test_sse_stream_contains_chunk_events(self):
        """SSE response must include at least one 'event: chunk' line."""

        async def _mock_gen(*_args, **_kwargs):
            yield "Analysis result: CONVERGENT setup detected."

        with patch(
            "backend.services.gemini_oi_service.stream_batch_summary",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/batch",
                json={"setups": [_VALID_SETUP], "locale": "en"},
            )

        assert res.status_code == 200
        assert "event: chunk" in res.text

    def test_sse_stream_contains_done_event(self):
        """SSE response must end with a 'event: done' line."""

        async def _mock_gen(*_args, **_kwargs):
            yield "text"

        with patch(
            "backend.services.gemini_oi_service.stream_batch_summary",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/batch",
                json={"setups": [_VALID_SETUP], "locale": "en"},
            )

        assert "event: done" in res.text

    def test_sse_done_payload_contains_total_setups(self):
        """done event data must include total_setups count."""

        async def _mock_gen(*_args, **_kwargs):
            yield "ok"

        with patch(
            "backend.services.gemini_oi_service.stream_batch_summary",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/batch",
                json={"setups": [_VALID_SETUP], "locale": "en"},
            )

        # Parse the done event data line
        done_data = None
        current_event = ""
        for line in res.text.splitlines():
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and current_event == "done":
                done_data = json.loads(line.split(":", 1)[1].strip())
                break

        assert done_data is not None
        assert done_data["total_setups"] == 1

    def test_gemini_error_emits_error_event(self):
        """RuntimeError from gemini service must produce an 'event: error' line."""

        async def _mock_gen(*_args, **_kwargs):
            raise RuntimeError("GEMINI_API_KEY not set")
            yield  # make it an async generator

        with patch(
            "backend.services.gemini_oi_service.stream_batch_summary",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/batch",
                json={"setups": [_VALID_SETUP], "locale": "en"},
            )

        assert "event: error" in res.text


# ===========================================================================
# POST /api/v1/swing/analyze/ticker
# ===========================================================================

class TestAnalyzeTickerEndpoint:

    def test_missing_dark_pool_context_returns_400(self):
        setup_without_dp = {k: v for k, v in _VALID_SETUP.items()
                            if k != "dark_pool_context"}
        res = client.post(
            "/api/v1/swing/analyze/ticker",
            json={"setup": setup_without_dp, "locale": "en"},
        )
        assert res.status_code == 400
        assert "dark_pool_context" in res.json()["detail"]

    def test_missing_ticker_field_returns_400(self):
        setup_no_ticker = {
            "option_type": "CALL",
            "strike": 200.0,
            "dte": 4,
            "dark_pool_context": {"confluence_status": "CONVERGENT"},
        }
        res = client.post(
            "/api/v1/swing/analyze/ticker",
            json={"setup": setup_no_ticker, "locale": "en"},
        )
        assert res.status_code == 400

    def test_empty_setup_returns_400(self):
        res = client.post(
            "/api/v1/swing/analyze/ticker",
            json={"setup": {}, "locale": "en"},
        )
        assert res.status_code == 400

    def test_sse_stream_contains_chunk_event(self):
        async def _mock_gen(*_args, **_kwargs):
            yield "AAPL deep-dive: conviction 8/10"

        with patch(
            "backend.services.gemini_oi_service.stream_swing_interpretation",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/ticker",
                json={"setup": _VALID_SETUP, "locale": "en"},
            )

        assert res.status_code == 200
        assert "event: chunk" in res.text

    def test_sse_done_payload_contains_ticker(self):
        async def _mock_gen(*_args, **_kwargs):
            yield "ok"

        with patch(
            "backend.services.gemini_oi_service.stream_swing_interpretation",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/ticker",
                json={"setup": _VALID_SETUP, "locale": "en"},
            )

        done_data = None
        current_event = ""
        for line in res.text.splitlines():
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and current_event == "done":
                done_data = json.loads(line.split(":", 1)[1].strip())
                break

        assert done_data is not None
        assert done_data["ticker"] == "AAPL"

    def test_gemini_error_emits_error_event(self):
        async def _mock_gen(*_args, **_kwargs):
            raise RuntimeError("model overloaded")
            yield

        with patch(
            "backend.services.gemini_oi_service.stream_swing_interpretation",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/ticker",
                json={"setup": _VALID_SETUP, "locale": "en"},
            )

        assert "event: error" in res.text

    def test_polish_locale_forwarded(self):
        """locale='pl' must be passed through to the gemini service."""
        received_locale: list[str] = []

        async def _mock_gen(setup, locale="en"):
            received_locale.append(locale)
            yield "ok"

        with patch(
            "backend.services.gemini_oi_service.stream_swing_interpretation",
            side_effect=_mock_gen,
        ):
            client.post(
                "/api/v1/swing/analyze/ticker",
                json={"setup": _VALID_SETUP, "locale": "pl"},
            )

        assert received_locale == ["pl"]

