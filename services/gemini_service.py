"""
gemini_service.py — Async streaming client for Gemini 3.1 Pro (AI interpretation).

Filters raw terminal logs to extract only signal-rich lines (block trades,
anomalies, regime changes) before sending to the model, minimising token cost.

Environment variables required:
    GEMINI_API_KEY — Google AI Studio API key
    GEMINI_MODEL   — Optional override, defaults to gemini-2.5-pro
"""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import AsyncGenerator
from datetime import date

from google import genai
from google.genai import types as genai_types

from opex_calendar import get_opex_context

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DEFAULT_MODEL = "models/gemini-3.1-pro-preview"

# Hard timeout for the Gemini streaming call (seconds).
# Prevents indefinite hangs when a preview model stops responding.
_STREAM_TIMEOUT_SECONDS = 180

_SYSTEM_PROMPT = (
    "You are a senior institutional equity analyst specialising in US dark pool flow "
    "and large-player positioning. You have deep expertise in interpreting off-exchange "
    "volume, CVD mechanics, and block trade dynamics on NYSE and NASDAQ.\n\n"
    "You will receive output from a proprietary dark pool CVD engine. "
    "Analyse it and deliver your best independent assessment for a sophisticated investor. "
    "Think freely — do not follow a template, do not produce boilerplate. "
    "Surface only what genuinely matters in this specific dataset.\n\n"
    "## Data legend\n"
    "The following fields appear in the JSON summary and session tables:\n"
    "- `regime` — algorithmically assigned flow regime: "
    "`SWING ACCUMULATION`, `SWING DISTRIBUTION`, or `NEUTRAL / NOISE`.\n"
    "- `regime_streak_sessions` — consecutive sessions the current regime has held.\n"
    "- `cvd_block_20d` — 20-session net block CVD derived from VWAP-crossing prints "
    "(the primary directional signal).\n"
    "- `cvd_intraday_20d` — 20-session aggressive intraday CVD from prints >= $150k.\n"
    "- `block_bias` — directional bias of block prints: ACCUMULATION or DISTRIBUTION.\n"
    "- `passive_vol_20d` — volume executed at the midpoint (no price impact); "
    "proxy for stealth absorption.\n"
    "- `whale_trades_20d` — count of individual dark pool prints >= $5M.\n"
    "- `avg_dp_dominance_20d_pct` — dark pool share of total volume, 20-session average.\n"
    "- `dp_dominance_5d_pct` — same metric, last 5 sessions only.\n"
    "- `dynamic_noise_floor_usd` — minimum block size the engine considers a real signal; "
    "sessions below this floor are noise.\n"
    "- `price_change_20d_pct` — underlying price move over the same 20-session window.\n"
    "- `history_snapshot` — raw per-session table: date, dp_vol_raw, cvd_block, "
    "net_cvd, whale count, block bias %. Use this to assess trend evolution over time.\n\n"
    "## Hard rules\n"
    "- No generic risk disclaimers.\n"
    "- Ground every claim in the actual numbers provided.\n"
    "- Respond in Markdown, concisely."
)

# Instruction appended to the user prompt when Polish translation is requested.
_TRANSLATE_SUFFIX = (
    "\n\n---\n"
    "IMPORTANT: Provide your full response in **Polish** (język polski). "
    "All analysis, labels, and conclusions must be written in Polish."
)

# Injected into the prompt only when today falls within an OpEx week.
_OPEX_WEEK_BLOCK = (
    "\n\n---\n"
    "[OPEX WEEK CONTEXT]\n"
    "The data being analysed was recorded during options expiration week. "
    "Institutions routinely roll expiring contracts this week, which inflates "
    "raw volume figures without implying fresh directional intent.\n"
    "Apply healthy scepticism: using the Block CVD vs Intraday CVD divergence "
    "and the passive-trade ratio, assess objectively to what extent the observed "
    "flow profile resembles technical portfolio rebalancing versus concealed "
    "directional accumulation or distribution."
)

# Patterns that indicate a signal-rich log line worth sending to the model.
# Order matters — more specific patterns first.
_SIGNAL_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"BLOCK\s*TRADE", re.IGNORECASE),
    re.compile(r"ANOMAL", re.IGNORECASE),
    re.compile(r"REGIME", re.IGNORECASE),
    re.compile(r"ACCUMULAT", re.IGNORECASE),
    re.compile(r"DISTRIBUT", re.IGNORECASE),
    re.compile(r"VWAP", re.IGNORECASE),
    re.compile(r"DOM(?:INANC)?E", re.IGNORECASE),
    re.compile(r"DARK\s*POOL", re.IGNORECASE),
    re.compile(r"INSTITUTIONAL", re.IGNORECASE),
    re.compile(r"WHALE", re.IGNORECASE),
    re.compile(r"SIGNAL", re.IGNORECASE),
    re.compile(r"ALERT", re.IGNORECASE),
    re.compile(r"PREMIUM", re.IGNORECASE),
    re.compile(r"STEALTH", re.IGNORECASE),
    re.compile(r"SWING\s*BOTTOM", re.IGNORECASE),
    re.compile(r"TOP\s*PROXIMITY", re.IGNORECASE),
    # Numeric lines with large volume/dollar figures (≥ 5 digits)
    re.compile(r"\b\d{5,}\b"),
    # Emoji-prefixed summary lines (📊 🔴 🟢 🏁 etc.)
    re.compile(r"^[\s]*[📊🔴🟢🟡🏁🐋💰📈📉⚠️✅❌🔥⚡]"),
    re.compile(r"[\u2714\u2718\u26A0]"),  # ✔ ✘ ⚠
]


def _filter_signal_lines(logs: list[str]) -> list[str]:
    """
    Extracts signal-rich lines from raw terminal output.

    Keeps only lines that contain block trade data, regime signals,
    anomalies, or significant numeric values. Discards pure progress
    bars, separator lines, and verbose library output to minimise tokens.

    Args:
        logs (list[str]): Raw terminal log lines from whale_pool_feed.py.

    Returns:
        list[str]: Filtered list of lines containing actionable signals.
    """
    signal_lines: list[str] = []
    for line in logs:
        stripped = line.strip()
        # Skip blank lines and pure separator/progress lines
        if not stripped or set(stripped) <= set("─━─—=- \t"):
            continue
        # Skip tqdm-style progress bars (e.g. " 45%|████ | 45/100" or "[=====>  ]")
        if re.match(r"^\s*\d+%\|", stripped) or re.match(r"^\s*\[=+>?[-\s]*]", stripped):
            continue
        # Keep line if any signal pattern matches
        for pattern in _SIGNAL_PATTERNS:
            if pattern.search(stripped):
                signal_lines.append(line)
                break
    return signal_lines


def _build_prompt(
    ticker: str,
    summary_json: str,
    signal_lines: list[str],
    locale: str = "en",
    is_opex_week: bool = False,
    history_snapshot: str | None = None,
) -> str:
    """
    Constructs the user-turn prompt for Gemini.

    Args:
        ticker (str): Stock ticker symbol.
        summary_json (str): Full JSON summary from whale_pool_feed analysis.
        signal_lines (list[str]): Pre-filtered signal-rich log lines.
        locale (str): Response language — 'en' (default) or 'pl' (Polish).
                      When 'pl', appends a translation instruction to the prompt.
        is_opex_week (bool): When True, injects an OpEx week context block
                      instructing the model to apply scepticism to raw volume
                      and check for Block CVD vs Intraday CVD divergence.
        history_snapshot (str | None): Optional plain-text statistical summary of
                      the last ~20 trading sessions (e.g. dominance trend, CVD
                      direction, passive-trade ratio evolution). Always injected
                      verbatim — never filtered — so the model can detect gradual
                      regime changes even when no single session triggered an alert.

    Returns:
        str: Formatted prompt string.
    """
    logs_section = "\n".join(signal_lines) if signal_lines else "(no signal lines detected)"

    # --- historical snapshot (always present, never filtered) ---
    snapshot_section = ""
    if history_snapshot and history_snapshot.strip():
        snapshot_section = (
            f"\n### Last-20-session statistical snapshot (unfiltered):\n"
            f"```\n{history_snapshot.strip()}\n```\n"
            f"\n> Use this snapshot to detect gradual trend shifts "
            f"(e.g. declining dominance, CVD drift) that may be invisible "
            f"in individual session signals.\n"
        )

    prompt = (
        f"## Ticker: {ticker.upper()}\n\n"
        f"### Summary JSON (full metrics):\n```json\n{summary_json}\n```\n"
        f"{snapshot_section}\n"
        f"### Key terminal lines (filtered signals only):\n"
        f"```\n{logs_section}\n```\n\n"
        "Analyse the data above and provide a concise interpretation for the investor."
    )
    if is_opex_week:
        prompt += _OPEX_WEEK_BLOCK
    if locale == "pl":
        prompt += _TRANSLATE_SUFFIX
    return prompt


async def stream_ai_interpretation(
    ticker: str,
    summary_json: str,
    raw_logs: list[str],
    locale: str = "en",
    history_snapshot: str | None = None,
) -> AsyncGenerator[str, None]:
    """
    Streams Gemini AI interpretation of whale_pool_feed analysis results.

    Filters raw logs to signal-rich lines before sending, keeping token
    usage minimal. Streams response tokens as they arrive from the model.

    Automatically detects whether today falls within options expiration week
    and injects an OpEx context block into the prompt when true, instructing
    the model to apply scepticism to raw volume and examine CVD divergences.

    Args:
        ticker (str): Stock ticker symbol being analysed.
        summary_json (str): Full JSON summary blob from analysis.
        raw_logs (list[str]): Complete terminal output lines (will be filtered).
        locale (str): Response language — 'en' (default) or 'pl' for Polish.
                      When 'pl', the model is instructed to reply in Polish.
        history_snapshot (str | None): Optional plain-text statistical summary of
                      the last ~20 trading sessions. Injected verbatim into the
                      prompt, bypassing signal filtering, so the model can detect
                      gradual trends (e.g. dominance dropping 18% → 11%) that
                      would otherwise be invisible in per-session alert lines.

    Yields:
        str: Incremental text chunks from Gemini response stream.

    Raises:
        RuntimeError: On missing API key, model errors, or network failures.
    """
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set. Add it to .env to enable AI analysis.")

    model_name = os.getenv("GEMINI_MODEL", _DEFAULT_MODEL)

    # Determine OpEx week status from today's date — no frontend involvement needed.
    today_iso = date.today().isoformat()
    opex_ctx = get_opex_context(today_iso)
    is_opex_week: bool = opex_ctx["is_current_week_opex"]

    try:
        client = genai.Client(api_key=api_key)

        signal_lines = _filter_signal_lines(raw_logs)
        prompt = _build_prompt(
            ticker,
            summary_json,
            signal_lines,
            locale=locale,
            is_opex_week=is_opex_week,
            history_snapshot=history_snapshot,
        )

        config = genai_types.GenerateContentConfig(
            system_instruction=_SYSTEM_PROMPT,
            temperature=0.4,
            max_output_tokens=8192,
        )

        async with asyncio.timeout(_STREAM_TIMEOUT_SECONDS):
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
    except TimeoutError:
        raise RuntimeError(
            f"Gemini model '{model_name}' timed out after {_STREAM_TIMEOUT_SECONDS}s "
            "without responding. Try a different model or retry later."
        ) from None
    except Exception as exc:
        raise RuntimeError(f"Gemini API call failed: {exc}") from exc
