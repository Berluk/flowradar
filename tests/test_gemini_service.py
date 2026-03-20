"""
test_gemini_service.py - Unit tests for backend/services/gemini_service.py.
Tests cover:
  - _filter_signal_lines: edge cases (empty input, pure noise, signal keywords)
  - _build_prompt: structure and content validation
  - stream_ai_interpretation: missing API key, mocked streaming, empty summary
"""

from __future__ import annotations

import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.services.gemini_service import (
    _build_prompt,
    _filter_signal_lines,
    stream_ai_interpretation,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _make_mock_client(chunks):
    """
    Builds a mock google.genai Client whose aio.models.generate_content_stream
    is an AsyncMock (awaitable) returning an async generator of chunks.

    The real SDK's generate_content_stream is a coroutine returning AsyncIterator,
    so the mock must also be awaitable.
    """

    async def _fake_generator():
        for text in chunks:
            chunk = MagicMock()
            chunk.text = text
            yield chunk

    mock_aio_models = MagicMock()
    mock_aio_models.generate_content_stream = AsyncMock(return_value=_fake_generator())
    mock_aio = MagicMock()
    mock_aio.models = mock_aio_models
    mock_client = MagicMock()
    mock_client.aio = mock_aio
    return mock_client


# ---------------------------------------------------------------------------
# _filter_signal_lines
# ---------------------------------------------------------------------------
class TestFilterSignalLines:
    """Tests for the log line signal filter."""

    def test_empty_input_returns_empty(self):
        assert _filter_signal_lines([]) == []

    def test_blank_lines_are_discarded(self):
        assert _filter_signal_lines(["", "   ", "\t"]) == []

    def test_separator_lines_are_discarded(self):
        assert _filter_signal_lines(["─────────────────", "==========", "----------"]) == []

    def test_tqdm_progress_bar_is_discarded(self):
        assert _filter_signal_lines([" 45%|████      | 45/100 [00:02<00:03]"]) == []

    def test_block_trade_line_is_kept(self):
        lines = ["[2025-01-10] BLOCK TRADE detected: NVDA 50000 shares @ 142.50"]
        assert _filter_signal_lines(lines) == lines

    def test_regime_line_is_kept(self):
        lines = ["REGIME: STEALTH ACCUMULATION (20D)"]
        assert _filter_signal_lines(lines) == lines

    def test_dark_pool_line_is_kept(self):
        lines = ["Dark Pool dominance: 34.7%"]
        assert _filter_signal_lines(lines) == lines

    def test_large_number_line_is_kept(self):
        lines = ["Total DP volume: 2500000 shares"]
        assert _filter_signal_lines(lines) == lines

    def test_emoji_summary_line_is_kept(self):
        lines = ["Summary: NVDA ACCUMULATION phase 12345 shares"]
        assert _filter_signal_lines(lines) == lines

    def test_noise_lines_are_discarded(self):
        noise = [
            "Fetching data for NVDA...",
            "Loading parquet file.",
            "Processing session 1 of 20",
        ]
        assert _filter_signal_lines(noise) == []

    def test_mixed_input_keeps_only_signals(self):
        lines = [
            "Loading data...",
            "VWAP calculated: 142.31",
            "Session: 2025-01-10",
            "ANOMALY detected: premium spike +42%",
            "Saving chart...",
        ]
        result = _filter_signal_lines(lines)
        assert len(result) == 2
        assert any("VWAP" in line for line in result)
        assert any("ANOMALY" in line for line in result)

    def test_case_insensitive_matching(self):
        lines = ["block trade: small cap sweep", "vwap divergence spotted"]
        assert len(_filter_signal_lines(lines)) == 2

    def test_whale_keyword_is_kept(self):
        lines = ["Whale activity detected in TSLA"]
        assert _filter_signal_lines(lines) == lines

    def test_accumulation_keyword_is_kept(self):
        lines = ["ACCUMULATION signal confirmed over 15 sessions"]
        assert _filter_signal_lines(lines) == lines


# ---------------------------------------------------------------------------
# _build_prompt
# ---------------------------------------------------------------------------
class TestBuildPrompt:
    """Tests for prompt construction."""

    def test_prompt_contains_ticker(self):
        assert "NVDA" in _build_prompt("NVDA", '{"regime": "ACCUMULATION"}', [])

    def test_prompt_contains_summary_json(self):
        summary = '{"regime": "ACCUMULATION", "dp_total_vol": 1234567}'
        assert summary in _build_prompt("AAPL", summary, [])

    def test_prompt_with_no_signal_lines_shows_placeholder(self):
        assert "no signal lines detected" in _build_prompt("TSLA", "{}", []).lower()

    def test_prompt_includes_signal_lines(self):
        signals = ["BLOCK TRADE: 100k shares", "REGIME: DISTRIBUTION"]
        prompt = _build_prompt("MSFT", "{}", signals)
        assert "BLOCK TRADE" in prompt
        assert "REGIME: DISTRIBUTION" in prompt

    def test_prompt_ticker_is_uppercased(self):
        assert "NVDA" in _build_prompt("nvda", "{}", [])


# ---------------------------------------------------------------------------
# stream_ai_interpretation
# ---------------------------------------------------------------------------
class TestStreamAiInterpretation:
    """Tests for the async Gemini streaming function."""

    @pytest.mark.asyncio
    async def test_raises_on_missing_api_key(self):
        env_backup = os.environ.pop("GEMINI_API_KEY", None)
        try:
            with pytest.raises(RuntimeError, match="GEMINI_API_KEY not set"):
                async for _ in stream_ai_interpretation("NVDA", "{}", []):
                    pass
        finally:
            if env_backup is not None:
                os.environ["GEMINI_API_KEY"] = env_backup

    @pytest.mark.asyncio
    async def test_streams_chunks_from_mock_model(self):
        mock_client = _make_mock_client(["Wynik: ", "ACCUMULATION ", "potwierdzona."])
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("backend.services.gemini_service.genai.Client", return_value=mock_client),
        ):
            collected = []
            async for chunk in stream_ai_interpretation("NVDA", '{"regime":"ACCUMULATION"}', []):
                collected.append(chunk)
        assert collected == ["Wynik: ", "ACCUMULATION ", "potwierdzona."]

    @pytest.mark.asyncio
    async def test_empty_summary_json_does_not_raise(self):
        mock_client = _make_mock_client(["Brak danych."])
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("backend.services.gemini_service.genai.Client", return_value=mock_client),
        ):
            result = []
            async for chunk in stream_ai_interpretation("AAPL", "", []):
                result.append(chunk)
        assert result == ["Brak danych."]

    @pytest.mark.asyncio
    async def test_api_exception_wrapped_in_runtime_error(self):
        mock_aio_models = MagicMock()
        mock_aio_models.generate_content_stream = AsyncMock(side_effect=Exception("quota exceeded"))
        mock_aio = MagicMock()
        mock_aio.models = mock_aio_models
        mock_client = MagicMock()
        mock_client.aio = mock_aio
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("backend.services.gemini_service.genai.Client", return_value=mock_client),
        ):
            with pytest.raises(RuntimeError, match="Gemini API call failed"):
                async for _ in stream_ai_interpretation("TSLA", "{}", []):
                    pass

    @pytest.mark.asyncio
    async def test_chunks_with_empty_text_are_skipped(self):
        mock_client = _make_mock_client(["", "Valid chunk", "", "Another valid"])
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("backend.services.gemini_service.genai.Client", return_value=mock_client),
        ):
            collected = []
            async for chunk in stream_ai_interpretation("MSFT", "{}", []):
                collected.append(chunk)
        assert collected == ["Valid chunk", "Another valid"]
