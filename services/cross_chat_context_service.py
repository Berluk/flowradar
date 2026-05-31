"""
cross_chat_context_service.py — Cross-domain AI context sharing.

Implements Option A (Session Summaries + Cross-Context Injection):

  1. generate_session_summary() — calls Claude to produce a compact summary
     of a completed chat session turn. Persisted back to the session model.

  2. get_cross_context_for_user() — queries all three chat domains (assistant,
     earnings, crypto) and returns the most recent non-empty summaries as a
     formatted block ready for system prompt injection.

  3. format_cross_context_section() — converts raw summary snippets into the
     markdown block injected into each service's system prompt.

Designed to be called from async Django views. All ORM access is wrapped in
sync_to_async — never import this module in synchronous code paths.

Environment variables required:
    ANTHROPIC_API_KEY — Anthropic API key (sk-ant-...)
"""

from __future__ import annotations

import logging
import os
import re
from datetime import UTC, datetime, timedelta

import anthropic

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

_client = anthropic.AsyncAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Model used for summary generation — intentionally the cheapest/fastest.
_SUMMARY_MODEL = "claude-haiku-4-5"

# Token budget for summary output. Short on purpose — summaries must be dense.
_SUMMARY_MAX_TOKENS = 250

# How many days back to scan when fetching cross-domain context.
_CROSS_CONTEXT_LOOKBACK_DAYS = 14

# Maximum number of summaries to inject across all domains.
_MAX_SUMMARIES = 5

# Domain label map — used in the formatted context block.
_DOMAIN_LABELS: dict[str, str] = {
    "assistant": "Portfolio Assistant",
    "earnings": "Earnings Analyzer",
    "crypto": "Crypto / RWA Assistant",
}

# ---------------------------------------------------------------------------
# Summary generation
# ---------------------------------------------------------------------------

_SUMMARY_SYSTEM_PROMPT = """\
You are a note-taking assistant for an AI investment platform.
Your job is to distill a chat session into a compact, information-dense summary
that another AI agent can use as background context.

Rules:
- Maximum 200 words. Be ruthlessly concise.
- Focus on: investment theses, tickers mentioned, conclusions reached,
  risks identified, and any explicit decisions made by the user.
- Do NOT include pleasantries, meta-commentary, or session administration.
- Write in English regardless of the conversation language.
- If the session has no meaningful investment content, output exactly: [no meaningful content]
"""

_SUMMARY_USER_TEMPLATE = """\
Domain: {domain_label}
{ticker_line}

Conversation transcript:
{transcript}

Summarise this session for cross-context injection.
"""


async def generate_session_summary(
    domain: str,
    transcript: str,
    ticker: str | None = None,
) -> str:
    """Generate a compact session summary via Claude Haiku.

    Args:
        domain (str): One of ``"assistant"``, ``"earnings"``, ``"crypto"``.
        transcript (str): Full conversation transcript (user + assistant turns).
        ticker (str | None): Primary ticker discussed, if known.

    Returns:
        str: Compact summary (≤200 words). Empty string on error.
    """
    domain_label = _DOMAIN_LABELS.get(domain, domain)
    ticker_line = f"Primary ticker: {ticker}" if ticker else "No specific ticker focus."

    user_message = _SUMMARY_USER_TEMPLATE.format(
        domain_label=domain_label,
        ticker_line=ticker_line,
        transcript=transcript[:12000],  # hard cap — avoid huge transcripts
    )

    try:
        response = await _client.messages.create(
            model=_SUMMARY_MODEL,
            max_tokens=_SUMMARY_MAX_TOKENS,
            temperature=0.1,
            system=_SUMMARY_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_message}],
        )
        summary_text: str = response.content[0].text.strip()
        if summary_text == "[no meaningful content]":
            return ""
        return summary_text
    except Exception as exc:
        logger.warning("Summary generation failed for domain=%s: %s", domain, exc)
        return ""


# ---------------------------------------------------------------------------
# Cross-context retrieval
# ---------------------------------------------------------------------------


async def get_cross_context_for_user(
    user_id: int,
    exclude_domain: str,
    days: int = _CROSS_CONTEXT_LOOKBACK_DAYS,
) -> list[str]:
    """Return formatted summary snippets from other chat domains for a user.

    Queries `ChatSession`, `EarningsChatSession`, and `CryptoSession` tables,
    filtered by `user_id`, `summary != ""`, and
    `summary_updated_at >= now - days`. Excludes the calling domain.

    Results are sorted by recency and capped at `_MAX_SUMMARIES`.

    Args:
        user_id (int): The authenticated user's PK.
        exclude_domain (str): Domain of the calling service — omitted from results.
            One of ``"assistant"``, ``"earnings"``, ``"crypto"``.
        days (int): How far back to look for summaries.

    Returns:
        list[str]: Formatted snippet strings, each prefixed with domain label
            and date. Empty list if no relevant summaries exist.
    """

    cutoff = datetime.now(tz=UTC) - timedelta(days=days)
    snippets: list[tuple[datetime, str, str]] = []

    if exclude_domain != "assistant":
        snippets.extend(await _fetch_assistant_snippets(user_id, cutoff))

    if exclude_domain != "earnings":
        snippets.extend(await _fetch_earnings_snippets(user_id, cutoff))

    if exclude_domain != "crypto":
        snippets.extend(await _fetch_crypto_snippets(user_id, cutoff))

    # Sort by recency, cap
    snippets.sort(key=lambda t: t[0], reverse=True)
    top = snippets[:_MAX_SUMMARIES]

    return [snippet_text for _, _, snippet_text in top]


async def _fetch_assistant_snippets(
    user_id: int,
    cutoff: datetime,
) -> list[tuple[datetime, str, str]]:
    """Fetch recent non-empty summaries from ChatSession (assistant domain).

    Args:
        user_id (int): User PK to filter by.
        cutoff (datetime): Minimum summary_updated_at threshold.

    Returns:
        list[tuple[datetime, str, str]]: (updated_at, domain, formatted_snippet).
    """
    from asgiref.sync import sync_to_async

    from apps.assistant.models import ChatSession

    rows = await sync_to_async(
        lambda: list(
            ChatSession.objects.filter(
                user_id=user_id,
                summary_updated_at__gte=cutoff,
            )
            .exclude(summary="")
            .order_by("-summary_updated_at")
            .values("title", "summary", "summary_updated_at")[:5]
        )
    )()

    result: list[tuple[datetime, str, str]] = []
    for row in rows:
        label = f"[Portfolio Assistant | {row['summary_updated_at'].strftime('%Y-%m-%d')}]"
        if row["title"]:
            label += f" — {row['title']}"
        text = f"{label}\n{row['summary']}"
        result.append((row["summary_updated_at"], "assistant", text))
    return result


# ---------------------------------------------------------------------------
# Earnings helpers
# ---------------------------------------------------------------------------


def _extract_section_2(ai_summary: str, max_chars: int = 700) -> str:
    """Extract the executive summary section (section 2) from an AI analysis text.

    The analysis can be in English or Polish. The section heading always follows
    the pattern ``## 2. <TITLE>`` regardless of language. Returns the section body
    truncated to ``max_chars``, or an empty string if not found.

    Args:
        ai_summary (str): Full AI analysis text including the JSON metrics block.
        max_chars (int): Maximum number of characters to return.

    Returns:
        str: The section 2 body text, truncated if needed.
    """
    if not ai_summary:
        return ""
    # Section headers use "## 2." prefix in all locale variants
    match = re.search(
        r"##\s*2\.\s+[^\n]+\n+(.*?)(?=\n##\s*3\.|\Z)",
        ai_summary,
        re.DOTALL,
    )
    if match:
        body = match.group(1).strip()
        return body[:max_chars] + ("..." if len(body) > max_chars else "")
    return ""


async def _fetch_earnings_snippets(
    user_id: int,
    cutoff: datetime,
) -> list[tuple[datetime, str, str]]:
    """Fetch recent non-empty summaries from EarningsChatSession (earnings domain).

    Args:
        user_id (int): User PK to filter by.
        cutoff (datetime): Minimum summary_updated_at threshold.

    Returns:
        list[tuple[datetime, str, str]]: (updated_at, domain, formatted_snippet).
    """
    from asgiref.sync import sync_to_async

    from apps.earnings.models import EarningsAnalysis, EarningsChatSession

    # --- Branch 1: sessions that already have a Haiku summary (chat sessions) ---
    session_rows = await sync_to_async(
        lambda: list(
            EarningsChatSession.objects.filter(
                user_id=user_id,
                summary_updated_at__gte=cutoff,
            )
            .exclude(summary="")
            .select_related("report")
            .order_by("-summary_updated_at")
            .values(
                "summary",
                "summary_updated_at",
                "report_id",
                "report__ticker",
                "report__period",
                "report__report_type",
            )[:5]
        )
    )()

    result: list[tuple[datetime, str, str]] = []
    covered_report_ids: set[int] = set()

    for row in session_rows:
        ticker = row.get("report__ticker", "")
        period = row.get("report__period", "")
        rtype = row.get("report__report_type", "")
        date_str = row["summary_updated_at"].strftime("%Y-%m-%d")
        label = f"[Earnings Analyzer | {date_str}] — {ticker} {period} {rtype}".strip()
        text = f"{label}\n{row['summary']}"
        result.append((row["summary_updated_at"], "earnings", text))
        covered_report_ids.add(row["report_id"])

    # --- Branch 2: historical analyses with no chat-session summary yet ---
    # Build a snippet from key_metrics + sentiment + executive summary section
    # so no extra Haiku call is needed at query time.
    analysis_rows = await sync_to_async(
        lambda: list(
            EarningsAnalysis.objects.filter(
                report__user_id=user_id,
                updated_at__gte=cutoff,
            )
            .exclude(ai_summary="")
            .select_related("report")
            .order_by("-updated_at")
            .values(
                "updated_at",
                "sentiment",
                "key_metrics",
                "ai_summary",
                "report_id",
                "report__ticker",
                "report__period",
                "report__report_type",
            )[:10]
        )
    )()

    for row in analysis_rows:
        if row["report_id"] in covered_report_ids:
            continue  # already covered by a richer chat-session summary
        ticker = row.get("report__ticker", "")
        period = row.get("report__period", "")
        rtype = row.get("report__report_type", "")
        date_str = row["updated_at"].strftime("%Y-%m-%d")
        label = f"[Earnings Analyzer | {date_str}] — {ticker} {period} {rtype}".strip()

        # Build metrics one-liner from key_metrics + sentiment
        km: dict = row.get("key_metrics") or {}
        revenue = (km.get("revenue") or {}).get("value", "")
        eps = (km.get("eps") or {}).get("value", "")
        gm = km.get("gross_margin", "")
        guidance_dir = (km.get("guidance") or {}).get("direction", "")
        sentiment = row.get("sentiment", "unknown")

        parts: list[str] = [f"Sentiment: {sentiment}"]
        if revenue:
            parts.append(f"Revenue: {revenue}")
        if eps:
            parts.append(f"EPS: {eps}")
        if gm:
            parts.append(f"Gross margin: {gm}")
        if guidance_dir:
            parts.append(f"Guidance: {guidance_dir}")

        metrics_line = " | ".join(parts)

        # Append executive summary section so the assistant has narrative context,
        # not just parsed metadata — this is what the user expects to be shared.
        exec_summary = _extract_section_2(row.get("ai_summary", ""))
        if exec_summary:
            snippet_body = f"{metrics_line}\nExecutive Summary: {exec_summary}"
        else:
            snippet_body = metrics_line

        text = f"{label}\n{snippet_body}"
        result.append((row["updated_at"], "earnings", text))
        covered_report_ids.add(row["report_id"])

    return result


async def _fetch_crypto_snippets(
    user_id: int,
    cutoff: datetime,
) -> list[tuple[datetime, str, str]]:
    """Fetch recent non-empty summaries from CryptoSession (crypto domain).

    Args:
        user_id (int): User PK to filter by.
        cutoff (datetime): Minimum summary_updated_at threshold.

    Returns:
        list[tuple[datetime, str, str]]: (updated_at, domain, formatted_snippet).
    """
    from asgiref.sync import sync_to_async

    from apps.crypto.models import CryptoSession

    rows = await sync_to_async(
        lambda: list(
            CryptoSession.objects.filter(
                user_id=user_id,
                summary_updated_at__gte=cutoff,
            )
            .exclude(summary="")
            .order_by("-summary_updated_at")
            .values("title", "summary", "summary_updated_at")[:5]
        )
    )()

    result: list[tuple[datetime, str, str]] = []
    for row in rows:
        date_str = row["summary_updated_at"].strftime("%Y-%m-%d")
        label = f"[Crypto / RWA Assistant | {date_str}]"
        if row["title"] and row["title"] != "New session":
            label += f" — {row['title']}"
        text = f"{label}\n{row['summary']}"
        result.append((row["summary_updated_at"], "crypto", text))
    return result


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------


def format_cross_context_section(snippets: list[str]) -> str:
    """Format cross-domain summary snippets into a system prompt section.

    Args:
        snippets (list[str]): Formatted snippet strings from
            ``get_cross_context_for_user()``.

    Returns:
        str: A markdown section ready for injection into a system prompt.
            Empty string if ``snippets`` is empty.
    """
    if not snippets:
        return ""
    joined = "\n\n".join(snippets)
    return (
        "\n\n## Context from your other recent conversations\n\n"
        "The user has had recent conversations in other sections of this platform. "
        "Use this context to provide more coherent, personalised analysis. "
        "Do NOT repeat this information back to the user unless directly relevant.\n\n"
        f"{joined}"
    )


# ---------------------------------------------------------------------------
# Transcript builder — shared by all views
# ---------------------------------------------------------------------------


def build_transcript(messages: list[dict]) -> str:
    """Build a plain-text transcript from a list of message dicts.

    Args:
        messages (list[dict]): Each dict has keys ``role`` and ``content``.

    Returns:
        str: Newline-separated transcript with role prefixes.
    """
    lines: list[str] = []
    for msg in messages:
        role = msg.get("role", "unknown").upper()
        content = msg.get("content", "")
        lines.append(f"{role}: {content}")
    return "\n\n".join(lines)
