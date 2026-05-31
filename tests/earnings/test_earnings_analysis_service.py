"""
tests/earnings/test_earnings_analysis_service.py

Unit tests for services/earnings_analysis_service.py.

All Anthropic API calls are mocked — no network access required.

Coverage:
  - stream_earnings_analysis: prompt contains ticker, company, period, raw_text
  - stream_earnings_analysis: yields SSE chunks + [DONE]
  - stream_earnings_chat: system prompt injects ai_summary, key_metrics, raw_text
  - stream_earnings_chat: message_history is capped at 40 turns
  - parse_key_metrics: extracts JSON block from analysis text
  - parse_key_metrics: returns empty dict if no JSON block found
  - parse_sentiment: extracts bullish/bearish/neutral from verdict section
  - parse_sentiment: returns 'unknown' if no verdict found
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

# ---------------------------------------------------------------------------
# Async helpers
# ---------------------------------------------------------------------------


async def _collect_async(gen) -> list[str]:
    """Drain an async generator into a list."""
    return [chunk async for chunk in gen]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


SAMPLE_RAW_TEXT = "Revenue: $10.1B (+8% YoY). EPS: $1.52 (beat by $0.05)."

SAMPLE_ANALYSIS_OUTPUT = """\
```json
{
  "revenue": {"value": "$10.1B", "yoy_pct": "8", "beat_miss": "beat"},
  "eps": {"value": "$1.52", "estimate": "$1.47", "beat_miss": "beat"},
  "gross_margin": "43%",
  "guidance": {"direction": "raised", "detail": "FY guidance raised to $43B"},
  "free_cash_flow": "$2.8B"
}
```

## EXECUTIVE SUMMARY
Strong quarter driven by services growth.

## RISKS & RED FLAGS
- Macro headwinds in China

## BULL/BEAR VERDICT
bullish — beat on all key metrics with raised guidance.
"""


# ---------------------------------------------------------------------------
# stream_earnings_analysis tests
# ---------------------------------------------------------------------------


class TestStreamEarningsAnalysis:
    def _make_mock_stream(self, chunks: list[str]):
        """Build an async mock context-manager that yields text chunks."""

        async def _text_stream():
            for chunk in chunks:
                yield chunk

        final_msg = MagicMock()
        final_msg.usage.input_tokens = 1000
        final_msg.usage.output_tokens = 200
        final_msg.usage.cache_read_input_tokens = 0
        final_msg.usage.cache_creation_input_tokens = 0

        stream_obj = AsyncMock()
        stream_obj.text_stream = _text_stream()
        stream_obj.get_final_message = AsyncMock(return_value=final_msg)

        ctx = AsyncMock()
        ctx.__aenter__ = AsyncMock(return_value=stream_obj)
        ctx.__aexit__ = AsyncMock(return_value=False)
        return ctx

    def test_yields_sse_formatted_chunks(self):
        from services.earnings_analysis_service import stream_earnings_analysis

        mock_ctx = self._make_mock_stream(["Hello ", "world"])
        with patch("services.earnings_analysis_service._client") as mock_client:
            mock_client.messages.stream.return_value = mock_ctx
            chunks = asyncio.run(
                _collect_async(
                    stream_earnings_analysis(
                        raw_text=SAMPLE_RAW_TEXT,
                        ticker="AAPL",
                        company_name="Apple Inc.",
                        period="Q1-2026",
                        report_type="quarterly",
                    )
                )
            )
        assert "data: Hello \n\n" in chunks
        assert "data: world\n\n" in chunks
        assert chunks[-1] == "data: [DONE]\n\n"

    def test_prompt_contains_ticker_and_company(self):
        from services.earnings_analysis_service import stream_earnings_analysis

        mock_ctx = self._make_mock_stream([])
        with patch("services.earnings_analysis_service._client") as mock_client:
            mock_client.messages.stream.return_value = mock_ctx
            asyncio.run(
                _collect_async(
                    stream_earnings_analysis(
                        raw_text=SAMPLE_RAW_TEXT,
                        ticker="MSFT",
                        company_name="Microsoft Corporation",
                        period="Q2-2026",
                        report_type="quarterly",
                    )
                )
            )

        call_kwargs = mock_client.messages.stream.call_args[1]
        user_message = call_kwargs["messages"][0]["content"]
        assert "MSFT" in user_message
        assert "Microsoft Corporation" in user_message
        assert "Q2-2026" in user_message

    def test_prompt_contains_raw_text(self):
        from services.earnings_analysis_service import stream_earnings_analysis

        mock_ctx = self._make_mock_stream([])
        with patch("services.earnings_analysis_service._client") as mock_client:
            mock_client.messages.stream.return_value = mock_ctx
            asyncio.run(
                _collect_async(
                    stream_earnings_analysis(
                        raw_text=SAMPLE_RAW_TEXT,
                        ticker="AAPL",
                        company_name="Apple Inc.",
                        period="Q1-2026",
                        report_type="quarterly",
                    )
                )
            )

        call_kwargs = mock_client.messages.stream.call_args[1]
        user_message = call_kwargs["messages"][0]["content"]
        assert SAMPLE_RAW_TEXT in user_message


# ---------------------------------------------------------------------------
# stream_earnings_chat tests
# ---------------------------------------------------------------------------


class TestStreamEarningsChat:
    def _make_mock_stream(self, chunks: list[str]):
        """Build an async mock context-manager that yields text chunks."""

        async def _text_stream():
            for chunk in chunks:
                yield chunk

        fake_usage = MagicMock()
        fake_usage.input_tokens = 100
        fake_usage.output_tokens = 50
        fake_usage.cache_read_input_tokens = 0
        fake_usage.cache_creation_input_tokens = 0

        fake_final = MagicMock()
        fake_final.usage = fake_usage

        stream_obj = AsyncMock()
        stream_obj.text_stream = _text_stream()
        stream_obj.get_final_message = AsyncMock(return_value=fake_final)

        ctx = AsyncMock()
        ctx.__aenter__ = AsyncMock(return_value=stream_obj)
        ctx.__aexit__ = AsyncMock(return_value=False)
        return ctx

    def test_system_prompt_injects_ai_summary(self):
        from services.earnings_analysis_service import stream_earnings_chat

        mock_ctx = self._make_mock_stream([])
        ai_summary = "Strong revenue beat with raised guidance."
        with patch("services.earnings_analysis_service._client") as mock_client:
            mock_client.messages.stream.return_value = mock_ctx
            asyncio.run(
                _collect_async(
                    stream_earnings_chat(
                        raw_text=SAMPLE_RAW_TEXT,
                        ticker="AAPL",
                        company_name="Apple Inc.",
                        period="Q1-2026",
                        report_type="quarterly",
                        ai_summary=ai_summary,
                        key_metrics={"revenue": {"value": "$10.1B"}},
                        message_history=[],
                        user_message="What drove the revenue beat?",
                    )
                )
            )

        call_kwargs = mock_client.messages.stream.call_args[1]
        system_blocks = call_kwargs["system"]
        system_text = " ".join(b["text"] for b in system_blocks if b.get("type") == "text")
        assert ai_summary in system_text
        assert SAMPLE_RAW_TEXT in system_text

    def test_system_prompt_injects_key_metrics(self):
        from services.earnings_analysis_service import stream_earnings_chat

        mock_ctx = self._make_mock_stream([])
        key_metrics = {"revenue": {"value": "$10.1B", "beat_miss": "beat"}}
        with patch("services.earnings_analysis_service._client") as mock_client:
            mock_client.messages.stream.return_value = mock_ctx
            asyncio.run(
                _collect_async(
                    stream_earnings_chat(
                        raw_text=SAMPLE_RAW_TEXT,
                        ticker="AAPL",
                        company_name="Apple Inc.",
                        period="Q1-2026",
                        report_type="quarterly",
                        ai_summary="Summary.",
                        key_metrics=key_metrics,
                        message_history=[],
                        user_message="Tell me about EPS.",
                    )
                )
            )

        call_kwargs = mock_client.messages.stream.call_args[1]
        system_blocks = call_kwargs["system"]
        system_text = " ".join(b["text"] for b in system_blocks if b.get("type") == "text")
        assert "$10.1B" in system_text

    def test_message_history_capped_at_40_turns(self):
        from services.earnings_analysis_service import stream_earnings_chat

        mock_ctx = self._make_mock_stream([])
        # Build 60 turns — only last 40 should be passed
        history = [
            {"role": "user" if i % 2 == 0 else "assistant", "content": f"msg {i}"}
            for i in range(60)
        ]
        with patch("services.earnings_analysis_service._client") as mock_client:
            mock_client.messages.stream.return_value = mock_ctx
            asyncio.run(
                _collect_async(
                    stream_earnings_chat(
                        raw_text=SAMPLE_RAW_TEXT,
                        ticker="AAPL",
                        company_name="Apple Inc.",
                        period="Q1-2026",
                        report_type="quarterly",
                        ai_summary="Summary.",
                        key_metrics={},
                        message_history=history,
                        user_message="Current question.",
                    )
                )
            )

        call_kwargs = mock_client.messages.stream.call_args[1]
        messages = call_kwargs["messages"]
        # Last message is always the current user message; history is capped at 40
        history_in_call = messages[:-1]
        assert len(history_in_call) <= 40


# ---------------------------------------------------------------------------
# parse_key_metrics tests
# ---------------------------------------------------------------------------


class TestParseKeyMetrics:
    def test_extracts_json_block(self):
        from services.earnings_analysis_service import parse_key_metrics

        result = parse_key_metrics(SAMPLE_ANALYSIS_OUTPUT)
        assert result["revenue"]["value"] == "$10.1B"
        assert result["eps"]["beat_miss"] == "beat"
        assert result["guidance"]["direction"] == "raised"

    def test_returns_empty_dict_on_missing_block(self):
        from services.earnings_analysis_service import parse_key_metrics

        result = parse_key_metrics("No JSON block here.")
        assert result == {}

    def test_returns_empty_dict_on_invalid_json(self):
        from services.earnings_analysis_service import parse_key_metrics

        result = parse_key_metrics("```json\n{invalid json\n```")
        assert result == {}


# ---------------------------------------------------------------------------
# parse_sentiment tests
# ---------------------------------------------------------------------------


class TestParseSentiment:
    def test_extracts_bullish(self):
        from services.earnings_analysis_service import parse_sentiment

        result = parse_sentiment(SAMPLE_ANALYSIS_OUTPUT)
        assert result == "bullish"

    def test_extracts_bearish(self):
        from services.earnings_analysis_service import parse_sentiment

        text = "## BULL/BEAR VERDICT\nbearish — revenue miss and lowered guidance."
        assert parse_sentiment(text) == "bearish"

    def test_extracts_neutral(self):
        from services.earnings_analysis_service import parse_sentiment

        text = "## BULL/BEAR VERDICT\nneutral — mixed results."
        assert parse_sentiment(text) == "neutral"

    def test_returns_unknown_when_no_verdict(self):
        from services.earnings_analysis_service import parse_sentiment

        result = parse_sentiment("No verdict section at all.")
        assert result == "unknown"
