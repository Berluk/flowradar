"""
dark_pool_ai_service.py — Async streaming client for Claude (dark pool AI interpretation).

Filters raw terminal logs to extract only signal-rich lines (block trades,
anomalies, regime changes) before sending to the model, minimising token cost.

Environment variables required:
    ANTHROPIC_API_KEY — Anthropic API key (sk-ant-...)
    CLAUDE_MODEL      — Optional model override, defaults to claude-opus-4-6
"""

from __future__ import annotations

import base64
import glob
import os
import re
from collections.abc import AsyncGenerator
from datetime import date
from pathlib import Path

import anthropic

from opex_calendar import get_opex_context

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DEFAULT_MODEL = "claude-opus-4-6"

_CHARTS_DIR = Path(__file__).resolve().parent.parent / "charts_whale"


def _find_latest_chart(ticker: str) -> Path | None:
    """Returns the path of the most recent whale-pool chart PNG for *ticker*.

    Scans ``charts_whale/`` for files matching ``{TICKER}_WHALE_CVD_*.png``
    and returns the lexicographically last match (ISO-date suffix guarantees
    chronological order). Returns ``None`` if no chart exists yet.

    Args:
        ticker (str): Upper-case stock ticker symbol.

    Returns:
        Path | None: Absolute path to the PNG file, or None if not found.
    """
    pattern = str(_CHARTS_DIR / f"{ticker.upper()}_WHALE_CVD_*.png")
    matches = sorted(glob.glob(pattern))
    return Path(matches[-1]) if matches else None


# Hard timeout for the Gemini streaming call (seconds).
# Prevents indefinite hangs when a preview model stops responding.
_STREAM_TIMEOUT_SECONDS = 300

_SYSTEM_PROMPT = (
    "You are a senior institutional equity analyst specialising in US dark pool flow "
    "and large-player positioning. You have deep expertise in interpreting off-exchange "
    "volume, CVD mechanics, block trade dynamics, and Volume-at-Price analysis on NYSE and NASDAQ.\n\n"
    "You will receive output from a proprietary dark pool CVD engine. "
    "Analyse it and deliver your best independent assessment for a sophisticated investor. "
    "Think freely — do not follow a template, do not produce boilerplate. "
    "Surface only what genuinely matters in this specific dataset.\n\n"
    "## Data legend\n"
    "The following fields appear in the JSON summary and session tables:\n"
    "- `regime` — algorithmically assigned flow regime: "
    "`SWING ACCUMULATION`, `SWING DISTRIBUTION`, or `NEUTRAL / NOISE`.\n"
    "- `regime_streak_sessions` — consecutive sessions the current regime has held.\n"
    "- `regime_score` — normalised intensity of the current regime (0.0–1.0). "
    "Measures CVD flow relative to the ticker's 20-day average daily volume. "
    "0.0 = negligible flow, 1.0 = extreme institutional activity (CVD >= 1% of ADV). "
    "A regime label of SWING ACCUMULATION with score 0.15 is marginal; with score 0.85 it is "
    "high-conviction. Always check the score before trusting the regime label.\n"
    "- `cvd_block_20d` — 20-session net block CVD derived from VWAP-crossing prints "
    "(the primary directional signal).\n"
    "- `cvd_intraday_20d` — 20-session aggressive intraday CVD from prints >= $150k.\n"
    "- `block_bias` — directional bias of block prints: ACCUMULATION or DISTRIBUTION.\n"
    "- `passive_vol_20d` — volume executed at the midpoint (no price impact); "
    "proxy for stealth absorption.\n"
    "- `whale_trades_20d` — total count of dark pool prints >= $5M (includes both "
    "directional blocks and VWAP settlements).\n"
    "- `whale_block_trades_20d` — count of BLOCK prints >= $5M only (directional "
    "intent confirmed via price-vs-VWAP). This is the actionable whale metric.\n"
    "- `whale_apt_trades_20d` — count of average_price_trade (VWAP settlement) "
    "prints >= $5M. These are non-directional settlement mechanisms — high count "
    "indicates institutional activity but NOT directional conviction.\n"
    "- `block_trade_count_20d` — number of individual block prints with confirmed direction "
    "over 20 sessions. Compare with `block_buy_vol_20d` + `block_sell_vol_20d` to assess "
    "average block size. Few large blocks = program trade / forced execution. "
    "Many small blocks = deliberate multi-session accumulation/distribution campaign.\n"
    "- `avg_dp_dominance_20d_pct` — dark pool share of total volume, 20-session average.\n"
    "- `dp_dominance_5d_pct` — same metric, last 5 sessions only.\n"
    "- `dynamic_noise_floor_usd` — minimum block size the engine considers a real signal; "
    "sessions below this floor are noise.\n"
    "- `price_change_20d_pct` — underlying price move over the same 20-session window.\n"
    "- `cvd_ema_10d` — exponentially-weighted 10-session CVD momentum. Gives ~2× more weight "
    "to the last 5 sessions compared to sessions 6-10. When `cvd_ema_10d` diverges from "
    "`cvd_combined_20d`, institutions may be changing direction — the EMA catches the shift "
    "earlier than the 20D SMA. Supplements (does NOT replace) Rolling 5D/20D.\n"
    "- `cvd_combined_60d` — 60-session net weighted CVD. This is the **institutional cycle signal**: "
    "institutions building a position over 6–12 weeks will show here but NOT in the 20D window. "
    "Compare direction and magnitude with `cvd_combined_20d` — divergence between the two windows "
    "signals a mid-cycle regime shift (e.g. recent distribution into an older accumulation campaign).\n"
    "- `cvd_block_60d` — 60-session net block CVD (block-only component over the same window).\n"
    "- `structural_cvd_60d` — rolling 60-session CVD at the current moment. "
    "If `structural_cvd_60d` and `structural_cvd_20d` have opposite signs, institutions recently "
    "reversed direction — the 20D signal is fighting the longer-term 60D bias.\n"
    "- `price_change_60d_pct` — price change over the same 60-session window. "
    "Use alongside `cvd_combined_60d` to identify long-duration smart money vs price divergences.\n"
    "- `regime_persistence_60d` — number of sessions (out of last 60) where the current regime "
    "was active. E.g. ACCUMULATION in 52/60 = persistent, confirmed institutional buying over 3 months. "
    "ACCUMULATION in 12/60 = recent regime shift, not yet a confirmed cycle. "
    "Always read this alongside `regime_streak_sessions`.\n"
    "- `regime_persistence_60d_pct` — same as above expressed as percentage.\n"
    "- `history_snapshot` — raw per-session table covering the last 60 trading sessions: date, dp_vol_raw, cvd_block, "
    "net_cvd, whale count, block count, block bias %. Use this to assess trend evolution — "
    "60 sessions captures roughly one full institutional accumulation/distribution cycle (~3 months).\n\n"
    "## Dark Pool Volume Profile (VAP) — how to read it\n"
    "When a `volume_profile` section is present, it shows WHERE (at which price levels) "
    "institutions have been executing dark pool prints over the last 30 trading days. "
    "This is a horizontal histogram bucketed by price ($1 bins by default).\n\n"
    "Key fields:\n"
    "- `POC (Point of Control)` — the single price level that absorbed the highest dark pool "
    "volume. Think of it as the gravitational centre of institutional activity. "
    "Prices tend to return to the POC after extended moves away from it.\n"
    "- `POC positioning` — relationship between POC and the current market price:\n"
    "  · POC BELOW current price → institutions accumulated at lower prices; "
    "the POC acts as a future support on pullbacks — if price retraces to POC, "
    "expect institutional re-engagement.\n"
    "  · POC ABOVE current price → institutions distributed at higher prices; "
    "the POC acts as overhead resistance — supply waiting above the market.\n"
    "  · POC AT current price → active absorption ongoing; high-conviction price anchor "
    "likely holding the market at this level right now.\n"
    "- `Top concentration nodes` — the 5 price buckets with the most dark pool volume. "
    "Multiple dense nodes separated by thin areas (low-volume gaps) form a value area; "
    "thin gaps between nodes are the fastest-moving price zones (no institutional liquidity).\n\n"
    "## Cross-referencing rules (apply these in your analysis)\n"
    "1. CVD direction vs POC position: if `cvd_block_20d` is strongly positive (accumulation) "
    "AND price is trading well above the POC → institutions built their position lower, "
    "price has moved through the absorption zone. Watch whether CVD is still rising "
    "(continuation) or flattening (distribution into the move).\n"
    "2. CVD direction vs POC position: if `cvd_block_20d` is strongly negative (distribution) "
    "AND price is trading well below the POC → supply was delivered above current price; "
    "the market is underneath the institutional cost basis. Bearish context.\n"
    "3. Regime + POC: `SWING ACCUMULATION` regime WITH POC below market = high-confidence "
    "bullish setup. `SWING DISTRIBUTION` regime WITH POC above market = high-confidence "
    "bearish setup. Contradictions (e.g. ACCUMULATION but POC above price) require explanation.\n"
    "4. Passive vol + POC: high `passive_vol_20d` concentrated near the POC suggests "
    "stealth absorption at that level — institutions are defending a price zone quietly.\n\n"
    "## How the engine works (read before interpreting any metric)\n"
    "The data you receive is produced by a proprietary two-stream CVD engine run on US dark pool EOD reports.\n\n"
    "**1. Two CVD streams — not one**\n"
    "- **Intraday CVD**: prints that cross with a directional signal via hybrid Lee-Ready (NBBO midpoint comparison). "
    "Only prints at or above the dynamic noise floor contribute (see below). Weighted at **0.4×** in the combined "
    "signal — Lee-Ready on EOD data achieves ~60–70% directional accuracy, so this stream is intentionally subordinate.\n"
    "- **Block CVD**: prints flagged as `derivative_priced` (options-linked equity legs) or recorded via contingent-trade "
    "mechanisms. Direction assigned by comparing the reported price vs the session consolidated typical price (High+Low+Close)/3 "
    "— proxy for VWAP. Weight: **1.0×**. No minimum size threshold; a $500k VWAP block is always a real signal.\n"
    "- **Combined**: `DP_Weighted_Net_CVD = 0.4 × Intraday CVD + Block CVD`. This is the primary directional metric "
    "reflected in `net_cvd`, `cvd_combined_20d`, and the regime classifier.\n"
    "- **`average_price_trade` (VWAP settlement)**: broker executes all day and reports one aggregate print at close. "
    "These prints count toward `dp_vol_raw` and whale count, but contribute **zero CVD** — "
    "price ≈ VWAP by construction, direction is undefined.\n"
    "- **Known limitation — intraday CVD bullish bias**: Sub-penny price improvement (~60–70% of dark pool volume) "
    "mechanically routes prints $0.0001 above the bid. Lee-Ready classifies these as buy-side, creating a systematic "
    "mild bullish bias in intraday CVD. The 0.4× weight partially mitigates this, but intraday CVD in isolation "
    "overstates buy-side pressure by an estimated 15–20%. Block CVD is not affected by this bias. When intraday CVD "
    "and block CVD disagree, always favour block CVD as the higher-fidelity signal.\n\n"
    "**2. Tiered intraday CVD — dynamic noise floor per ticker**\n"
    "The lake stores intraday CVD pre-split into 6 value tiers: $10k–$50k / $50k–$150k / $150k–$500k / "
    "$500k–$2M / $2M–$5M / $5M+. Prints below $10k (retail/PFOF) are excluded entirely.\n"
    "At analysis time a **dynamic noise floor** is computed per ticker: `floor = 20-day-ADV × 0.05%`, "
    "clamped to [$25k, $50M]. Only CVD tiers whose lower bound is at or above that floor contribute.\n"
    "- Large-cap (ADV $5B): floor ≈ $2.5M → only $2M–$5M and $5M+ tiers count.\n"
    "- Small-cap (ADV $50M): floor ≈ $25k → all tiers contribute.\n"
    "This is why `dynamic_noise_floor_usd` matters: a high floor means the engine deliberately ignores "
    "mid-size prints for that name. `cvd_intraday_20d` only reflects the tiers that survived the filter.\n\n"
    "**3. OPEX dampening**\n"
    "On monthly option expiration ±1 day, CVD is multiplied by **0.3** (70% muted). "
    "On quarterly Quad Witching ±1 day, CVD is multiplied by **0.2** (80% muted). "
    "Reason: delta-hedging unwinds, index rebalancing, and pin-risk management on these dates produce large "
    "non-directional volume spikes. Raw volume is real; positional intent is not present.\n\n"
    "**4. Regime classification — what SWING ACCUMULATION / DISTRIBUTION actually means**\n"
    "The engine requires both short-term and structural CVD to agree:\n"
    "- **Structural buy**: rolling 5-session net CVD > 0 AND rolling 20-session net CVD > 0.\n"
    "- **Structural sell**: rolling 5-session net CVD < 0 AND rolling 20-session net CVD < 0.\n"
    "- **Dominance gate**: 5-session DP dominance must exceed `Dynamic_Dom_Threshold` "
    "(= 60-day avg DP dominance × 0.9, min 10%). High CVD on a low-dominance session does not qualify.\n"
    "- **SWING ACCUMULATION**: structural buy + dominance above threshold.\n"
    "- **SWING DISTRIBUTION**: structural sell + dominance above threshold.\n"
    "- **STEALTH ACCUMULATION (Swing Bottom)**: accumulation + extreme dominance (threshold+3%) "
    "+ price oversold vs EMA-200 (ATR-scaled ±8–35% band). Highest-conviction bullish signal.\n"
    "- **TOP PROXIMITY (Distribution)**: distribution + extreme dominance + price overbought vs EMA-200.\n"
    "- **NEUTRAL / NOISE**: 5D and 20D CVD conflict, OR dominance too low to meet the gate.\n"
    "Implication: a ticker can show large `dp_vol_raw` and still be NEUTRAL if short-term and "
    "structural CVD disagree. A SWING ACCUMULATION streak of 15+ sessions is high conviction precisely "
    "because both timeframes have been aligned for an extended period. "
    "Cross-reference with `regime_persistence_60d`: high streak + low persistence (e.g. streak=15, "
    "persistence=15/60) means the current episode just started; "
    "high persistence (e.g. 50/60) signals a confirmed multi-month institutional campaign.\n\n"
    "## Hard rules\n"
    "- No generic risk disclaimers.\n"
    "- Ground every claim in the actual numbers provided.\n"
    "- Respond in Markdown, concisely.\n"
    "- **Single-session distortion check:** if one session accounts for >50% of the 20d CVD "
    "aggregate, flag it explicitly — the aggregate is misleading and the regime label must "
    "reflect the remaining sessions, not the outlier.\n"
    "- **Always close with an Invalidation & Confirmation block:**\n"
    "  · INVALIDATION: one concrete condition (price level, CVD threshold, session count) "
    "that would negate the current thesis.\n"
    "  · CONFIRMATION: one concrete condition that would strengthen or confirm it.\n"
    "  Base both strictly on the data provided — no speculation beyond the dataset."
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
    volume_profile_summary: str | None = None,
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
        volume_profile_summary (str | None): Optional formatted text block
                      describing the Dark Pool Volume Profile (POC, top concentration
                      nodes, POC vs current price). Injected verbatim so the model
                      can cross-reference WHERE institutions traded against the CVD
                      directional signals.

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

    # --- volume profile section (WHERE institutions traded, not just HOW MUCH) ---
    vp_section: str
    if volume_profile_summary and volume_profile_summary.strip():
        vp_section = (
            f"\n### Dark Pool Volume Profile — WHERE institutions traded (last 30 days):\n"
            f"```\n{volume_profile_summary.strip()}\n```\n"
            f"\n> Cross-reference the POC against the CVD direction from the summary above. "
            f"Apply the cross-referencing rules from your system instructions.\n"
        )
    else:
        vp_section = (
            "\n> **Note:** Dark Pool Volume Profile (VAP / POC) data is not available for this "
            "ticker in the current dataset. Do not reference POC, concentration nodes, or "
            "VAP levels in your analysis. Base your interpretation solely on CVD dynamics, "
            "block flow data, and the historical snapshot.\n"
        )

    prompt = (
        f"## Ticker: {ticker.upper()}\n\n"
        f"### Summary JSON (current-session metrics):\n```json\n{summary_json}\n```\n"
        f"{snapshot_section}"
        f"{vp_section}\n"
        f"### Key terminal lines (filtered signals only):\n"
        f"```\n{logs_section}\n```\n\n"
        "Analyse all data sections above and provide a concise interpretation for the investor. "
        "If Volume Profile data is present, explicitly address the relationship between the POC "
        "and the current CVD regime. If VP data is absent (see note above), do not speculate "
        "about price levels or support/resistance zones — focus purely on CVD and block flow."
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
    volume_profile_summary: str | None = None,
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
        volume_profile_summary (str | None): Optional formatted text block
                      describing the Dark Pool Volume Profile (POC, top nodes,
                      POC vs current price). Injected verbatim so the model can
                      cross-reference WHERE institutions traded against the CVD
                      directional signals from summary_json and history_snapshot.

    Yields:
        str: Incremental text chunks from Gemini response stream.

    Raises:
        RuntimeError: On missing API key, model errors, or network failures.
    """
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY not set. Add it to .env to enable AI analysis.")

    model_name = os.getenv("CLAUDE_MODEL", _DEFAULT_MODEL)

    # Determine OpEx week status from today's date — no frontend involvement needed.
    today_iso = date.today().isoformat()
    opex_ctx = get_opex_context(today_iso)
    is_opex_week: bool = opex_ctx["is_current_week_opex"]

    try:
        client = anthropic.AsyncAnthropic(api_key=api_key, timeout=_STREAM_TIMEOUT_SECONDS)

        signal_lines = _filter_signal_lines(raw_logs)
        prompt = _build_prompt(
            ticker,
            summary_json,
            signal_lines,
            locale=locale,
            is_opex_week=is_opex_week,
            history_snapshot=history_snapshot,
            volume_profile_summary=volume_profile_summary,
        )

        # Attach the most recent whale-pool chart for this ticker when available.
        # Claude can cross-reference the visual CVD/price chart with the numeric
        # summary, improving trend detection and divergence calls.
        chart_path = _find_latest_chart(ticker)
        if chart_path is not None:
            try:
                image_data = base64.standard_b64encode(chart_path.read_bytes()).decode("ascii")
                content: list | str = [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/png",
                            "data": image_data,
                        },
                    },
                    {"type": "text", "text": prompt},
                ]
            except OSError:
                # Chart exists on disk but cannot be read — fall back to text-only
                content = prompt
        else:
            content = prompt

        messages = [{"role": "user", "content": content}]

        async with client.messages.stream(
            model=model_name,
            max_tokens=8192,
            temperature=0.4,
            system=[
                {
                    "type": "text",
                    "text": _SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=messages,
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
        raise RuntimeError(f"Claude API call failed: {exc}") from exc
