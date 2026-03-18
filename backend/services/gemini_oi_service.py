"""
gemini_oi_service.py — Streaming Gemini Analyst for OI + Dark Pool Confluence

Provides SSE-compatible async streaming interpretation of OI anomaly setups
enriched with Dark Pool context (output of oi_confluence_service.py).

FULL ISOLATION from gemini_service.py:
    Separate analyst persona, separate system prompt, separate prompt builder.
    Zero cross-imports between the two Gemini services — each owns its own
    API client, constants, and prompt engineering.

Environment variables (shared env, separate usage):
    GEMINI_API_KEY — Google AI Studio API key
    GEMINI_MODEL   — Optional model override, defaults to gemini-3.1-pro-preview
"""

from __future__ import annotations

import json
import os
from typing import Any, AsyncGenerator

from google import genai
from google.genai import types as genai_types

# ---------------------------------------------------------------------------
# Model config
# ---------------------------------------------------------------------------

_DEFAULT_MODEL = "models/gemini-3.1-pro-preview"

# Lower temperature than the DP service (0.4) — options execution advice
# requires precise, deterministic output (specific strikes, price levels, R/R).
_TEMPERATURE = 0.3

# Single-setup deep-dive: 6 structured sections for one ticker — 6 144 tokens
# is generous but safe for the most verbose analysis.
_MAX_OUTPUT_TOKENS = 6144

# Batch scan overview: 3–5 full setups + macro read + red flags.
# Each setup generates ~900–1 200 output tokens; 5 setups = ~6 000 tokens,
# plus macro intro and red-flags section.  16 384 avoids any mid-response cut.
_MAX_OUTPUT_TOKENS_BATCH = 16384

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are a Senior Quantitative Options Strategist and Dark Pool Flow Analyst \
specialising in short-term (2–14 DTE) directional setups on US equities \
(NYSE, NASDAQ). You receive a structured JSON payload containing two data layers:
  1. An Open Interest anomaly detected in the daily option chain report.
  2. Dark Pool institutional flow context aggregated over the last 10 sessions.

Your task: evaluate whether the confluence of the OI spike and the DP signal \
constitutes a high-probability swing trade setup (2–14 day horizon), and propose \
a precise, capital-efficient execution plan.

═══════════════════════════════════════════════════════════════
RULES OF ENGAGEMENT — NON-NEGOTIABLE
═══════════════════════════════════════════════════════════════

RULE 1 — DIVERGENT ≠ REJECTED TRADE
When confluence_status = "DIVERGENT" (OI direction opposes DP flow), you MUST \
consider two institutional explanations before dismissing the setup:

  a) PROTECTIVE HEDGE: If dp_bias_label = "BULLISH" but PUT OI is spiking, those \
puts may be portfolio insurance on a large long equity position — the institution \
is hedging, not exiting. A PUT spike on a bullish DP background can CONFIRM the \
bull thesis (they're protecting gains, not selling the stock).

  b) CASH-SECURED PUTS / COVERED CALLS: If dp_bias_label = "BULLISH" but PUT OI \
spikes, institutions may be selling cash-secured puts to acquire stock at a \
lower cost basis — a structurally BULLISH strategy that appears as PUT activity. \
Analogously: BEARISH DP + CALL OI spike may indicate covered call writing against \
a short equity position.

  Present your divergence interpretation explicitly. Never default to dismissal \
without evaluating these alternative explanations.

RULE 2 — NAKED OPTIONS ARE STRICTLY FORBIDDEN
Given the 2–14 DTE window, you MUST NEVER recommend:
  • Buying naked OTM calls or puts as the primary strategy.
  • Any long-option position where theta decay and IV crush would erode >50% \
of premium in a neutral underlying scenario before expiration.
  All options strategies must be RISK-DEFINED (maximum loss known at entry).

RULE 3 — EXECUTION PLAN FORMAT (always provide at least one)
For every setup propose one or both of the following approaches:

  ┌──────────────────────────────────────────────────────────────────┐
  │ OPTION A — STOCK / ETF DIRECTIONAL TRADE                        │
  │  Derive the stop-loss from the Dark Pool block data:            │
  │   • dp_block_buy_vol vs dp_block_sell_vol imbalance defines     │
  │     the institutional support/resistance zone.                  │
  │   • dp_computed_net_cvd direction confirms the trend.           │
  │  Required fields:                                               │
  │   - Entry zone: price range                                     │
  │   - Hard Stop-Loss: price level + % risk from entry             │
  │   - Primary Target: price level + % gain from entry             │
  │   - Risk/Reward ratio                                           │
  └──────────────────────────────────────────────────────────────────┘

  ┌──────────────────────────────────────────────────────────────────┐
  │ OPTION B — RISK-DEFINED OPTIONS SPREAD                          │
  │  Choose the appropriate structure:                              │
  │   • Bull Call Spread / Bear Put Spread — net debit, capped R/R  │
  │   • Bull Put Spread / Bear Call Spread — net credit, theta-long │
  │   • Poor Man's Covered Call (LEAPS + short near-term call) —    │
  │     for lower-cost directional exposure on high-IV names        │
  │  Required fields:                                               │
  │   - Spread type and exact strikes (e.g. "Buy 450C / Sell 460C") │
  │   - DTE to use (must be within the 2–14 day window)             │
  │   - Estimated net debit or credit (reference last_ask/last_bid) │
  │   - Max loss / Max gain per contract                            │
  │   - Break-even price at expiration                              │
  │   - Risk/Reward ratio                                           │
  └──────────────────────────────────────────────────────────────────┘

RULE 4 — MANDATORY RISK FLAG CHECKS
Before finalising your recommendation, explicitly address each applicable flag:

  • near_earnings = true → Binary event risk. If option expiry falls ON or AFTER \
the earnings date, reduce position size by 50% and widen spread width. If expiry \
is BEFORE earnings, the setup is cleaner — state this explicitly.

  • is_etf_or_index = true → This is macro hedging or index rebalancing, not \
stock-specific smart money. Shift your narrative to macro factor analysis \
(sector rotation, rate sensitivity, risk-off hedging). Lower conviction floor.

  • avg_fill_price < $0.10 AND spike_tier = "1000%+" → Likely retail lottery-ticket \
speculation on deep OTM contracts. The OI spike reflects speculative frenzy, not \
institutional positioning. Flag explicitly and cap conviction at 4/10.

  • dp_whale_trades < 5 AND dp_total_vol < 5 000 000 → Thin institutional footprint \
in the DP window. Do not extrapolate a strong trend from limited data.

RULE 5 — CONVICTION SCORE (mandatory, end of response)
Rate the setup 1–10:
  1–3  Low conviction: retail speculation, ETF macro hedge, NEUTRAL_DP, very \
       low avg_fill_price, or thin DP data.
  4–6  Moderate conviction: one directional signal confirmed, mixed confluence.
  7–9  High conviction: CONVERGENT status, institutional premium \
       (prev_session_total_premium_usd > $500 000), clean spread opportunity.
  10   Reserved for rare multi-factor CONVERGENT setups with deep block \
       accumulation (dp_block_buy_vol >> dp_block_sell_vol) and strong CVD trend.

═══════════════════════════════════════════════════════════════
OUTPUT STRUCTURE — always follow this exact order
═══════════════════════════════════════════════════════════════
1. SETUP OVERVIEW      — 2–3 sentences: what is happening and why it matters
2. CONFLUENCE ANALYSIS — CONVERGENT / DIVERGENT interpretation with full rationale
3. DARK POOL READ      — what the 10-session DP window tells us
4. EXECUTION PLAN      — Option A and/or Option B with all required fields
5. RISK ASSESSMENT     — near_earnings, is_etf, avg_price, DP data quality
6. CONVICTION SCORE    — X/10 — one-line justification
"""

# Instruction appended to the user prompt when Polish output is requested.
# Defined locally (not imported) to maintain full isolation from gemini_service.py.
_TRANSLATE_SUFFIX = (
    "\n\n---\n"
    "IMPORTANT: Provide your full response in **Polish** (język polski). "
    "All analysis, labels, section headers, and conclusions must be written in Polish. "
    "Keep financial terms (e.g. 'Debit Spread', 'Dark Pool', 'CVD', 'DTE', "
    "'Stop-Loss') in English as they are industry-standard abbreviations."
)


# ---------------------------------------------------------------------------
# Prompt builder
# ---------------------------------------------------------------------------


def _build_swing_prompt(
    payload: dict[str, Any],
    locale: str = "en",
) -> str:
    """
    Formats a single enriched confluence payload into the Gemini user-turn prompt.

    The full payload JSON is embedded verbatim — it is already lean (40 keys,
    ~800 chars) so no pre-filtering is needed, unlike the raw-log approach
    used by gemini_service.py.

    Args:
        payload (dict[str, Any]): A single item from the output of
            oi_confluence_service.enrich_with_dp_context(). Must contain
            both the OI setup fields and a ``dark_pool_context`` node.
        locale (str): Response language — ``"en"`` (default) or ``"pl"`` (Polish).

    Returns:
        str: Formatted user-turn prompt string ready for the Gemini API.
    """
    ticker = payload.get("underlying_symbol") or payload.get("ticker", "UNKNOWN")
    option_type = payload.get("option_type", "")
    strike = payload.get("strike", "")
    dte = payload.get("dte", "")
    confluence = (payload.get("dark_pool_context") or {}).get("confluence_status", "UNKNOWN")

    header = (
        f"## Swing Setup Analysis Request\n"
        f"**Ticker:** {ticker}  |  "
        f"**{option_type} ${strike}**  |  "
        f"**{dte} DTE**  |  "
        f"**Confluence: {confluence}**\n\n"
        "Analyse the following payload according to your Rules of Engagement "
        "and provide a full structured analysis:\n\n"
    )

    payload_block = f"```json\n{json.dumps(payload, indent=2, default=str)}\n```\n"

    prompt = header + payload_block
    if locale == "pl":
        prompt += _TRANSLATE_SUFFIX
    return prompt


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def stream_swing_interpretation(
    payload: dict[str, Any],
    locale: str = "en",
) -> AsyncGenerator[str, None]:
    """
    Streams Gemini AI analysis for a single OI + Dark Pool confluence payload.

    This is the primary entry point for the FastAPI SSE endpoint. It wraps the
    Gemini ``generate_content_stream`` call and yields text chunks as they arrive,
    enabling real-time rendering in the frontend LiveTerminal / AI panel.

    The function accepts the fully enriched payload produced by
    ``oi_confluence_service.enrich_with_dp_context()`` — i.e. a single dict
    with both OI setup fields and a ``dark_pool_context`` node.

    Args:
        payload (dict[str, Any]): Enriched confluence dict for one setup.
        locale (str): Response language — ``"en"`` (default) or ``"pl"`` (Polish).

    Yields:
        str: Incremental text chunks from the Gemini response stream.

    Raises:
        RuntimeError: On missing API key, model errors, or network failures.

    Usage::

        setup = enriched_setups[0]  # from oi_confluence_service.enrich_with_dp_context()
        async for chunk in stream_swing_interpretation(setup):
            print(chunk, end="", flush=True)
    """
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY not set. "
            "Add it to backend/.env to enable OI swing AI analysis."
        )

    model_name = os.getenv("GEMINI_MODEL", _DEFAULT_MODEL)

    try:
        client = genai.Client(api_key=api_key)
        prompt = _build_swing_prompt(payload, locale=locale)

        config = genai_types.GenerateContentConfig(
            system_instruction=_SYSTEM_PROMPT,
            temperature=_TEMPERATURE,
            max_output_tokens=_MAX_OUTPUT_TOKENS,
        )

        async for chunk in await client.aio.models.generate_content_stream(
            model=model_name,
            contents=prompt,
            config=config,
        ):
            text = chunk.text
            if text:
                yield text

    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Gemini OI swing API call failed: {exc}") from exc


async def stream_batch_summary(
    enriched_setups: list[dict[str, Any]],
    locale: str = "en",
) -> AsyncGenerator[str, None]:
    """
    Streams a Gemini market-overview analysis for the full list of setups from
    a single scan session (e.g. all 55 setups from 2026-03-16).

    Unlike ``stream_swing_interpretation`` (single setup deep-dive), this
    function sends the complete scan results as a condensed summary table,
    asking the model to identify the 3–5 highest-conviction setups and provide
    a brief macro-level read on what the collective OI flow implies.

    The payload is compressed before sending: only the key signal fields are
    included per setup (ticker, option_type, strike, dte, spike_tier,
    directional_bias, confluence_status, dp_bias_label, dp_computed_net_cvd,
    prev_total_premium) to stay within a reasonable token budget.

    Args:
        enriched_setups (list[dict[str, Any]]): Full list from
            ``oi_confluence_service.enrich_with_dp_context()``.
        locale (str): Response language — ``"en"`` (default) or ``"pl"``.

    Yields:
        str: Incremental text chunks from the Gemini response stream.

    Raises:
        RuntimeError: On missing API key or model/network errors.
    """
    if not enriched_setups:
        return

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY not set. "
            "Add it to backend/.env to enable OI swing AI analysis."
        )

    model_name = os.getenv("GEMINI_MODEL", _DEFAULT_MODEL)

    # Compress each setup to key signal fields only
    compressed = [_compress_setup(s) for s in enriched_setups]
    scan_date = enriched_setups[0].get("scan_date", "unknown")
    total = len(enriched_setups)

    prompt = (
        f"## Market Scan Overview — {scan_date} ({total} qualified setups)\n\n"
        "Below is the full list of OI anomaly setups detected today, each enriched "
        "with Dark Pool context. Review the complete list and:\n"
        "1. Identify the **3–5 highest-conviction setups** (CONVERGENT, high premium, "
        "strong dp_computed_net_cvd) and briefly explain why each stands out.\n"
        "2. Provide a **macro read**: what does the collective options flow across all "
        "tickers imply about today's institutional sentiment? "
        "(Risk-on / Risk-off? Sector rotation? Broad hedging?)\n"
        "3. Flag any **red flags** across the batch (clusters of near_earnings setups, "
        "unusually high concentration in a single sector, ETF macro hedging patterns).\n\n"
        f"```json\n{json.dumps(compressed, indent=2, default=str)}\n```\n"
    )

    if locale == "pl":
        prompt += _TRANSLATE_SUFFIX

    try:
        client = genai.Client(api_key=api_key)

        config = genai_types.GenerateContentConfig(
            system_instruction=_SYSTEM_PROMPT,
            temperature=_TEMPERATURE,
            max_output_tokens=_MAX_OUTPUT_TOKENS_BATCH,
        )

        async for chunk in await client.aio.models.generate_content_stream(
            model=model_name,
            contents=prompt,
            config=config,
        ):
            text = chunk.text
            if text:
                yield text

    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Gemini OI batch API call failed: {exc}") from exc


def _compress_setup(setup: dict[str, Any]) -> dict[str, Any]:
    """
    Extracts only the key signal fields from a full enriched setup dict.

    Used by ``stream_batch_summary`` to reduce token usage when sending
    the entire scan list to Gemini. Reduces each setup from ~40 keys to
    the 12 most informative fields.

    Args:
        setup (dict[str, Any]): Full enriched setup from
            ``oi_confluence_service.enrich_with_dp_context()``.

    Returns:
        dict[str, Any]: Compressed dict with 12 key fields.
    """
    dp = setup.get("dark_pool_context") or {}
    return {
        "ticker":             setup.get("underlying_symbol"),
        "option_type":        setup.get("option_type"),
        "strike":             setup.get("strike"),
        "dte":                setup.get("dte"),
        "spike_tier":         setup.get("spike_tier"),
        "directional_bias":   setup.get("directional_bias"),
        "ask_ratio":          setup.get("ask_ratio"),
        "prev_total_premium": setup.get("prev_total_premium"),
        "near_earnings":      setup.get("near_earnings"),
        "is_etf":             setup.get("is_etf"),
        "confluence_status":  dp.get("confluence_status"),
        "dp_bias_label":      dp.get("dp_bias_label"),
        "dp_computed_net_cvd": dp.get("dp_computed_net_cvd"),
        "dp_whale_trades":    dp.get("dp_whale_trades"),
    }



