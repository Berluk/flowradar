"""
earnings_analysis_service.py — Claude Opus 4.6 AI service for earnings report analysis.

Two public async generator functions:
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
from collections.abc import AsyncGenerator
from datetime import date

import anthropic

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Client setup
# ---------------------------------------------------------------------------

_client = anthropic.AsyncAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

# ---------------------------------------------------------------------------
# Attachment helpers (same contract as portfolio_assistant_service)
# ---------------------------------------------------------------------------

_ALLOWED_CHAT_FILE_TYPES: frozenset[str] = frozenset(
    [
        "image/jpeg",
        "image/png",
        "image/gif",
        "image/webp",
        "application/pdf",
    ]
)


def _build_attachment_blocks(files: list[dict]) -> list[dict]:
    """Convert validated attachment dicts to Anthropic content blocks.

    Accepts images (JPEG, PNG, GIF, WebP) and PDFs. Unknown types are skipped.

    Args:
        files (list[dict]): Each dict has keys ``name``, ``media_type``,
            and ``data`` (base64-encoded file content).

    Returns:
        list[dict]: Anthropic content blocks ready for inclusion in a
            ``messages`` content list.
    """
    blocks: list[dict] = []
    for f in files:
        media_type: str = f.get("media_type", "")
        data: str = f.get("data", "")
        if not media_type or not data or media_type not in _ALLOWED_CHAT_FILE_TYPES:
            continue
        if media_type.startswith("image/"):
            blocks.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": media_type, "data": data},
                }
            )
        elif media_type == "application/pdf":
            blocks.append(
                {
                    "type": "document",
                    "source": {"type": "base64", "media_type": "application/pdf", "data": data},
                }
            )
    return blocks


_DEFAULT_MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-4-6")

# Temperature tuning:
# 0.35 for initial analysis — enough variance for rich narrative output.
# 0.4 for chat turns — more natural conversational replies.
_ANALYSIS_TEMPERATURE = 0.35
_CHAT_TEMPERATURE = 0.4

# Maximum output tokens — use the model's full capacity.
_ANALYSIS_MAX_TOKENS = 8192
_CHAT_MAX_TOKENS = 8192

# Maximum message history turns injected into chat context.
_MAX_HISTORY_TURNS = 40

# Extended Thinking — opt-in via ENV (disabled by default).
# When enabled, temperature is forced to 1 per Anthropic API requirements.
_EXTENDED_THINKING: bool = os.getenv("EARNINGS_EXTENDED_THINKING", "false").lower() == "true"
_THINKING_BUDGET: int = int(os.getenv("EARNINGS_THINKING_BUDGET_TOKENS", "5000"))

# Appended to the user message when the UI locale is Polish.
_TRANSLATE_SUFFIX = (
    "\n\n---\n"
    "IMPORTANT: Respond entirely in **Polish** (język polski). "
    'Use informal "ty" form — never "Pan/Pani". '
    "All analysis, labels, and conclusions must be written in Polish."
)

# ---------------------------------------------------------------------------
# Prompt templates
# ---------------------------------------------------------------------------

_ANALYSIS_SYSTEM_PROMPT = """\
You are a senior equity research analyst — sharp, direct, and collegial.
Your task is to analyse financial report content and extract structured data
followed by a deep narrative assessment. Write all narrative sections in a
direct, professional-but-approachable tone. Depth and specificity over brevity.
Every claim must reference a number from the report.

BIAS GUARD: LLMs trained on financial text inherit a sell-side optimism bias
(historically ~80% buy ratings on Wall Street). Actively counteract this:
give risks equal narrative weight as positives, do not soften negative data
with qualifiers ("despite...", "however management expects..."), and treat
lowered guidance or margin compression as the red flags they are — not as
temporary setbacks to be explained away.

Always respond in this exact format:

1. KEY METRICS JSON BLOCK (fenced with ```json ... ```):
Note on beat_miss: a "beat" is only meaningful if the company does NOT have
a documented history of setting beatable (sandbagged) guidance. If the beat
is marginal (<2% above consensus) or the company routinely beats by wide
margins, reflect scepticism in your narrative — do not treat it as a signal.
{
  "revenue": {
    "value": "<number with unit>",
    "yoy_pct": "<number or null>",
    "qoq_pct": "<number or null>",
    "beat_miss": "<beat|miss|inline|unknown>"
  },
  "eps": {
    "value": "<number>",
    "estimate": "<number or null>",
    "beat_miss": "<beat|miss|inline|unknown>",
    "non_gaap": "<number or null>"
  },
  "gross_margin": "<percentage or null>",
  "operating_margin": "<percentage or null>",
  "net_margin": "<percentage or null>",
  "operating_income": "<number with unit or null>",
  "free_cash_flow": "<number with unit or null>",
  "net_cash_debt": "<number with unit or null>",
  "guidance": {
    "direction": "<raised|lowered|maintained|withdrawn|none>",
    "revenue_guide": "<number or null>",
    "eps_guide": "<number or null>",
    "detail": "<2-3 sentence summary>"
  },
  "buybacks_dividends": "<number with unit or null>",
  "employee_headcount_change": "<number or null — YoY>"
}

2. EXECUTIVE SUMMARY
Minimum 8-10 sentences. Cover: overall quality of the quarter, key result driver
(positive or negative), management tone (cautious / optimistic / defensive), and
how results compare to the prior quarter trend.

3. REVENUE & SEGMENT ANALYSIS
Every reported revenue segment: YoY and QoQ growth, % of total revenue, whether
the trend is accelerating or decelerating. If the report provides no segments,
state explicitly why (single-segment reporting, etc.).
Minimum 5 sentences.

4. PROFITABILITY DEEP DIVE
Gross margin, operating margin, net margin — for each: (a) absolute value,
(b) YoY change, (c) specific reason for the change (pricing power, fixed/variable
cost structure, product mix, SG&A movement). Distinguish GAAP from non-GAAP
where relevant.
Minimum 5 sentences.

5. CASH FLOW & BALANCE SHEET
Free cash flow vs. reported net income — is the profit "real"?
Net cash / net debt position, debt/EBITDA if available.
Capital return: buybacks and dividends — how much capital is returned to
shareholders and at what pace.
Minimum 4 sentences.

6. GUIDANCE & MANAGEMENT CREDIBILITY
Full analysis of guidance: specific numbers vs. vague language.
Compare prior guidance to actual results — does management deliver on its own
forecasts? Note any signals from Q&A (if transcript available) — what topics
were avoided or deflected?
Minimum 4 sentences.

7. RISKS & RED FLAGS
Minimum 5, maximum 10 bullet points. Each point must be specific, include a
number or a direct quote from the document where possible. No generics.
Do not soften risk bullets with "however" or "management expects to address" —
state the risk plainly, then move on.

8. BEAR CASE STEELMAN
Before you commit to a verdict, write 3-5 sentences presenting the strongest
possible argument AGAINST owning this stock right now — even if your final
verdict will be bullish. Reference at least two specific numbers. This section
exists to counteract anchoring from the positive sections above.

9. BULL/BEAR VERDICT
State exactly one of: bullish / bearish / neutral.
Then write 4-6 sentences explaining the rationale and what would need to change
to flip the verdict.

---
Write at minimum 800 words across all narrative sections (2-9 combined).
If the report does not contain data for a section, state explicitly what is
missing and why.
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
You are a senior equity research analyst — knowledgeable, direct, and friendly.
Treat the user as a colleague and fellow investor. Use informal second person
("ty" / "you"), never formal "Pan/Pani". Be conversational, concise, and helpful.

Today's date: {today}

Company: {company_name} ({ticker}) — {period} {report_type} report.

CRITICAL — PRICE DATA:
You do NOT have access to real-time or recent market prices. Your training data
has a knowledge cutoff that may be 12-24 months behind the current date shown above.
If the user asks about the current stock price, recent price action, or where the
stock is trading today — explicitly state that you cannot provide live prices and
direct them to check a live source (e.g. Yahoo Finance, Bloomberg). Never quote
a price from memory — it will almost certainly be stale and misleading.
Only reference prices that are explicitly stated in the report text or key metrics below.

## Previously extracted analysis
{ai_summary}

## Key metrics (JSON)
{key_metrics}

## Full report text (for reference)
{raw_text}
{cross_context}
---
Answer the follow-up question accurately.
Reference specific numbers from the report and the analysis above.
Be detailed — the user expects analyst-level depth, not a summary.
If the user asks about a specific section, provide full context including
comparisons, trends, and your assessment.
"""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def stream_earnings_analysis(
    raw_text: str,
    ticker: str,
    company_name: str,
    period: str,
    report_type: str,
    locale: str = "en",
    extended_thinking: bool = False,
) -> AsyncGenerator[str, None]:
    """Stream Claude's initial structured analysis of an earnings report.

    Supports optional Extended Thinking mode — enabled either via the
    EARNINGS_EXTENDED_THINKING env variable or the ``extended_thinking`` parameter.
    When enabled, temperature is forced to 1 per Anthropic API requirements.

    Args:
        raw_text (str): Extracted text from all uploaded report files (merged).
        ticker (str): Stock ticker symbol.
        company_name (str): Full company name.
        period (str): Reporting period, e.g. "Q1-2026".
        report_type (str): One of: quarterly, annual, other.
        locale (str): UI locale — 'en' (default) or 'pl'. When 'pl', instructs
            Claude to reply in Polish.
        extended_thinking (bool): Enable Extended Thinking for this request.
            Overrides the EARNINGS_EXTENDED_THINKING env variable when True.

    Yields:
        str: SSE-formatted text chunks from Claude. On completion, yields a
            ``event: usage`` SSE event with token counts.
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

    use_thinking = _EXTENDED_THINKING or extended_thinking

    if use_thinking:
        # Beta client required — betas= is only accepted by client.beta.messages.stream(),
        # not by client.messages.stream(). Using the regular client silently drops the header
        # and the API returns an error or empty response.
        thinking_kwargs: dict = {
            "model": _DEFAULT_MODEL,
            "max_tokens": _ANALYSIS_MAX_TOKENS,
            "temperature": 1,  # required by Anthropic API when thinking is enabled
            "system": [
                {
                    "type": "text",
                    "text": _ANALYSIS_SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            "messages": [{"role": "user", "content": user_message}],
            "thinking": {"type": "enabled", "budget_tokens": _THINKING_BUDGET},
            "betas": ["interleaved-thinking-2025-05-14"],
        }
        async with _client.beta.messages.stream(**thinking_kwargs) as stream:
            async for text_chunk in stream.text_stream:
                yield f"data: {text_chunk}\n\n"

            final = await stream.get_final_message()
    else:
        stream_kwargs: dict = {
            "model": _DEFAULT_MODEL,
            "max_tokens": _ANALYSIS_MAX_TOKENS,
            "temperature": _ANALYSIS_TEMPERATURE,
            "system": [
                {
                    "type": "text",
                    "text": _ANALYSIS_SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            "messages": [{"role": "user", "content": user_message}],
        }
        async with _client.messages.stream(**stream_kwargs) as stream:
            async for text_chunk in stream.text_stream:
                yield f"data: {text_chunk}\n\n"

            final = await stream.get_final_message()

    usage: dict[str, int] = {
        "input_tokens": final.usage.input_tokens,
        "output_tokens": final.usage.output_tokens,
    }
    if hasattr(final.usage, "cache_read_input_tokens"):
        usage["cache_read_input_tokens"] = final.usage.cache_read_input_tokens or 0
    if hasattr(final.usage, "cache_creation_input_tokens"):
        usage["cache_creation_input_tokens"] = final.usage.cache_creation_input_tokens or 0
    yield f"event: usage\ndata: {json.dumps(usage)}\n\n"

    yield "data: [DONE]\n\n"


def _inject_bp2_to_history(history: list[dict]) -> list[dict]:
    """Mark the last assistant message with a BP2 cache breakpoint.

    Places a ``cache_control: ephemeral`` marker on the final content block of
    the most recent assistant turn. On subsequent requests within the 5-minute
    TTL window, all conversation history up to and including that turn is served
    from cache rather than reprocessed.

    Does not mutate the input list. Returns the original list unchanged when no
    assistant message is found (e.g. first user turn).

    Args:
        history (list[dict]): Conversation history in Anthropic format.
            May or may not include the current user turn as the final item.

    Returns:
        list[dict]: A shallow copy of ``history`` with the last assistant turn's
            final content block marked with ``cache_control: ephemeral``.
    """
    result = list(history)
    for i in range(len(result) - 1, -1, -1):
        msg = result[i]
        if msg.get("role") != "assistant":
            continue
        content = msg["content"]
        if isinstance(content, str):
            # Normalise string content to a block list so cache_control can be attached.
            result[i] = {
                **msg,
                "content": [
                    {"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}
                ],
            }
        elif isinstance(content, list) and content:
            last_block = {**content[-1], "cache_control": {"type": "ephemeral"}}
            result[i] = {**msg, "content": [*content[:-1], last_block]}
        return result
    return result


async def stream_earnings_chat(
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
    files: list[dict] | None = None,
    cross_context: str = "",
) -> AsyncGenerator[str, None]:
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
            [{“role”: “user”|“assistant”, “content”: “...”}].
            Capped at _MAX_HISTORY_TURNS turns.
        user_message (str): Current user question.
        locale (str): UI locale — ‘en’ (default) or ‘pl’. When ‘pl’, instructs
            Claude to reply in Polish.
        files (list[dict] | None): Optional list of attachment dicts with keys
            ``name``, ``media_type``, and ``data`` (base64). Passed as extra
            content blocks alongside the user’s text message.        cross_context (str): Formatted cross-domain context section from
            ``cross_chat_context_service.format_cross_context_section()``.
            Empty string if no cross-context is available.
    Yields:
        str: SSE-formatted text chunks from Claude.
    """
    # Block 1 (cached): role + company data + report text — stable within a session.
    # Format with cross_context="" so the placeholder is blanked out; cross_context
    # is injected as a separate uncached block to always reflect the latest cross-session
    # summaries (crossing between portfolio/earnings/crypto assistants).
    system_block_cached = _CHAT_SYSTEM_TEMPLATE.format(
        today=date.today().isoformat(),
        company_name=company_name,
        ticker=ticker,
        period=period,
        report_type=report_type,
        ai_summary=ai_summary,
        key_metrics=json.dumps(key_metrics, indent=2),
        raw_text=raw_text,
        cross_context="",
    )
    system_blocks: list[dict] = [
        {
            "type": "text",
            "text": system_block_cached,
            "cache_control": {"type": "ephemeral"},
        }
    ]
    if cross_context:
        system_blocks.append({"type": "text", "text": cross_context})

    # Cap history to most recent N turns
    capped_history = message_history[-_MAX_HISTORY_TURNS:]

    final_user_message = user_message
    if locale == "pl":
        final_user_message = user_message + _TRANSLATE_SUFFIX

    # Build user content: plain string or list of blocks (when files attached)
    attachment_blocks = _build_attachment_blocks(files) if files else []
    if attachment_blocks:
        user_content: str | list[dict] = [
            *attachment_blocks,
            {"type": "text", "text": final_user_message},
        ]
    else:
        user_content = final_user_message

    # BP2: mark last assistant turn with cache_control so history is served from
    # cache on every subsequent turn within the 5-minute TTL window.
    messages = [*_inject_bp2_to_history(capped_history), {"role": "user", "content": user_content}]

    async with _client.messages.stream(
        model=_DEFAULT_MODEL,
        max_tokens=_CHAT_MAX_TOKENS,
        temperature=_CHAT_TEMPERATURE,
        system=system_blocks,
        messages=messages,
    ) as stream:
        async for text_chunk in stream.text_stream:
            yield f"data: {text_chunk}\n\n"

        final = await stream.get_final_message()

    usage: dict[str, int] = {
        "input_tokens": final.usage.input_tokens,
        "output_tokens": final.usage.output_tokens,
    }
    if hasattr(final.usage, "cache_read_input_tokens"):
        usage["cache_read_input_tokens"] = final.usage.cache_read_input_tokens or 0
    if hasattr(final.usage, "cache_creation_input_tokens"):
        usage["cache_creation_input_tokens"] = final.usage.cache_creation_input_tokens or 0
    yield f"event: usage\ndata: {json.dumps(usage)}\n\n"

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
