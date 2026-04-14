"""
tests/assistant/test_portfolio_assistant_service.py

Unit tests for services/portfolio_assistant_service.py.

All external dependencies (Anthropic SDK, Django ORM, Polars lake) are mocked
so these tests run in CI without a live database, lake files, or API keys.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.portfolio_assistant_service import (
    _TRANSLATE_SUFFIX,
    DEFAULT_MODEL,
    MODELS,
    get_computed_summaries,
    get_lake_context,
    resolve_model,
)

# ---------------------------------------------------------------------------
# resolve_model
# ---------------------------------------------------------------------------


class TestResolveModel:
    """Tests for the model routing helper."""

    def test_sonnet_key_returns_sonnet_id(self) -> None:
        assert resolve_model("sonnet") == MODELS["sonnet"]

    def test_opus_key_returns_opus_id(self) -> None:
        assert resolve_model("opus") == MODELS["opus"]

    def test_unknown_key_returns_default(self) -> None:
        """Unknown keys must fall back to the default model (Sonnet)."""
        assert resolve_model("gpt5") == MODELS[DEFAULT_MODEL]

    def test_empty_key_returns_default(self) -> None:
        assert resolve_model("") == MODELS[DEFAULT_MODEL]

    def test_model_ids_contain_expected_substrings(self) -> None:
        assert "sonnet" in MODELS["sonnet"].lower()
        assert "opus" in MODELS["opus"].lower()


# ---------------------------------------------------------------------------
# get_lake_context — lake file missing
# ---------------------------------------------------------------------------


class TestGetLakeContextNoFile:
    """Lake context returns a fallback message when the Parquet lake is absent."""

    def test_returns_fallback_when_lake_missing(self, tmp_path) -> None:
        with patch("services.portfolio_assistant_service._REPO_ROOT", tmp_path):
            result = get_lake_context(["AAPL", "NVDA"])
        assert "lake file not found" in result.lower()

    def test_empty_tickers_returns_no_tickers_message(self) -> None:
        result = get_lake_context([])
        # Empty list → no filter, should still not crash
        # (returns fallback because lake is not present in test env)
        assert isinstance(result, str)


# ---------------------------------------------------------------------------
# stream_response — model routing + Polish locale suffix
# ---------------------------------------------------------------------------


class TestStreamResponse:
    """Tests for stream_response() behaviour (Anthropic SDK mocked)."""

    @pytest.mark.asyncio
    async def test_raises_on_missing_api_key(self, monkeypatch) -> None:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

        from services.portfolio_assistant_service import stream_response

        with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY not set"):
            async for _ in stream_response(
                system_prompt="sys",
                messages=[{"role": "user", "content": "hello"}],
            ):
                pass

    @pytest.mark.asyncio
    async def test_streams_text_chunks(self, monkeypatch) -> None:
        """stream_response() yields text chunks from the mock stream."""
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")

        # Build mock AsyncAnthropic client with a messages.stream context manager
        mock_stream = AsyncMock()
        mock_stream.text_stream = _async_iter(["Hello", " world", "!"])

        mock_stream_ctx = MagicMock()
        mock_stream_ctx.__aenter__ = AsyncMock(return_value=mock_stream)
        mock_stream_ctx.__aexit__ = AsyncMock(return_value=False)

        mock_messages = MagicMock()
        mock_messages.stream = MagicMock(return_value=mock_stream_ctx)

        mock_client = MagicMock()
        mock_client.messages = mock_messages

        mock_async_anthropic = MagicMock(return_value=mock_client)

        with patch("services.portfolio_assistant_service.anthropic") as mock_mod:
            mock_mod.AsyncAnthropic = mock_async_anthropic
            mock_mod.AuthenticationError = Exception
            mock_mod.RateLimitError = Exception
            mock_mod.APITimeoutError = Exception

            from services.portfolio_assistant_service import stream_response

            chunks: list[str] = []
            async for chunk in stream_response(
                system_prompt="system",
                messages=[{"role": "user", "content": "How is NVDA?"}],
                model_key="sonnet",
                locale="en",
            ):
                chunks.append(chunk)

        assert chunks == ["Hello", " world", "!"]

    @pytest.mark.asyncio
    async def test_polish_locale_appends_suffix(self, monkeypatch) -> None:
        """When locale='pl', the Polish instruction is appended to the last user message."""
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")

        received_messages: list[dict] = []

        mock_stream = AsyncMock()
        mock_stream.text_stream = _async_iter(["ok"])

        mock_stream_ctx = MagicMock()
        mock_stream_ctx.__aenter__ = AsyncMock(return_value=mock_stream)
        mock_stream_ctx.__aexit__ = AsyncMock(return_value=False)

        def capture_stream(**kwargs):
            received_messages.extend(kwargs.get("messages", []))
            return mock_stream_ctx

        mock_messages = MagicMock()
        mock_messages.stream = MagicMock(side_effect=capture_stream)

        mock_client = MagicMock()
        mock_client.messages = mock_messages

        mock_async_anthropic = MagicMock(return_value=mock_client)

        with patch("services.portfolio_assistant_service.anthropic") as mock_mod:
            mock_mod.AsyncAnthropic = mock_async_anthropic
            mock_mod.AuthenticationError = Exception
            mock_mod.RateLimitError = Exception
            mock_mod.APITimeoutError = Exception

            from services.portfolio_assistant_service import stream_response

            async for _ in stream_response(
                system_prompt="sys",
                messages=[{"role": "user", "content": "Jak wygląda NVDA?"}],
                model_key="sonnet",
                locale="pl",
            ):
                pass

        assert received_messages
        last_content = received_messages[-1]["content"]
        assert _TRANSLATE_SUFFIX in last_content

    @pytest.mark.asyncio
    async def test_correct_model_id_is_passed(self, monkeypatch) -> None:
        """The resolved model ID (not the key) must be passed to the SDK."""
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")

        called_with_model: list[str] = []

        mock_stream = AsyncMock()
        mock_stream.text_stream = _async_iter([])

        mock_stream_ctx = MagicMock()
        mock_stream_ctx.__aenter__ = AsyncMock(return_value=mock_stream)
        mock_stream_ctx.__aexit__ = AsyncMock(return_value=False)

        def capture(**kwargs):
            called_with_model.append(kwargs.get("model", ""))
            return mock_stream_ctx

        mock_messages = MagicMock()
        mock_messages.stream = MagicMock(side_effect=capture)

        mock_client = MagicMock()
        mock_client.messages = mock_messages

        mock_async_anthropic = MagicMock(return_value=mock_client)

        with patch("services.portfolio_assistant_service.anthropic") as mock_mod:
            mock_mod.AsyncAnthropic = mock_async_anthropic
            mock_mod.AuthenticationError = Exception
            mock_mod.RateLimitError = Exception
            mock_mod.APITimeoutError = Exception

            from services.portfolio_assistant_service import stream_response

            async for _ in stream_response(
                system_prompt="sys",
                messages=[{"role": "user", "content": "test"}],
                model_key="opus",
            ):
                pass

        assert called_with_model == [MODELS["opus"]]


# ---------------------------------------------------------------------------
# get_computed_summaries — full pipeline metrics
# ---------------------------------------------------------------------------


class TestGetComputedSummaries:
    """Tests for the computed flow summaries context builder."""

    def test_returns_summary_json_for_valid_ticker(self) -> None:
        """When compute_flow_summary succeeds, output contains regime and CVD fields."""
        mock_summary = {
            "ticker": "AAPL",
            "regime": "SWING ACCUMULATION 🟢",
            "cvd_combined_20d": 150000.0,
            "cvd_intraday_20d": 50000.0,
            "cvd_block_20d": 100000.0,
            "avg_dp_dominance_20d_pct": 18.3,
        }
        with patch("whale_pool_feed.compute_flow_summary", return_value=mock_summary):
            result = get_computed_summaries(["AAPL"])

        assert "AAPL" in result
        assert "SWING ACCUMULATION" in result
        assert "150000" in result

    def test_handles_failed_ticker_gracefully(self) -> None:
        """When compute_flow_summary raises, the ticker is noted with an error."""
        with patch("whale_pool_feed.compute_flow_summary", side_effect=ValueError("no data")):
            result = get_computed_summaries(["FAKE"])
        assert "FAKE" in result
        assert "failed" in result.lower() or "error" in result.lower()

    def test_returns_fallback_for_empty_tickers(self) -> None:
        """Empty ticker list returns a fallback note."""
        result = get_computed_summaries([])
        assert "no computed summaries" in result.lower()

    def test_returns_error_note_when_summary_has_error(self) -> None:
        """When compute_flow_summary returns an error dict, it's surfaced."""
        mock_summary = {"ticker": "XYZ", "error": "no_lake_data"}
        with patch("whale_pool_feed.compute_flow_summary", return_value=mock_summary):
            result = get_computed_summaries(["XYZ"])
        assert "no_lake_data" in result


# ---------------------------------------------------------------------------
# build_system_prompt — OPEX context injection (Task 3)
# ---------------------------------------------------------------------------


class TestBuildSystemPromptOpexContext:
    """Tests for OPEX context injected into the portfolio assistant system prompt."""

    def _call_build(self, opex_ctx_override: dict) -> str:
        """
        Calls build_system_prompt with all data helpers mocked to empty strings,
        and get_opex_context mocked to return opex_ctx_override.
        """
        from services.portfolio_assistant_service import build_system_prompt

        with (
            patch("services.portfolio_assistant_service.get_lake_context", return_value=""),
            patch("services.portfolio_assistant_service.get_computed_summaries", return_value=""),
            patch(
                "services.portfolio_assistant_service.get_volume_profile_context", return_value=""
            ),
            patch("services.portfolio_assistant_service.get_analysis_context", return_value=""),
            patch("services.portfolio_assistant_service.get_current_prices", return_value=""),
            patch(
                "services.portfolio_assistant_service.get_opex_context",
                return_value=opex_ctx_override,
            ),
        ):
            return build_system_prompt(portfolio_positions=[], tickers=["AAPL"])

    def test_opex_week_flag_triggers_warning(self) -> None:
        """System prompt must contain OPEX WEEK warning on expiration week."""
        prompt = self._call_build(
            {
                "is_current_week_opex": True,
                "is_quad_witching_near": False,
                "days_to_monthly_opex": 2,
                "next_monthly_opex_date": "2026-04-17",
            }
        )
        assert "OPEX WEEK" in prompt

    def test_no_opex_week_shows_next_date(self) -> None:
        """System prompt must mention next OpEx date when not in OPEX week."""
        prompt = self._call_build(
            {
                "is_current_week_opex": False,
                "is_quad_witching_near": False,
                "days_to_monthly_opex": 12,
                "next_monthly_opex_date": "2026-05-15",
            }
        )
        assert "No OPEX distortion" in prompt
        assert "2026-05-15" in prompt

    def test_quad_witching_flag_appears_when_applicable(self) -> None:
        """QUAD WITCHING line must appear only when is_quad_witching_near=True during OPEX week."""
        prompt = self._call_build(
            {
                "is_current_week_opex": True,
                "is_quad_witching_near": True,
                "days_to_monthly_opex": 1,
                "next_monthly_opex_date": "2026-06-19",
            }
        )
        assert "QUAD WITCHING" in prompt

    def test_quad_witching_absent_when_not_near(self) -> None:
        """QUAD WITCHING line must NOT appear when is_quad_witching_near=False."""
        prompt = self._call_build(
            {
                "is_current_week_opex": True,
                "is_quad_witching_near": False,
                "days_to_monthly_opex": 2,
                "next_monthly_opex_date": "2026-04-17",
            }
        )
        assert "QUAD WITCHING" not in prompt

    def test_no_crash_when_opex_ctx_missing_fields(self) -> None:
        """build_system_prompt must not raise when get_opex_context returns sparse dict."""
        prompt = self._call_build({"is_current_week_opex": False})
        # days_to and opex_date will be None — should render gracefully
        assert "OPEX" in prompt


# ---------------------------------------------------------------------------
# get_analysis_context — truncation limit (Task 4)
# ---------------------------------------------------------------------------


class TestGetAnalysisContextTruncation:
    """Tests for the 2000-char truncation limit in get_analysis_context."""

    def _make_run(self, ticker: str, interpretation: str):
        """Return a minimal mock AnalysisRun."""
        run = MagicMock()
        run.ticker = ticker
        run.ai_interpretation = interpretation
        run.mode = "whale"
        from datetime import datetime

        run.run_at = datetime(2026, 4, 14)
        return run

    def test_short_interpretation_not_truncated(self) -> None:
        """Interpretations under 2000 chars must be returned verbatim."""
        from services.portfolio_assistant_service import get_analysis_context

        short_text = "A" * 500
        mock_qs = MagicMock()
        mock_qs.filter.return_value = mock_qs
        mock_qs.exclude.return_value = mock_qs
        mock_qs.order_by.return_value = [self._make_run("AAPL", short_text)]

        with patch("apps.analysis.models.AnalysisRun") as mock_model:
            mock_model.objects = mock_qs
            mock_model.STATUS_DONE = "done"
            result = get_analysis_context(["AAPL"])

        assert "A" * 500 in result
        assert "…" not in result

    def test_long_interpretation_truncated_at_2000(self) -> None:
        """Interpretations exceeding 2000 chars must be cut at 2000 and appended with ellipsis."""
        from services.portfolio_assistant_service import get_analysis_context

        long_text = "B" * 3000
        mock_qs = MagicMock()
        mock_qs.filter.return_value = mock_qs
        mock_qs.exclude.return_value = mock_qs
        mock_qs.order_by.return_value = [self._make_run("TSLA", long_text)]

        with patch("apps.analysis.models.AnalysisRun") as mock_model:
            mock_model.objects = mock_qs
            mock_model.STATUS_DONE = "done"
            result = get_analysis_context(["TSLA"])

        assert "B" * 2000 in result
        assert "…" in result
        # Must NOT contain chars beyond position 2000
        assert "B" * 2001 not in result

    def test_exactly_2000_chars_not_truncated(self) -> None:
        """Interpretation of exactly 2000 chars must not get ellipsis appended."""
        from services.portfolio_assistant_service import get_analysis_context

        exact_text = "C" * 2000
        mock_qs = MagicMock()
        mock_qs.filter.return_value = mock_qs
        mock_qs.exclude.return_value = mock_qs
        mock_qs.order_by.return_value = [self._make_run("NVDA", exact_text)]

        with patch("apps.analysis.models.AnalysisRun") as mock_model:
            mock_model.objects = mock_qs
            mock_model.STATUS_DONE = "done"
            result = get_analysis_context(["NVDA"])

        assert "…" not in result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _async_iter(items: list[str]):
    """Yields items as an async iterator — simulates text_stream."""
    for item in items:
        yield item
