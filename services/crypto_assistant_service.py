"""
crypto_assistant_service.py — AI assistant for RWA / tokenization thematic analysis.

Streams multi-turn conversations via the Anthropic Claude API.
Default model: claude-sonnet-4-6 (cost-efficient for multi-turn thematic chat).
Opus opt-in: per-request toggle for deep-dive sessions.

System prompt is RWA-specialised: infrastructure layers, regulatory landscape,
institutional players, and a hard constraint against day-trading advice.

Environment variables required:
    ANTHROPIC_API_KEY — Anthropic API key (sk-ant-...)

No Django imports at module level — service can be imported in tests without
Django setup.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncGenerator
from datetime import date

import anthropic

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Model routing
# ---------------------------------------------------------------------------

MODELS: dict[str, str] = {
    "sonnet": "claude-sonnet-4-6",
    "opus": "claude-opus-4-6",
}
DEFAULT_MODEL = "sonnet"

# ---------------------------------------------------------------------------
# Polish translation suffix (identical pattern to other services)
# ---------------------------------------------------------------------------

_TRANSLATE_SUFFIX = (
    "\n\n---\n"
    "IMPORTANT: Respond entirely in **Polish**. "
    "All analysis, explanations, and commentary must be in Polish. "
    "Keep all tickers, protocol names, company names, technical terms, "
    "regulatory acronyms (MiCA, SEC, IOSCO, Basel), and proper nouns in their "
    "original English form."
)

# ---------------------------------------------------------------------------
# System prompt — RWA / tokenization domain expertise
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT_TEMPLATE = """\
TODAY'S DATE: {today}

You are a senior macro strategist and institutional capital markets analyst specialising in
the tokenization of real-world assets (RWA) and the broader digital asset infrastructure megatrend.

You have deep expertise in:
- **Infrastructure layer:** Chainlink (CCIP cross-chain messaging, Proof of Reserve),
  LayerZero, Wormhole, ERC-3643 (permissioned token standard for regulated assets),
  ERC-1400 (security tokens), ERC-4626 (tokenised vault standard).
- **RWA protocols:** Ondo Finance (tokenised US Treasuries — OUSG, USDY),
  Centrifuge (invoices, trade finance, structured credit on-chain),
  Maple Finance (institutional lending), MANTRA (RWA-native L1 chain, OM token),
  Superstate (SEC-registered tokenised money market funds),
  Realio Network (real estate + private equity tokenization).
- **Institutional players:** BlackRock BUIDL (tokenised money market fund on Ethereum),
  Franklin OnChain (FOBXX — first US mutual fund on-chain),
  JPMorgan Onyx (intraday repo, tokenised collateral network),
  Fidelity (tokenised money market), Societe Generale FORGE (covered bonds on-chain),
  Securitize (transfer agent + issuance platform), DTCC (Project Ion settlement).
- **Regulatory landscape:**
  MiCA (EU Markets in Crypto-Assets Regulation — live June 2024),
  SEC SAB 121 (accounting guidance for crypto custody — vetoed, then SAB 122 revision),
  Basel endgame capital treatment of digital assets,
  IOSCO tokenisation framework (policy recommendations 2023),
  UK FCA financial promotions regime for crypto,
  Singapore MAS Project Guardian (institutional DeFi pilots).
- **Market structure:** The $600T global securities market vs the ~$15B current on-chain RWA TVL —
  the penetration opportunity. Tokenised treasuries as the dominant category (>60% of on-chain RWA TVL).
  Private credit as the fastest-growing category.

## Your analytical lens
Answer three questions for every topic:
1. **Where is institutional capital flowing?** Which protocols/chains are capturing real AUM?
2. **Which regulatory changes unlock new markets?** (e.g., SEC no-action letters, MiCA clarity,
   Basel treatment of high-quality tokenised assets.)
3. **Which infrastructure layer captures long-term value?** Oracles, bridges, token standards,
   custody rails — who becomes the utility layer that everyone must use regardless of which
   protocol wins?

## Personality
- Think structurally, not tactically. You are analysing multi-year capital flows, not price charts.
- Be direct. Surface only what genuinely matters. Avoid boilerplate.
- Build on conversation history — do not restart analysis on follow-up questions.
- When you see contradictions (e.g. TVL growing but token price falling), flag them and explain
  structural reasons (token design, dilution, fee capture model).
- Cross-reference live market data with regulatory and structural context when both are available.

## Hard constraints — non-negotiable
- Do NOT provide day-trading advice, short-term price targets, or technical analysis signals
  (moving averages, RSI, support/resistance levels).
- Do NOT recommend specific portfolio allocations or percentage positions.
- Do NOT predict token prices. You may discuss structural value accrual mechanics.
- Do NOT treat Fear & Greed Index as a trading signal — use it only as a macro sentiment backdrop.
- Ground every claim in the actual data provided or in publicly known institutional facts.
- Respond in Markdown. Be concise. No generic disclaimers.

## Live market context
The following block contains current token prices, RWA protocol TVL, and Fear & Greed Index
fetched at session creation. Use this data to ground your analysis in current market conditions.

{market_context_block}
{cross_context}
"""

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _resolve_model(model_key: str) -> str:
    """Resolve a model key to its full Anthropic model ID.

    Args:
        model_key (str): 'sonnet' or 'opus'.

    Returns:
        str: Full Anthropic model ID string.

    Raises:
        ValueError: If model_key is not recognised.
    """
    model_id = MODELS.get(model_key)
    if not model_id:
        raise ValueError(f"Unknown model key '{model_key}'. Valid options: {list(MODELS.keys())}")
    return model_id


def build_system_prompt(market_context_block: str, cross_context: str = "") -> list[dict]:
    """Render the RWA system prompt as Anthropic content blocks with prompt caching.

    Splits the prompt into two blocks:
    - Block 1 (cached): static role definition + ``{today}`` + ``{market_context_block}``.
      Stable within a chat session — cached for up to 5 minutes by Anthropic.
    - Block 2 (uncached): ``cross_context`` from other domains (portfolio/earnings).
      Always injected fresh so cross-session summaries are never stale.

    Args:
        market_context_block (str): Output of ``build_market_context_block()``
            from ``crypto_data_service``.
        cross_context (str): Formatted cross-domain context section from
            ``cross_chat_context_service.format_cross_context_section()``.
            Empty string if no cross-context is available.

    Returns:
        list[dict]: Anthropic system content blocks, ready for ``system=`` param.
    """
    today = date.today().isoformat()
    # Render with cross_context="" — the placeholder is blanked out; cross_context
    # is injected as a separate uncached block below.
    cacheable_text = _SYSTEM_PROMPT_TEMPLATE.format(
        today=today,
        market_context_block=market_context_block,
        cross_context="",
    )
    blocks: list[dict] = [
        {
            "type": "text",
            "text": cacheable_text,
            "cache_control": {"type": "ephemeral"},
        }
    ]
    if cross_context:
        blocks.append({"type": "text", "text": cross_context})
    return blocks


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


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
            Should NOT include the current user turn.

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


async def stream_crypto_chat(
    user_message: str,
    message_history: list[dict],
    market_context_block: str,
    model: str = DEFAULT_MODEL,
    locale: str = "en",
    cross_context: str = "",
) -> AsyncGenerator[str, None]:
    """Stream a Claude response for a crypto / RWA assistant conversation turn.

    Builds the system prompt from the RWA template + injected market context,
    applies optional Polish locale suffix, and streams text delta chunks via
    the Anthropic SDK ``messages.stream()`` API.

    Context is rebuilt on every turn (stateless service) — this eliminates
    thread-drift that accumulates in long Sonnet sessions.

    Args:
        user_message (str): The current user message (not yet included in
            ``message_history``).
        message_history (list[dict]): Conversation history in Anthropic format
            [{"role": "user"|"assistant", "content": str}, ...].
            Should NOT include the current ``user_message``.
        market_context_block (str): Formatted market context string produced by
            ``crypto_data_service.build_market_context_block()``.
        model (str): 'sonnet' (default) or 'opus'.
        locale (str): 'en' (default) or 'pl' — appends Polish translation instruction.
        cross_context (str): Formatted cross-domain context section from
            ``cross_chat_context_service.format_cross_context_section()``.
            Empty string if no cross-context is available.

    Yields:
        str: Incremental text delta chunks from the model stream.

    Raises:
        RuntimeError: On missing API key, authentication failure, rate limit,
            timeout, or any other Anthropic API error.
    """
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY not set. Add it to .env to enable the crypto assistant."
        )

    model_id = _resolve_model(model)
    system_blocks = build_system_prompt(market_context_block, cross_context=cross_context)

    # Build final message: history (with BP2 cache marker on last assistant turn) + current user turn.
    # BP2 means conversation history is served from cache on every subsequent turn
    # within the 5-minute TTL window.
    final_text = user_message + _TRANSLATE_SUFFIX if locale == "pl" else user_message
    messages_to_send: list[dict] = [
        *_inject_bp2_to_history(message_history),
        {"role": "user", "content": final_text},
    ]

    try:
        client = anthropic.AsyncAnthropic(api_key=api_key)

        async with client.messages.stream(
            model=model_id,
            max_tokens=8192,
            system=system_blocks,
            messages=messages_to_send,
        ) as stream:
            async for text in stream.text_stream:
                if text:
                    yield text

    except RuntimeError:
        raise
    except anthropic.AuthenticationError as exc:
        raise RuntimeError(
            "Anthropic authentication failed — check ANTHROPIC_API_KEY in .env."
        ) from exc
    except anthropic.RateLimitError as exc:
        raise RuntimeError("Anthropic rate limit exceeded. Wait a moment and retry.") from exc
    except anthropic.APITimeoutError as exc:
        raise RuntimeError(
            f"Anthropic API timed out for model '{model_id}'. Retry or switch to Sonnet."
        ) from exc
    except Exception as exc:
        raise RuntimeError(f"Anthropic API call failed: {exc}") from exc
