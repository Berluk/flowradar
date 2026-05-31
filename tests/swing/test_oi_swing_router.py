"""
test_oi_swing_router.py — HTTP contract tests for apps/oi_swing/views.py

Coverage:
    POST /api/v1/swing/scan
        — non-CSV file → 400
        — pipeline success → 200 with scan_summary + setups keys
        — pipeline raises → 422
        — top_n above max is clamped (returns 200, not 422)

    POST /api/v1/swing/analyze/batch
        — empty setups body → 400 (SSE error stream)
        — SSE stream emits chunk / done events

    POST /api/v1/swing/analyze/ticker
        — missing dark_pool_context → 400 (SSE error stream)
        — missing ticker fields → 400 (SSE error stream)
        — empty setup → 400 (SSE error stream)
        — SSE stream emits chunk / done events

All expensive I/O (Polars lake reads, Gemini API) is mocked at the module
boundary so tests are fast, deterministic, and require no real data files.

Migrated from FastAPI TestClient → DRF APIClient in Phase 3.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import sys
from unittest.mock import AsyncMock, patch

from rest_framework.test import APIClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

client = APIClient()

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


def _get_sse_text(response) -> str:
    """Return full SSE body from either a regular or streaming response.

    Django async views return StreamingHttpResponse with an async generator.
    The sync APIClient does not consume it — we must iterate it here using
    asyncio.run() so the generator actually executes (including any mocked calls).
    """
    if hasattr(response, "streaming_content"):
        content = response.streaming_content
        if inspect.isasyncgen(content):

            async def _collect():
                parts: list[bytes] = []
                async for chunk in content:
                    parts.append(chunk if isinstance(chunk, bytes) else chunk.encode())
                return b"".join(parts)

            return asyncio.run(_collect()).decode("utf-8")
        return b"".join(content).decode("utf-8")
    return response.content.decode("utf-8")


# ===========================================================================
# POST /api/v1/swing/scan
# ===========================================================================


class TestScanEndpoint:
    def test_rejects_non_csv_file(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        xlsx = SimpleUploadedFile("report.xlsx", b"data", content_type="application/octet-stream")
        res = client.post("/api/v1/swing/scan", data={"file": xlsx}, format="multipart")
        assert res.status_code == 400
        assert "csv" in res.json()["detail"].lower()

    def test_returns_200_with_valid_csv_and_mocked_pipeline(self):
        from io import BytesIO

        csv_file = BytesIO(_CSV_BYTES)
        csv_file.name = "chain-oi-changes-2026-03-16.csv"

        with patch(
            "apps.oi_swing.views.anyio.to_thread.run_sync",
            new_callable=AsyncMock,
            return_value=_MOCK_SCAN_RESULT,
        ):
            res = client.post(
                "/api/v1/swing/scan",
                data={"file": csv_file},
                format="multipart",
            )
        assert res.status_code == 200
        data = res.json()
        assert "scan_summary" in data
        assert "setups" in data
        assert data["scan_summary"]["scan_date"] == "2026-03-16"

    def test_scan_summary_structure_correct(self):
        from io import BytesIO

        csv_file = BytesIO(_CSV_BYTES)
        csv_file.name = "chain-oi-changes-2026-03-16.csv"

        with patch(
            "apps.oi_swing.views.anyio.to_thread.run_sync",
            new_callable=AsyncMock,
            return_value=_MOCK_SCAN_RESULT,
        ):
            res = client.post(
                "/api/v1/swing/scan",
                data={"file": csv_file},
                format="multipart",
            )
        summary = res.json()["scan_summary"]
        assert summary["total_qualified"] == 2
        assert "bullish_count" in summary
        assert "bearish_count" in summary

    def test_pipeline_exception_returns_422(self):
        from io import BytesIO

        csv_file = BytesIO(_CSV_BYTES)
        csv_file.name = "chain-oi-changes-2026-03-16.csv"

        with patch(
            "apps.oi_swing.views.anyio.to_thread.run_sync",
            new_callable=AsyncMock,
            # First call: _validate_oi_chain_csv → None (pass)
            # Second call: _run_scan_pipeline → raises
            side_effect=[None, Exception("Polars schema mismatch")],
        ):
            res = client.post(
                "/api/v1/swing/scan",
                data={"file": csv_file},
                format="multipart",
            )
        assert res.status_code == 422
        assert "Scan pipeline failed" in res.json()["detail"]

    def test_top_n_query_param_accepted(self):
        from io import BytesIO

        csv_file = BytesIO(_CSV_BYTES)
        csv_file.name = "chain-oi-changes-2026-03-16.csv"

        with patch(
            "apps.oi_swing.views.anyio.to_thread.run_sync",
            new_callable=AsyncMock,
            return_value=_MOCK_SCAN_RESULT,
        ):
            res = client.post(
                "/api/v1/swing/scan?top_n=25",
                data={"file": csv_file},
                format="multipart",
            )
        assert res.status_code == 200

    def test_top_n_above_max_is_clamped_not_rejected(self):
        """Django view clamps top_n to 200 max instead of returning 422."""
        from io import BytesIO

        csv_file = BytesIO(_CSV_BYTES)
        csv_file.name = "chain-oi-changes-2026-03-16.csv"

        with patch(
            "apps.oi_swing.views.anyio.to_thread.run_sync",
            new_callable=AsyncMock,
            return_value=_MOCK_SCAN_RESULT,
        ):
            res = client.post(
                "/api/v1/swing/scan?top_n=201",
                data={"file": csv_file},
                format="multipart",
            )
        # Django clamps silently — 200, not 422
        assert res.status_code == 200


# ===========================================================================
# POST /api/v1/swing/analyze/batch
# ===========================================================================


class TestAnalyzeBatchEndpoint:
    def test_empty_setups_returns_error_sse(self):
        res = client.post(
            "/api/v1/swing/analyze/batch",
            data=json.dumps({"setups": [], "locale": "en"}),
            content_type="application/json",
        )
        assert res.status_code == 200  # SSE stream always 200
        body = _get_sse_text(res)
        assert "event: error" in body
        assert "empty" in body.lower()

    def test_sse_stream_contains_chunk_events(self):
        async def _mock_gen(*_args, **_kwargs):
            yield "Analysis result: CONVERGENT setup detected."

        with patch(
            "services.oi_swing_ai_service.stream_batch_summary",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/batch",
                data=json.dumps({"setups": [_VALID_SETUP], "locale": "en"}),
                content_type="application/json",
            )
            body = _get_sse_text(res)

        assert res.status_code == 200
        assert "event: chunk" in body

    def test_sse_stream_contains_done_event(self):
        async def _mock_gen(*_args, **_kwargs):
            yield "text"

        with patch(
            "services.oi_swing_ai_service.stream_batch_summary",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/batch",
                data=json.dumps({"setups": [_VALID_SETUP], "locale": "en"}),
                content_type="application/json",
            )
            body = _get_sse_text(res)

        assert "event: done" in body

    def test_sse_done_payload_contains_total_setups(self):
        async def _mock_gen(*_args, **_kwargs):
            yield "ok"

        with patch(
            "services.oi_swing_ai_service.stream_batch_summary",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/batch",
                data=json.dumps({"setups": [_VALID_SETUP], "locale": "en"}),
                content_type="application/json",
            )
            body = _get_sse_text(res)

        done_data = None
        current_event = ""
        for line in body.splitlines():
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and current_event == "done":
                done_data = json.loads(line.split(":", 1)[1].strip())
                break

        assert done_data is not None
        assert done_data["total_setups"] == 1

    def test_gemini_error_emits_error_event(self):
        async def _mock_gen(*_args, **_kwargs):
            raise RuntimeError("GEMINI_API_KEY not set")
            yield  # make it an async generator

        with patch(
            "services.oi_swing_ai_service.stream_batch_summary",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/batch",
                data=json.dumps({"setups": [_VALID_SETUP], "locale": "en"}),
                content_type="application/json",
            )
            body = _get_sse_text(res)

        assert "event: error" in body


# ===========================================================================
# POST /api/v1/swing/analyze/ticker
# ===========================================================================


class TestAnalyzeTickerEndpoint:
    def test_missing_dark_pool_context_returns_error_sse(self):
        setup_without_dp = {k: v for k, v in _VALID_SETUP.items() if k != "dark_pool_context"}
        res = client.post(
            "/api/v1/swing/analyze/ticker",
            data=json.dumps({"setup": setup_without_dp, "locale": "en"}),
            content_type="application/json",
        )
        assert res.status_code == 200  # SSE stream always 200
        body = _get_sse_text(res)
        assert "event: error" in body
        assert "dark_pool_context" in body

    def test_missing_ticker_field_returns_error_sse(self):
        setup_no_ticker = {
            "option_type": "CALL",
            "strike": 200.0,
            "dte": 4,
            "dark_pool_context": {"confluence_status": "CONVERGENT"},
        }
        res = client.post(
            "/api/v1/swing/analyze/ticker",
            data=json.dumps({"setup": setup_no_ticker, "locale": "en"}),
            content_type="application/json",
        )
        assert res.status_code == 200
        body = _get_sse_text(res)
        assert "event: error" in body

    def test_empty_setup_returns_error_sse(self):
        res = client.post(
            "/api/v1/swing/analyze/ticker",
            data=json.dumps({"setup": {}, "locale": "en"}),
            content_type="application/json",
        )
        assert res.status_code == 200
        assert "event: error" in _get_sse_text(res)

    def test_sse_stream_contains_chunk_event(self):
        async def _mock_gen(*_args, **_kwargs):
            yield "AAPL deep-dive: conviction 8/10"

        with patch(
            "services.oi_swing_ai_service.stream_swing_interpretation",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/ticker",
                data=json.dumps({"setup": _VALID_SETUP, "locale": "en"}),
                content_type="application/json",
            )
            body = _get_sse_text(res)

        assert res.status_code == 200
        assert "event: chunk" in body

    def test_sse_done_payload_contains_ticker(self):
        async def _mock_gen(*_args, **_kwargs):
            yield "ok"

        with patch(
            "services.oi_swing_ai_service.stream_swing_interpretation",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/ticker",
                data=json.dumps({"setup": _VALID_SETUP, "locale": "en"}),
                content_type="application/json",
            )
            body = _get_sse_text(res)

        done_data = None
        current_event = ""
        for line in body.splitlines():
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
            "services.oi_swing_ai_service.stream_swing_interpretation",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/ticker",
                data=json.dumps({"setup": _VALID_SETUP, "locale": "en"}),
                content_type="application/json",
            )
            body = _get_sse_text(res)

        assert "event: error" in body

    def test_polish_locale_forwarded(self):
        """locale='pl' must be passed through to the gemini service."""
        received_locale: list[str] = []

        async def _mock_gen(setup, locale="en"):
            received_locale.append(locale)
            yield "ok"

        with patch(
            "services.oi_swing_ai_service.stream_swing_interpretation",
            side_effect=_mock_gen,
        ):
            res = client.post(
                "/api/v1/swing/analyze/ticker",
                data=json.dumps({"setup": _VALID_SETUP, "locale": "pl"}),
                content_type="application/json",
            )
            _get_sse_text(res)  # consume the streaming response so the generator runs

        assert received_locale == ["pl"]
