"""
earnings_analysis_service.py — Claude Opus 4.6 AI service for earnings report analysis.

Two public functions:
  stream_earnings_analysis()  — initial structured analysis (streaming)
  stream_earnings_chat()      — follow-up chat turn (streaming)

Fully isolated — no imports from other services.

Environment variables required:
    ANTHROPIC_API_KEY — Anthropic API key (sk-ant-...)
    CLAUDE_MODEL      — optional model override (default: claude-opus-4-6)
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Generator

import anthropic

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Client setup
# ---------------------------------------------------------------------------

_client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
_DEFAULT_MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-4-6")

# Temperature tuning:
# 0.2 for initial analysis — deterministic metric extraction.
# 0.4 for chat turns — more natural conversational replies.
_ANALYSIS_TEMPERATURE = 0.2
_CHAT_TEMPERATURE = 0.4

# Maximum message history turns injected into chat context.
_MAX_HISTORY_TURNS = 40

# Appended to the user message when the UI locale is Polish.
_TRANSLATE_SUFFIX = (
    "\n\n---\n"
    "IMPORTANT: Provide your full response in **Polish** (język polski). "
    "All analysis, labels, and conclusions must be written in Polish."
)

# ---------------------------------------------------------------------------
# Prompt templates
# ---------------------------------------------------------------------------

_ANALYSIS_SYSTEM_PROMPT = """\
You are a senior equity research analyst. Your task is to analyse financial report content
and extract structured data followed by a narrative assessment.

Always respond in this exact format:

1. KEY METRICS JSON BLOCK (fenced with ```json ... ``'):
{
  "revenue": {"value": "<number with unit>", "yoy_pct": "<number or null>", "beat_miss": "<beat|miss|inline|unknown>"},
  "eps": {"value": "<number>", "estimate": "<number or null>", "beat_miss": "<beat|miss|inline|unknown>"},
  "gross_margin": "<percentage or null>",
  "guidance": {"direction": "<raised|lowered|maintained|withdrawn|none>", "detail": "<one-line summary>"},
  "free_cash_flow": "<number with unit or null>"
}

2. EXECUTIVE SUMMARY
Write 3–5 sentences covering the overall quality of the quarter and management tone.

3. RISKS & RED FLAGS
List up to 5 bullet points of material risks or negative signals found in the report.

4. BULL/BEAR VERDICT
State exactly one of: bullish / bearish / neutral
Then write one sentence explaining the rationale.
"""

_ANALYSIS_USER_TEMPLATE = """\
Company: {company_name} ({ticker})
Period: {period}
Report type: {report_type}

--- REPORT TEXT ---
{raw_text}
-------------------

Perform the analysis as instructed.
"""

_CHAT_SYSTEM_TEMPLATE = """\
You are a senior equity research analyst with access to a full earnings report.

Company: {company_name} ({ticker}) — {period} {report_type} report.

## Previously extracted analysis
{ai_summary}

## Key metrics (JSON)
{key_metrics}

## Full report text (for reference)
{raw_text}

---
Answer the user's follow-up question accurately. Reference specific numbers from the
report where relevant. Do not repeat the full analysis unless explicitly asked.
"""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def stream_earnings_analysis(
    raw_text: str,
    ticker: str,
    company_name: str,
    period: str,
    report_type: str,
    locale: str = "en",
) -> Generator[str, None, None]:
    """Stream Claude's initial structured analysis of an earnings report.

    Uses temperature 0.2 for deterministic metric extraction.

    Args:
        raw_text (str): Extracted text from all uploaded report files (merged).
        ticker (str): Stock ticker symbol.
        company_name (str): Full company name.
        period (str): Reporting period, e.g. "Q1-2026".
        report_type (str): One of: quarterly, annual, other.
        locale (str): UI locale — 'en' (default) or 'pl'. When 'pl', instructs
            Claude to reply in Polish.

    Yields:
        str: SSE-formatted text chunks from Claude.
    """
    user_message = _ANALYSIS_USER_TEMPLATE.format(
        company_name=company_name,
        ticker=ticker,
        period=period,
        report_type=report_type,
        raw_text=raw_text,
    )
    if locale == "pl":
        user_message = user_message + _TRANSLATE_SUFFIX

    with _client.messages.stream(
        model=_DEFAULT_MODEL,
        max_tokens=4096,
        temperature=_ANALYSIS_TEMPERATURE,
        system=_ANALYSIS_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    ) as stream:
        for text_chunk in stream.text_stream:
            yield f"data: {text_chunk}\n\n"

    yield "data: [DONE]\n\n"


def stream_earnings_chat(
    raw_text: str,
    ticker: str,
    company_name: str,
    period: str,
    report_type: str,
    ai_summary: str,
    key_metrics: dict,
    message_history: list[dict],
    user_message: str,
    locale: str = "en",
) -> Generator[str, None, None]:
    """Stream a follow-up chat turn about an earnings report.

    Injects the full report text, extracted metrics, and prior AI summary
    into the system prompt so Claude never loses context between turns.

    Args:
        raw_text (str): Full extracted report text.
        ticker (str): Stock ticker symbol.
        company_name (str): Full company name.
        period (str): Reporting period, e.g. "Q1-2026".
        report_type (str): One of: quarterly, annual, other.
        ai_summary (str): Previously generated executive summary.
        key_metrics (dict): Previously extracted key_metrics JSON.
        message_history (list[dict]): Prior turns as
            [{"role": "user"|"assistant", "content": "..."}].
            Capped at _MAX_HISTORY_TURNS turns.
        user_message (str): Current user question.
        locale (str): UI locale — 'en' (default) or 'pl'. When 'pl', instructs
            Claude to reply in Polish.

    Yields:
        str: SSE-formatted text chunks from Claude.
    """
    system_prompt = _CHAT_SYSTEM_TEMPLATE.format(
        company_name=company_name,
        ticker=ticker,
        period=period,
        report_type=report_type,
        ai_summary=ai_summary,
        key_metrics=json.dumps(key_metrics, indent=2),
        raw_text=raw_text,
    )

    # Cap history to most recent N turns
    capped_history = message_history[-_MAX_HISTORY_TURNS:]

    final_user_message = user_message
    if locale == "pl":
        final_user_message = user_message + _TRANSLATE_SUFFIX

    messages = [*capped_history, {"role": "user", "content": final_user_message}]

    with _client.messages.stream(
        model=_DEFAULT_MODEL,
        max_tokens=2048,
        temperature=_CHAT_TEMPERATURE,
        system=system_prompt,
        messages=messages,
    ) as stream:
        for text_chunk in stream.text_stream:
            yield f"data: {text_chunk}\n\n"

    yield "data: [DONE]\n\n"


# ---------------------------------------------------------------------------
# Key metrics extraction helper
# ---------------------------------------------------------------------------


def parse_key_metrics(analysis_text: str) -> dict:
    """Extract the JSON key metrics block from Claude's initial analysis output.

    Looks for a fenced ```json ... ``` block in the analysis text.
    Returns an empty dict if no valid JSON block is found.

    Args:
        analysis_text (str): Full accumulated text from stream_earnings_analysis().

    Returns:
        dict: Parsed key metrics. Empty dict on parse failure.
    """
    import re

    pattern = r"```json\s*([\s\S]*?)\s*```"
    match = re.search(pattern, analysis_text)
    if not match:
        logger.warning("No JSON block found in earnings analysis output")
        return {}
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        logger.warning("Failed to parse key metrics JSON: %s", exc)
        return {}


def parse_sentiment(analysis_text: str) -> str:
    """Extract the BULL/BEAR VERDICT from Claude's initial analysis output.

    Looks for 'bullish', 'bearish', or 'neutral' in the verdict section.
    Returns 'unknown' if none is found.

    Args:
        analysis_text (str): Full accumulated text from stream_earnings_analysis().

    Returns:
        str: One of: bullish, bearish, neutral, unknown.
    """
    import re

    # Look for the verdict section
    verdict_match = re.search(
        r"BULL(?:/BEAR)?\s+VERDICT.*?(bullish|bearish|neutral)",
        analysis_text,
        re.IGNORECASE | re.DOTALL,
    )
    if verdict_match:
        return verdict_match.group(1).lower()

    # Fallback: scan entire text for first occurrence
    for word in ("bullish", "bearish", "neutral"):
        if word in analysis_text.lower():
            return word

    return "unknown"
