"""
test_gemini_oi_service.py — Unit tests for backend/services/gemini_oi_service.py

Coverage:
    _build_swing_prompt         — contains ticker / option_type / strike /
                                   dte / confluence; PL locale appends suffix
    _compress_setup             — all 14 key fields extracted; dp_context split
    stream_swing_interpretation — missing API key → RuntimeError
                                   mock streaming chunks collected correctly
                                   empty text chunks are skipped
                                   non-RuntimeError wrapped in RuntimeError
    stream_batch_summary        — empty list returns immediately (no API call)
                                   mock streaming chunks collected
                                   empty text chunks skipped
"""

from __future__ import annotations

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from backend.services.gemini_oi_service import (
    _build_swing_prompt,
    _compress_setup,
    stream_batch_summary,
    stream_swing_interpretation,
)

# ---------------------------------------------------------------------------
# Mock helpers
# ---------------------------------------------------------------------------


def _mock_client(chunks: list[str]) -> MagicMock:
    """
    Builds a google.genai Client mock whose aio.models.generate_content_stream
    is awaitable and returns an async generator yielding chunks.

    Mirrors the pattern in tests/test_gemini_service.py for consistency.
    """

    async def _fake_gen():
        for text in chunks:
            chunk = MagicMock()
            chunk.text = text
            yield chunk

    mock_aio_models = MagicMock()
    mock_aio_models.generate_content_stream = AsyncMock(return_value=_fake_gen())
    mock_aio = MagicMock()
    mock_aio.models = mock_aio_models
    mock_client = MagicMock()
    mock_client.aio = mock_aio
    return mock_client


def _full_setup(
    ticker: str = "AAPL",
    option_type: str = "CALL",
    strike: float = 200.0,
    dte: int = 4,
    confluence: str = "CONVERGENT",
    directional_bias: str = "BULLISH",
) -> dict:
    return {
        "underlying_symbol": ticker,
        "option_type": option_type,
        "strike": strike,
        "dte": dte,
        "spike_tier": "1000%+",
        "directional_bias": directional_bias,
        "ask_ratio": 0.71,
        "prev_total_premium": 750_000.0,
        "near_earnings": False,
        "is_etf": False,
        "scan_date": "2026-03-16",
        "dark_pool_context": {
            "confluence_status": confluence,
            "dp_bias_label": "BULLISH",
            "dp_computed_net_cvd": 5_000_000.0,
            "dp_whale_trades": 37,
            "dp_total_vol": 16_000_000,
        },
    }


# ===========================================================================
# 1. _build_swing_prompt
# ===========================================================================


class TestBuildSwingPrompt:
    def test_contains_ticker(self):
        assert "AAPL" in _build_swing_prompt(_full_setup("AAPL"))

    def test_contains_option_type(self):
        assert "CALL" in _build_swing_prompt(_full_setup(option_type="CALL"))

    def test_contains_strike(self):
        assert "200" in _build_swing_prompt(_full_setup(strike=200.0))

    def test_contains_dte(self):
        prompt = _build_swing_prompt(_full_setup(dte=7))
        assert "7" in prompt

    def test_contains_confluence_status(self):
        prompt = _build_swing_prompt(_full_setup(confluence="DIVERGENT"))
        assert "DIVERGENT" in prompt

    def test_payload_json_embedded(self):
        """Full JSON payload must appear verbatim inside the prompt."""
        setup = _full_setup()
        prompt = _build_swing_prompt(setup)
        assert "dp_computed_net_cvd" in prompt

    def test_english_locale_no_translate_suffix(self):
        prompt = _build_swing_prompt(_full_setup(), locale="en")
        assert "Polish" not in prompt

    def test_polish_locale_appends_translate_suffix(self):
        prompt = _build_swing_prompt(_full_setup(), locale="pl")
        assert "Polish" in prompt or "polski" in prompt.lower()

    def test_put_option_visible_in_prompt(self):
        assert "PUT" in _build_swing_prompt(_full_setup(option_type="PUT"))


# ===========================================================================
# 2. _compress_setup
# ===========================================================================


class TestCompressSetup:
    EXPECTED_KEYS = {
        "ticker",
        "option_type",
        "strike",
        "dte",
        "spike_tier",
        "directional_bias",
        "ask_ratio",
        "prev_total_premium",
        "near_earnings",
        "is_etf",
        "confluence_status",
        "dp_bias_label",
        "dp_computed_net_cvd",
        "dp_whale_trades",
    }

    def test_all_expected_keys_present(self):
        compressed = _compress_setup(_full_setup())
        missing = self.EXPECTED_KEYS - set(compressed.keys())
        assert not missing, f"Missing keys: {missing}"

    def test_ticker_extracted_from_underlying_symbol(self):
        compressed = _compress_setup(_full_setup("TSLA"))
        assert compressed["ticker"] == "TSLA"

    def test_dp_context_flattened(self):
        setup = _full_setup(confluence="DIVERGENT")
        compressed = _compress_setup(setup)
        assert compressed["confluence_status"] == "DIVERGENT"
        assert compressed["dp_computed_net_cvd"] == 5_000_000.0

    def test_missing_dp_context_returns_none_values(self):
        setup = _full_setup()
        setup.pop("dark_pool_context")
        compressed = _compress_setup(setup)
        assert compressed["confluence_status"] is None
        assert compressed["dp_bias_label"] is None

    def test_no_dark_pool_context_key_in_output(self):
        """Compressed dict must not contain the nested dark_pool_context node."""
        compressed = _compress_setup(_full_setup())
        assert "dark_pool_context" not in compressed


# ===========================================================================
# 3. stream_swing_interpretation
# ===========================================================================


class TestStreamSwingInterpretation:
    @pytest.mark.asyncio
    async def test_raises_on_missing_api_key(self):
        env_backup = os.environ.pop("GEMINI_API_KEY", None)
        try:
            with pytest.raises(RuntimeError, match="GEMINI_API_KEY not set"):
                async for _ in stream_swing_interpretation(_full_setup()):
                    pass
        finally:
            if env_backup is not None:
                os.environ["GEMINI_API_KEY"] = env_backup

    @pytest.mark.asyncio
    async def test_streams_all_non_empty_chunks(self):
        mock_client = _mock_client(["Setup: ", "CONVERGENT ", "signal confirmed."])
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("backend.services.gemini_oi_service.genai.Client", return_value=mock_client),
        ):
            collected = []
            async for chunk in stream_swing_interpretation(_full_setup()):
                collected.append(chunk)
        assert collected == ["Setup: ", "CONVERGENT ", "signal confirmed."]

    @pytest.mark.asyncio
    async def test_empty_text_chunks_are_skipped(self):
        mock_client = _mock_client(["", "Valid chunk", "", "Another valid"])
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("backend.services.gemini_oi_service.genai.Client", return_value=mock_client),
        ):
            collected = []
            async for chunk in stream_swing_interpretation(_full_setup()):
                collected.append(chunk)
        assert collected == ["Valid chunk", "Another valid"]

    @pytest.mark.asyncio
    async def test_api_exception_wrapped_in_runtime_error(self):
        mock_aio_models = MagicMock()
        mock_aio_models.generate_content_stream = AsyncMock(side_effect=Exception("network error"))
        mock_aio = MagicMock()
        mock_aio.models = mock_aio_models
        mock_client = MagicMock()
        mock_client.aio = mock_aio
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("backend.services.gemini_oi_service.genai.Client", return_value=mock_client),
        ):
            with pytest.raises(RuntimeError, match="Gemini OI swing API call failed"):
                async for _ in stream_swing_interpretation(_full_setup()):
                    pass

    @pytest.mark.asyncio
    async def test_runtime_error_propagates_unchanged(self):
        """A RuntimeError raised inside the generator must not be re-wrapped."""
        mock_aio_models = MagicMock()
        mock_aio_models.generate_content_stream = AsyncMock(
            side_effect=RuntimeError("model quota exceeded")
        )
        mock_aio = MagicMock()
        mock_aio.models = mock_aio_models
        mock_client = MagicMock()
        mock_client.aio = mock_aio
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("backend.services.gemini_oi_service.genai.Client", return_value=mock_client),
        ):
            with pytest.raises(RuntimeError, match="model quota exceeded"):
                async for _ in stream_swing_interpretation(_full_setup()):
                    pass

    @pytest.mark.asyncio
    async def test_locale_passed_to_prompt(self):
        """Polish locale must include the translation instruction in the prompt."""
        captured_prompts: list[str] = []

        async def _spy_gen():
            chunk = MagicMock()
            chunk.text = "ok"
            yield chunk

        mock_aio_models = MagicMock()
        mock_aio_models.generate_content_stream = AsyncMock(return_value=_spy_gen())
        mock_aio = MagicMock()
        mock_aio.models = mock_aio_models
        mock_client = MagicMock()
        mock_client.aio = mock_aio

        original_build = _build_swing_prompt

        def capturing_build(payload, locale="en"):
            prompt = original_build(payload, locale=locale)
            captured_prompts.append(prompt)
            return prompt

        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("backend.services.gemini_oi_service.genai.Client", return_value=mock_client),
            patch(
                "backend.services.gemini_oi_service._build_swing_prompt",
                side_effect=capturing_build,
            ),
        ):
            async for _ in stream_swing_interpretation(_full_setup(), locale="pl"):
                pass

        assert any("Polish" in p or "polski" in p.lower() for p in captured_prompts)


# ===========================================================================
# 4. stream_batch_summary
# ===========================================================================


class TestStreamBatchSummary:
    @pytest.mark.asyncio
    async def test_empty_list_returns_immediately_without_api_call(self):
        """No API key needed — function must return before making any call."""
        collected = []
        async for chunk in stream_batch_summary([]):
            collected.append(chunk)
        assert collected == []

    @pytest.mark.asyncio
    async def test_raises_on_missing_api_key(self):
        env_backup = os.environ.pop("GEMINI_API_KEY", None)
        try:
            with pytest.raises(RuntimeError, match="GEMINI_API_KEY not set"):
                async for _ in stream_batch_summary([_full_setup()]):
                    pass
        finally:
            if env_backup is not None:
                os.environ["GEMINI_API_KEY"] = env_backup

    @pytest.mark.asyncio
    async def test_streams_batch_chunks(self):
        mock_client = _mock_client(["Top 3 setups: ", "AAPL, TSLA, NVDA"])
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("backend.services.gemini_oi_service.genai.Client", return_value=mock_client),
        ):
            collected = []
            async for chunk in stream_batch_summary([_full_setup(), _full_setup("TSLA")]):
                collected.append(chunk)
        assert collected == ["Top 3 setups: ", "AAPL, TSLA, NVDA"]

    @pytest.mark.asyncio
    async def test_empty_text_chunks_skipped_in_batch(self):
        mock_client = _mock_client(["", "Macro read: ", "", "Risk-on sentiment."])
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("backend.services.gemini_oi_service.genai.Client", return_value=mock_client),
        ):
            collected = []
            async for chunk in stream_batch_summary([_full_setup()]):
                collected.append(chunk)
        assert collected == ["Macro read: ", "Risk-on sentiment."]

    @pytest.mark.asyncio
    async def test_api_exception_wrapped(self):
        mock_aio_models = MagicMock()
        mock_aio_models.generate_content_stream = AsyncMock(side_effect=Exception("quota exceeded"))
        mock_aio = MagicMock()
        mock_aio.models = mock_aio_models
        mock_client = MagicMock()
        mock_client.aio = mock_aio
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch("backend.services.gemini_oi_service.genai.Client", return_value=mock_client),
        ):
            with pytest.raises(RuntimeError, match="Gemini OI batch API call failed"):
                async for _ in stream_batch_summary([_full_setup()]):
                    pass
