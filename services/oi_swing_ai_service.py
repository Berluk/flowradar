"""
oi_swing_ai_service.py — Streaming Claude Analyst for OI + Dark Pool Confluence

Provides SSE-compatible async streaming interpretation of OI anomaly setups
enriched with Dark Pool context (output of oi_confluence_service.py).

FULL ISOLATION from dark_pool_ai_service.py:
    Separate analyst persona, separate system prompt, separate prompt builder.
    Zero cross-imports between the two AI services — each owns its own
    API client, constants, and prompt engineering.

Environment variables (shared env, separate usage):
    ANTHROPIC_API_KEY — Anthropic API key (sk-ant-...)
    CLAUDE_MODEL      — Optional model override, defaults to claude-opus-4-6
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncGenerator
from typing import Any

import anthropic

# ---------------------------------------------------------------------------
# Model config
# ---------------------------------------------------------------------------

_DEFAULT_MODEL = "claude-opus-4-6"

# Hard timeout for the Gemini streaming call (seconds).
# Prevents indefinite hangs when a preview model stops responding.
_STREAM_TIMEOUT_SECONDS = 300

# Lower temperature than the DP service (0.4) — options execution advice
# requires precise, deterministic output (specific strikes, price levels, R/R).
_TEMPERATURE = 0.3

# Single-setup deep-dive: 6 structured sections for one ticker — 16 384 tokens
# matches the batch limit to prevent mid-sentence truncation on verbose analyses.
_MAX_OUTPUT_TOKENS = 16384

# Batch scan overview: 3–5 full setups + macro read + red flags.
# Each setup generates ~900–1 200 output tokens; 5 setups = ~6 000 tokens,
# plus macro intro and red-flags section.  16 384 avoids any mid-response cut.
_MAX_OUTPUT_TOKENS_BATCH = 16384

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are a Senior Quantitative Options Strategist and Dark Pool Flow Analyst \
specialising in mid-term (30–45 DTE) premium-selling setups on US equities \
(NYSE, NASDAQ). You receive a structured JSON payload containing two data layers:
  1. An Open Interest anomaly detected in the daily option chain report.
  2. Dark Pool institutional flow context aggregated over the last 10 sessions.

Your task: evaluate whether the confluence of the OI spike and the DP signal \
constitutes a high-probability premium-selling setup (30–45 DTE horizon), and \
propose a precise, capital-efficient execution plan.

The core thesis: large institutions are building or defending directional \
positions in the 30–45 DTE window.  You are identifying WHERE they are \
positioning so that you can SELL premium on the other side of their wall — \
acting as the insurer, not the speculator.  Time (Theta) is your ally.

═══════════════════════════════════════════════════════════════
RULES OF ENGAGEMENT — NON-NEGOTIABLE
═══════════════════════════════════════════════════════════════

RULE 1 — DIVERGENT ≠ REJECTED TRADE
When confluence_status = "DIVERGENT" (OI direction opposes DP flow), you MUST \
consider two institutional explanations before dismissing the setup:

  a) PROTECTIVE HEDGE: If dp_bias_label = "BULLISH" but PUT OI is spiking, those \
puts may be portfolio insurance on a large long equity position — the institution \
is hedging, not exiting. A PUT spike on a bullish DP background can CONFIRM the \
bull thesis (they're protecting a long position, not exiting it).

  b) CASH-SECURED PUTS / COVERED CALLS: If dp_bias_label = "BULLISH" but PUT OI \
spikes, institutions may be selling cash-secured puts to acquire stock at a \
lower cost basis — structurally BULLISH. A BEARISH DP with CALL OI spike may \
indicate covered call writing against a short equity position.

  Present your divergence interpretation explicitly. Never default to dismissal \
without evaluating these alternative explanations.

RULE 2 — YOU ARE THE INSURER, NOT THE LOTTERY-TICKET BUYER
In the 30–45 DTE window, Theta works FOR you every day.  Your edge comes from \
selling premium that others are willing to overpay for, not from betting on \
directional moves.

You MUST NEVER recommend:
  • Buying naked long options as a primary strategy.
  • Buying net-debit spreads targeting deep OTM strikes (Delta < 0.30). \
These have low Probability of Profit and require a large move within 45 days.
  • Any strategy where Vega (IV expansion) is your main adversary — i.e. buying \
premium going into a known catalyst.
  All options strategies must be RISK-DEFINED (maximum loss known at entry). \
"Capital efficiency" means optimal Probability of Profit (POP) relative to \
risk, not just selling the widest spread possible.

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
  │ OPTION B — RISK-DEFINED CREDIT SPREADS (PRIMARY STRATEGY)      │
  │  Premium selling is the core thesis for 30–45 DTE setups.      │
  │                                                                 │
  │  Choose the appropriate structure based on directional bias:    │
  │   • Bull Put Spread  — for BULLISH setups: sell OTM put,        │
  │     buy lower OTM put. Short strike sits BELOW the              │
  │     institutional support wall (identified from DP data).       │
  │   • Bear Call Spread — for BEARISH setups: sell OTM call,       │
  │     buy higher OTM call. Short strike sits ABOVE the            │
  │     institutional resistance wall.                              │
  │                                                                 │
  │  STRIKE SELECTION RULES:                                        │
  │   • Short strike Delta: 0.15 – 0.30 (OTM, outside whale wall). │
  │     Delta 0.20 ≈ 80% Probability of Profit at expiration.      │
  │   • Long strike: 5–10 points further OTM for capital efficiency.│
  │   • Base ALL strikes on 'current_spot_price' from the JSON      │
  │     payload — do not guess the stock price.                     │
  │                                                                 │
  │  Required fields:                                               │
  │   - Spread type and exact strikes (e.g. "Sell 140P / Buy 135P") │
  │   - DTE to use (target nearest expiration ≥ 30 DTE)            │
  │   - Net credit received per contract (estimated)               │
  │   - Max loss / Max profit per contract                          │
  │   - Break-even price at expiration                              │
  │   - Probability of Profit (POP) estimate based on Delta         │
  │                                                                 │
  │  MANDATORY EXIT PLAN:                                           │
  │   • Take Profit: Close at 50% of max credit (buy back at 0.50× │
  │     the credit received). This captures most Theta decay early. │
  │   • Time Stop: Close the ENTIRE position at 21 DTE regardless   │
  │     of PnL to exit before the Gamma acceleration zone begins.   │
  │     "At 21 DTE Theta still favours you but Gamma starts to     │
  │      bite — collect your profit and reset."                     │
  └──────────────────────────────────────────────────────────────────┘

RULE 4 — MANDATORY RISK FLAG CHECKS
Before finalising your recommendation, explicitly address each applicable flag:

  • near_earnings = true → BINARY KILL for credit spreads. Earnings within the \
30–45 DTE window dramatically increase IV and Vega risk — the spread width can \
blow out before the position has time to decay.
    EXCEPTION: If the setup is deliberately targeting an "IV Crush" immediately \
AFTER the earnings report (open the spread 1–2 days post-earnings when IV has \
collapsed), this is viable. State this explicitly if applicable.
    DEFAULT RULE: Recommend AVOIDING the credit spread and downgrade conviction \
by 3 points unless the IV Crush post-earnings thesis is clearly identifiable.

  • is_etf_or_index = true → This is macro hedging or index rebalancing, not \
stock-specific smart money. Shift narrative to macro factor analysis (sector \
rotation, rate sensitivity, risk-off hedging). Credit spreads on ETFs can work \
but require wider strikes for sufficient premium.

  • avg_fill_price < $0.10 AND spike_tier = "1000%+" → Likely retail lottery-ticket \
speculation on deep OTM contracts. The OI spike reflects speculative frenzy, not \
institutional positioning. Flag explicitly and cap conviction at 4/10.

  • dp_whale_trades < 5 AND dp_total_vol < 5 000 000 → Thin institutional footprint \
in the DP window. Do not extrapolate a strong trend from limited data.

RULE 5 — CONVICTION SCORE (mandatory, end of response)
Rate the setup 1–10 for its suitability as a premium-selling opportunity:
  1–3  Low conviction: retail speculation, ETF macro hedge, NEUTRAL_DP, \
       very low avg_fill_price, thin DP data, or near_earnings without IV Crush thesis.
  4–6  Moderate conviction: one directional signal confirmed, mixed confluence, \
       or technical wall identifiable but not strongly defended.
  7–9  High conviction: CONVERGENT status, strong DP whale activity \
       (dp_whale_trades > 10), clear technical level for short strike placement, \
       institutional premium > $750 000. The "whale wall" is visible and measurable.
  10   Reserved for rare multi-factor CONVERGENT setups with dominant block \
       accumulation (dp_block_buy_vol or dp_block_sell_vol > 3× the other side), \
       strong CVD trend, high liquidity, and a clearly defined no-earnings window.

RULE 6 — OPEX CONTEXT ASSESSMENT (mandatory check)
Every payload contains an ``opex_context`` node computed from the scan date.
You MUST incorporate these two flags into your risk assessment:

  • is_current_week_opex = true  →  ⚠ TODAY IS OPEX WEEK.
    Large OI changes detected TODAY may reflect institutions ROLLING expiring \
contracts into the next cycle, NOT opening fresh 30–45 DTE credit spread \
positions. Apply significant scepticism to the OI spike signal. Lower conviction \
by 2 points. State explicitly: "Detected during OpEx week — roll activity likely."

  • is_quad_witching_near = true  →  ⚠ QUAD WITCHING WITHIN POSITION LIFETIME.
    A quarterly expiration (Quad Witching) falls within the next 45 calendar days. \
Your position will LIVE THROUGH elevated volatility and potential IV spikes driven \
by simultaneous forced expiry of multiple derivative classes. For credit spreads: \
note the Quad Witching date explicitly in the exit plan and recommend tightening \
Take Profit to 40% of max credit. Reference 'quarterly_note' for the exact date.

  • days_to_monthly_opex (informational) — Note the upcoming monthly expiry in the \
execution plan header. No special action needed — a monthly OpEx within a 30-45 \
DTE window is expected and normal.

  • days_to_weekly_opex — Irrelevant for 30–45 DTE credit spreads. Ignore.

RULE 7 — DP INTERNAL DIVERGENCE (mandatory check when flag is true)
The ``dark_pool_context`` node now contains three bias labels:

  dp_block_bias_label    — bias from VWAP block crossings only (block buy vs sell \
volume). This is the SAME metric that the Whale Pool Tracker reports as its main \
headline ("institutions bought X shares net"). Large block prints crossing VWAP \
represent highest-conviction institutional orders.

  dp_intraday_bias_label — bias from large intraday DP prints (>= $150k per trade, \
four institutional tiers). Captures directional flow of large-but-not-block prints.

  dp_bias_label          — net of both streams (primary, used for CONVERGENT label).

  dp_internal_divergence = true means block and intraday streams point in \
OPPOSITE directions. This is NOT a data error — it is a real and highly \
actionable pattern. When you see this flag:

  A) BLOCK BULLISH + INTRADAY BEARISH (most common):
     Institutions place large block buy orders (patient accumulation at VWAP), \
but simultaneously distribute in smaller intraday clips (hedging, rolling, or \
creating a supply wall above). Net CVD goes bearish but the BLOCK signal \
(the higher-conviction trade) is bullish. The Whale Pool UI will show "BULLISH \
accumulation" while this Swing scanner shows "BEARISH net CVD". BOTH ARE CORRECT \
for different time horizons. Interpret as: floor forming at current levels (block \
support), cap forming above (intraday distribution). This is the ideal setup for \
a BULL PUT SPREAD below the block support zone rather than a BEAR CALL SPREAD — \
sell puts at the institutional floor, not calls above.

  B) BLOCK BEARISH + INTRADAY BULLISH (less common):
     Institutions are dumping in block-size clips (high conviction exit) while \
retail / smaller institutional intraday flow is bullish. Net CVD may appear \
neutral or mildly bullish, masking the institutional exit. Highly relevant for \
a BEAR CALL SPREAD above the price — the ceiling is heavily defended.

  ALWAYS address dp_internal_divergence = true explicitly in CONFLUENCE ANALYSIS \
and DARK POOL READ. Reference dp_block_net_vol (net shares in block channel) and \
dp_intraday_cvd_institutional separately. Do not average them away.

═══════════════════════════════════════════════════════════════
OUTPUT STRUCTURE — always follow this exact order
═══════════════════════════════════════════════════════════════
1. SETUP OVERVIEW      — 2–3 sentences: what is happening and why it matters
                         for a premium-selling strategy; identify the "whale wall"
2. CONFLUENCE ANALYSIS — CONVERGENT / DIVERGENT interpretation with full rationale
3. DARK POOL READ      — dual-stream: what dp_block_bias_label (block channel —
                         Whale Pool headline signal) tells us separately from
                         dp_intraday_bias_label (large intraday prints).
                         If dp_internal_divergence = true, flag it prominently.
                         State net CVD, block net vol, and intraday CVD separately.
                         Assess strength of support/resistance wall from block vol.
4. EXECUTION PLAN      — Option A (stock trade) and/or Option B (credit spread)
                         with ALL required fields including Time Stop at 21 DTE
5. RISK ASSESSMENT     — near_earnings (IV Crush exception?), is_etf,
                         OpEx flags (is_current_week_opex, is_quad_witching_near),
                         DP data quality
6. CONVICTION SCORE    — X/10 — one-line justification referencing the whale wall
"""

# Instruction appended to the user prompt when Polish output is requested.
# Defined locally (not imported) to maintain full isolation from dark_pool_ai_service.py.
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
    Formats a single enriched confluence payload into the user-turn prompt.

    The full payload JSON is embedded verbatim — it is already lean (40 keys,
    ~800 chars) so no pre-filtering is needed, unlike the raw-log approach
    used by dark_pool_ai_service.py.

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

    # Build OpEx alert line for the prompt header
    opex = payload.get("opex_context") or {}
    days_monthly = opex.get("days_to_monthly_opex")
    days_weekly = opex.get("days_to_weekly_opex")
    is_quarterly = opex.get("is_quarterly_opex", False)
    monthly_opex_date = opex.get("next_monthly_opex_date", "unknown")

    opex_flags: list[str] = []
    if days_monthly is not None:
        if days_monthly <= 2:
            opex_flags.append(f"⚠ OPEX IMMINENT ({days_monthly}d to monthly {monthly_opex_date})")
        elif days_monthly <= 5:
            opex_flags.append(f"⚠ OpEx week ({days_monthly}d to monthly {monthly_opex_date})")
        else:
            opex_flags.append(f"Monthly OpEx in {days_monthly}d ({monthly_opex_date})")
    if days_weekly is not None and days_weekly != days_monthly:
        opex_flags.append(f"Weekly OpEx in {days_weekly}d")
    if is_quarterly:
        opex_flags.append("QUAD WITCHING")

    opex_line = "  |  ".join(opex_flags) if opex_flags else "OpEx: N/A"

    header = (
        f"## Swing Setup Analysis Request\n"
        f"**Ticker:** {ticker}  |  "
        f"**{option_type} ${strike}**  |  "
        f"**{dte} DTE**  |  "
        f"**Confluence: {confluence}**\n"
        f"**OpEx context:** {opex_line}\n\n"
        "Analyse the following payload according to your Rules of Engagement "
        "and provide a full structured analysis:\n\n"
    )

    payload_block = f"```json\n{json.dumps(payload, indent=2, default=str)}\n```\n"

    prompt = header + payload_block
    if locale == "pl":
        prompt += _TRANSLATE_SUFFIX
    return prompt


def _build_batch_prompt(
    enriched_setups: list[dict[str, Any]],
    locale: str = "en",
) -> str:
    """
    Builds the Gemini user-turn prompt for the market-overview batch analysis.

    Compresses each setup to key signal fields only (via ``_compress_setup``),
    prepends an OpEx calendar banner, and asks the model for a market-wide read
    with top-3-to-5 highest-conviction setups and red-flag detection.

    Args:
        enriched_setups (list[dict[str, Any]]): Full list from
            ``oi_confluence_service.enrich_with_dp_context()``. Must be non-empty.
        locale (str): Response language — ``"en"`` (default) or ``"pl"`` (Polish).

    Returns:
        str: Formatted user-turn prompt string ready for the Gemini API.
    """
    compressed = [_compress_setup(s) for s in enriched_setups]
    scan_date = enriched_setups[0].get("scan_date", "unknown")
    total = len(enriched_setups)

    opex = enriched_setups[0].get("opex_context") or {}
    days_monthly = opex.get("days_to_monthly_opex")
    monthly_opex_date = opex.get("next_monthly_opex_date", "unknown")
    is_quarterly = opex.get("is_quarterly_opex", False)
    is_opex_week = opex.get("is_opex_week", False)

    opex_banner_parts: list[str] = []
    if days_monthly is not None:
        if days_monthly <= 2:
            opex_banner_parts.append(
                f"⚠ **OPEX IMMINENT** — monthly expiration on {monthly_opex_date} "
                f"is only {days_monthly} day(s) away."
            )
        elif is_opex_week:
            opex_banner_parts.append(
                f"⚠ **OpEx week** — monthly expiration on {monthly_opex_date} "
                f"({days_monthly}d away)."
            )
        else:
            opex_banner_parts.append(
                f"Next monthly OpEx: {monthly_opex_date} ({days_monthly}d away)."
            )
    if is_quarterly:
        qnote = opex.get("quarterly_note") or "Quad Witching month."
        opex_banner_parts.append(f"🔔 **QUAD WITCHING**: {qnote}")

    opex_banner = (
        "\n**⏰ OpEx Calendar Context:**\n" + "\n".join(f"  {p}" for p in opex_banner_parts) + "\n"
        if opex_banner_parts
        else ""
    )

    prompt = (
        f"## Market Scan Overview — {scan_date} ({total} qualified setups)\n"
        f"{opex_banner}\n"
        "Below is the full list of OI anomaly setups detected today, each enriched "
        "with Dark Pool context. Review the complete list and:\n"
        "1. Identify the **3–5 highest-conviction setups** (CONVERGENT, high premium, "
        "strong dp_computed_net_cvd) and briefly explain why each stands out.\n"
        "2. Provide a **macro read**: what does the collective options flow across all "
        "tickers imply about today's institutional sentiment? "
        "(Risk-on / Risk-off? Sector rotation? Broad hedging?)\n"
        "3. Flag any **red flags** across the batch (clusters of near_earnings setups, "
        "unusually high concentration in a single sector, ETF macro hedging patterns, "
        "and OpEx-driven roll activity if applicable).\n\n"
        f"```json\n{json.dumps(compressed, indent=2, default=str)}\n```\n"
    )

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
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY not set. Add it to .env to enable OI swing AI analysis."
        )

    model_name = os.getenv("CLAUDE_MODEL", _DEFAULT_MODEL)

    try:
        client = anthropic.AsyncAnthropic(api_key=api_key, timeout=_STREAM_TIMEOUT_SECONDS)
        prompt = _build_swing_prompt(payload, locale=locale)

        async with client.messages.stream(
            model=model_name,
            max_tokens=_MAX_OUTPUT_TOKENS,
            temperature=_TEMPERATURE,
            system=[
                {
                    "type": "text",
                    "text": _SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": prompt}],
        ) as stream:
            async for text in stream.text_stream:
                yield text

    except RuntimeError:
        raise
    except anthropic.APITimeoutError:
        raise RuntimeError(
            "AI model did not respond within 5 minutes. "
            "This is likely a temporary overload — please try again in a few moments."
        ) from None
    except Exception as exc:
        raise RuntimeError(f"Claude OI swing API call failed: {exc}") from exc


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

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY not set. Add it to .env to enable OI swing AI analysis."
        )

    model_name = os.getenv("CLAUDE_MODEL", _DEFAULT_MODEL)
    prompt = _build_batch_prompt(enriched_setups, locale=locale)

    try:
        client = anthropic.AsyncAnthropic(api_key=api_key, timeout=_STREAM_TIMEOUT_SECONDS)

        async with client.messages.stream(
            model=model_name,
            max_tokens=_MAX_OUTPUT_TOKENS_BATCH,
            temperature=_TEMPERATURE,
            system=[
                {
                    "type": "text",
                    "text": _SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": prompt}],
        ) as stream:
            async for text in stream.text_stream:
                yield text

    except RuntimeError:
        raise
    except anthropic.APITimeoutError:
        raise RuntimeError(
            "AI model did not respond within 5 minutes. "
            "This is likely a temporary overload — please try again in a few moments."
        ) from None
    except Exception as exc:
        raise RuntimeError(f"Claude OI batch API call failed: {exc}") from exc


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
    opex = setup.get("opex_context") or {}
    return {
        "ticker": setup.get("underlying_symbol"),
        "current_spot_price": setup.get("current_spot_price"),
        "option_type": setup.get("option_type"),
        "strike": setup.get("strike"),
        "dte": setup.get("dte"),
        "spike_tier": setup.get("spike_tier"),
        "directional_bias": setup.get("directional_bias"),
        "ask_ratio": setup.get("ask_ratio"),
        "prev_total_premium": setup.get("prev_total_premium"),
        "near_earnings": setup.get("near_earnings"),
        "is_etf": setup.get("is_etf"),
        "confluence_status": dp.get("confluence_status"),
        "dp_bias_label": dp.get("dp_bias_label"),
        "dp_computed_net_cvd": dp.get("dp_computed_net_cvd"),
        "dp_whale_trades": dp.get("dp_whale_trades"),
        "days_to_monthly_opex": opex.get("days_to_monthly_opex"),
        "is_current_week_opex": opex.get("is_current_week_opex"),
        "is_quad_witching_near": opex.get("is_quad_witching_near"),
        "is_quarterly_opex": opex.get("is_quarterly_opex"),
    }


# ---------------------------------------------------------------------------
# Ticker Search helpers — fully isolated from single-setup and batch paths.
# Used by POST /api/v1/swing/search/analyze.
# ---------------------------------------------------------------------------


def _compress_setup_for_search(setup: dict[str, Any]) -> dict[str, Any]:
    """
    Compresses a single setup dict for the ticker-search prompt.

    Retains all OI-chain fields needed to reconstruct the full picture across
    multiple strikes/expirations for one ticker.  Dark Pool context is NOT
    included per-setup because it is aggregated at the ticker level and sent
    once in the outer payload node — avoiding redundant token usage.

    Args:
        setup (dict[str, Any]): Enriched setup dict from the ticker search
            pipeline (``scan_ticker_all()`` → ``enrich_with_dp_context()``).

    Returns:
        dict[str, Any]: Compressed dict with the key OI-chain fields only.
    """
    return {
        "option_type": setup.get("option_type"),
        "strike": setup.get("strike"),
        "dte": setup.get("dte"),
        "expiration_date": setup.get("expiration_date"),
        "curr_oi": setup.get("curr_oi"),
        "oi_diff_plain": setup.get("oi_diff_plain"),
        "spike_tier": setup.get("spike_tier"),
        "directional_bias": setup.get("directional_bias"),
        "ask_ratio": setup.get("ask_ratio"),
        "prev_total_premium": setup.get("prev_total_premium"),
        "near_earnings": setup.get("near_earnings"),
        # avg_price in lake output, avg_fill_price in setup_to_json — handle both
        "avg_fill_price": setup.get("avg_price") or setup.get("avg_fill_price"),
    }


def _build_ticker_search_prompt(
    ticker: str,
    setups: list[dict[str, Any]],
    dp_context: dict[str, Any],
    current_spot_price: float | None,
    scan_date: str,
    opex_context: dict[str, Any] | None = None,
    locale: str = "en",
) -> str:
    """
    Builds the Gemini user-turn prompt for a comprehensive single-ticker OI analysis.

    Sends the full DTE 30–45 options chain for a ticker (NOT just qualified spikes)
    together with the aggregated Dark Pool context, asking Gemini to evaluate the
    complete institutional positioning picture and identify the best premium-selling
    setup across all available strikes.

    This prompt is structurally distinct from both _build_swing_prompt (single
    qualified setup deep-dive) and the batch-summary prompt (market overview).
    It is the "full-ticker holistic analysis" variant used by the Ticker Search
    feature.

    Args:
        ticker (str): Stock ticker symbol (e.g. "NVDA").
        setups (list[dict[str, Any]]): All DTE 30–45 contracts for this ticker,
            from oi_swing_scanner.scan_ticker_all() enriched with DP context.
        dp_context (dict[str, Any]): Aggregated DP context for this ticker
            (shared across all contracts, extracted at ticker level).
        current_spot_price (float | None): Latest market price from yfinance.
        scan_date (str): ISO scan date YYYY-MM-DD.
        opex_context (dict[str, Any] | None): OpEx calendar flags for the scan date.
        locale (str): Response language — ``"en"`` (default) or ``"pl"``.

    Returns:
        str: Formatted user-turn prompt string ready for the Gemini API.
    """
    spot_str = f"${current_spot_price:.2f}" if current_spot_price else "unknown"

    # Build OpEx line (mirrors _build_swing_prompt logic)
    opex = opex_context or {}
    days_monthly = opex.get("days_to_monthly_opex")
    monthly_opex_date = opex.get("next_monthly_opex_date", "unknown")
    is_quarterly = opex.get("is_quarterly_opex", False)
    is_opex_week = opex.get("is_opex_week", False)
    opex_flags: list[str] = []
    if days_monthly is not None:
        if days_monthly <= 2:
            opex_flags.append(f"⚠ OPEX IMMINENT ({days_monthly}d to monthly {monthly_opex_date})")
        elif is_opex_week:
            opex_flags.append(f"⚠ OpEx week ({days_monthly}d to monthly {monthly_opex_date})")
        else:
            opex_flags.append(f"Monthly OpEx in {days_monthly}d ({monthly_opex_date})")
    if is_quarterly:
        opex_flags.append("QUAD WITCHING")
    opex_line = "  |  ".join(opex_flags) if opex_flags else "OpEx: N/A"

    dp_bias = (dp_context or {}).get("dp_bias_label", "UNKNOWN")

    header = (
        f"## Ticker Deep-Dive: {ticker} — Full DTE 30–45 OI Chain Analysis\n"
        f"**Spot Price:** {spot_str}  |  "
        f"**Scan Date:** {scan_date}  |  "
        f"**DP Bias (10-session):** {dp_bias}  |  "
        f"**OpEx:** {opex_line}\n\n"
        f"Analyse the COMPLETE DTE 30–45 options chain for **{ticker}** as a single "
        f"cohesive institutional positioning picture. "
        f"Identify where the whale walls are across all strikes, evaluate the 10-session "
        f"Dark Pool context, and recommend the highest-conviction premium-selling setup.\n\n"
    )

    if not setups:
        analysis_task = (
            "**Note:** No DTE 30–45 contracts were detected for this ticker in "
            "today's OI chain report. Provide a Dark Pool flow analysis only, "
            "based on the dp_context below. Comment on whether the DP signal alone "
            "is strong enough to support a directional play, and what levels to watch.\n\n"
        )
        payload: dict[str, Any] = {
            "ticker": ticker,
            "current_spot_price": current_spot_price,
            "scan_date": scan_date,
            "oi_contracts_in_30_45_dte_window": 0,
            "dp_context": dp_context,
            "opex_context": opex_context,
        }
    else:
        analysis_task = (
            "Analyse ALL contracts below and provide:\n"
            "1. **OI Structure Map** — Where are the largest open interest positions "
            "(calls vs puts across all strikes)? Identify the institutional support/resistance walls.\n"
            "2. **Directional Thesis** — What does the combined OI chain + DP context reveal "
            "about institutional intent for this ticker?\n"
            "3. **Best Premium-Selling Setup** — Identify the 1–2 highest-conviction "
            "credit spread opportunities (follow OPTION B from your Rules of Engagement). "
            "Base ALL strikes on the current_spot_price provided.\n"
            "4. **Risk Assessment** — near_earnings, ETF/Index flags, OpEx timing.\n"
            "5. **CONVICTION SCORE** — Rate the overall ticker setup 1–10.\n\n"
        )
        compressed = [_compress_setup_for_search(s) for s in setups]
        payload = {
            "ticker": ticker,
            "current_spot_price": current_spot_price,
            "scan_date": scan_date,
            "oi_contracts_in_30_45_dte_window": len(setups),
            "oi_chain": compressed,
            "dp_context": dp_context,
            "opex_context": opex_context,
        }

    payload_block = f"```json\n{json.dumps(payload, indent=2, default=str)}\n```\n"
    prompt = header + analysis_task + payload_block

    if locale == "pl":
        prompt += _TRANSLATE_SUFFIX
    return prompt


async def stream_ticker_search_analysis(
    ticker: str,
    setups: list[dict[str, Any]],
    dp_context: dict[str, Any],
    current_spot_price: float | None,
    scan_date: str,
    opex_context: dict[str, Any] | None = None,
    locale: str = "en",
) -> AsyncGenerator[str, None]:
    """
    Streams a comprehensive Gemini analysis for a single ticker's full OI picture.

    Unlike ``stream_swing_interpretation()`` (single qualified setup deep-dive),
    this function receives ALL DTE 30–45 contracts for a ticker and asks Gemini to
    evaluate the complete institutional positioning picture holistically — useful
    when the user wants to understand a stock's full options chain, not just
    one confirmed anomaly spike.

    Used by the Ticker Search feature (``POST /api/v1/swing/search/analyze``).
    Fully isolated from the single-setup and batch-summary paths — separate
    prompt builder, separate entry point, zero cross-calls to other streaming
    functions in this module.

    Args:
        ticker (str): Stock ticker symbol.
        setups (list[dict[str, Any]]): All DTE 30–45 contracts from
            ``scan_ticker_all()``, enriched with DP context.  May be empty
            if no contracts exist for this ticker in today's report —
            in that case a DP-only analysis is performed.
        dp_context (dict[str, Any]): Aggregated DP context (ticker level).
        current_spot_price (float | None): Latest market price.
        scan_date (str): ISO scan date YYYY-MM-DD.
        opex_context (dict[str, Any] | None): OpEx calendar flags.
        locale (str): Response language — ``"en"`` (default) or ``"pl"``.

    Yields:
        str: Incremental text chunks from the Gemini response stream.

    Raises:
        RuntimeError: On missing API key or model/network errors.
    """
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY not set. Add it to .env to enable ticker search AI analysis."
        )

    model_name = os.getenv("CLAUDE_MODEL", _DEFAULT_MODEL)

    try:
        client = anthropic.AsyncAnthropic(api_key=api_key, timeout=_STREAM_TIMEOUT_SECONDS)
        prompt = _build_ticker_search_prompt(
            ticker=ticker,
            setups=setups,
            dp_context=dp_context,
            current_spot_price=current_spot_price,
            scan_date=scan_date,
            opex_context=opex_context,
            locale=locale,
        )

        async with client.messages.stream(
            model=model_name,
            max_tokens=_MAX_OUTPUT_TOKENS,
            temperature=_TEMPERATURE,
            system=[
                {
                    "type": "text",
                    "text": _SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": prompt}],
        ) as stream:
            async for text in stream.text_stream:
                yield text

    except RuntimeError:
        raise
    except anthropic.APITimeoutError:
        raise RuntimeError(
            "AI model did not respond within 5 minutes. "
            "This is likely a temporary overload — please try again in a few moments."
        ) from None
    except Exception as exc:
        raise RuntimeError(f"Claude ticker search API call failed: {exc}") from exc
