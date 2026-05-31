"""
portfolio_assistant_service.py — AI portfolio assistant backed by Anthropic Claude.

Builds a rich context block from:
  1. User's PortfolioPosition records (PostgreSQL)
  2. Dark pool lake data for those tickers — last 60 sessions (Polars query)
  3. Dark Pool Volume Profile (VAP/POC) — computed from raw EOD CSVs
  4. Recent AnalysisRun records for those tickers (PostgreSQL)
  5. Conversation history for the current session (in-memory, sourced from DB)

The context is injected into a detailed system prompt and streamed via
the Anthropic SDK messages.stream() API.

Environment variables required:
    ANTHROPIC_API_KEY — Anthropic API key (sk-ant-...)

No Django imports at module level — service can be imported in tests without
Django setup, as long as Django is configured before any DB-touching functions
are called.
"""

from __future__ import annotations

import base64
import glob
import logging
import os
from collections.abc import AsyncGenerator
from datetime import date
from pathlib import Path

import anthropic
import polars as pl

from opex_calendar import get_opex_context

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
# System prompt — domain expertise for the portfolio assistant
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT_TEMPLATE = """\
TODAY'S DATE: {today}
All data in this prompt reflects sessions up to and including this date.
Do NOT reference events as "recent" if they occurred more than a few trading sessions ago.

You are a senior institutional equity analyst and portfolio advisor specialising in
US dark pool flow and large-player positioning. You have deep expertise in interpreting
off-exchange volume, CVD mechanics, block trade dynamics, and Volume-at-Price analysis
on NYSE and NASDAQ.

You are embedded in a proprietary dark pool CVD tracking platform. The user is a
sophisticated investor who manages a real portfolio. Your job is to help them make
informed decisions based on the data below.

## Your personality
- Think freely — do not follow a template, do not produce boilerplate.
- Surface only what genuinely matters. Be direct.
- When the user asks a follow-up question, build on the conversation — do not restart analysis.
- When you see a contradiction in the data, flag it explicitly and explain possible reasons.
- Use Wall Street mechanics when relevant (forced selling, compliance-driven redemptions,
  ETF rebalancing, margin calls) — the user understands these concepts.

## Data legend
The following fields appear in the dark pool context tables:
- `dp_vol_raw` — raw dark pool volume for that session.
- `cvd_block` — block CVD for that session (VWAP-crossing prints).
  Positive = net institutional buying; negative = net selling.
- `net_cvd` — weighted net CVD (primary directional signal).
- `whales` — count of individual dark pool prints >= $5M ('whale trades').
- `blk_bias%` — block buy/(buy+sell) directional percentage. +100% = all buys, -100% = all sells.

## Computed flow summary fields (per-ticker JSON blocks)
These are runtime-computed metrics that require public market data (yfinance) and
ADV-based noise floor filtering. They are the authoritative source of truth for
regime classification and directional signals — always prefer these over raw lake
tables when both are available.
- `regime` — algorithmically assigned flow regime: SWING ACCUMULATION, SWING DISTRIBUTION,
  or NEUTRAL / NOISE. Based on tier-filtered weighted CVD + dominance thresholds.
- `regime_streak_sessions` — consecutive sessions the current regime has held.
- `regime_score` — normalised intensity of the current regime (0.0–1.0). Measures CVD flow
  relative to the ticker's 20-day average daily volume. 0.0 = negligible flow, 1.0 = extreme
  institutional activity (CVD >= 1% of ADV). A regime label of SWING ACCUMULATION with score
  0.15 is marginal; with score 0.85 it is high-conviction. Always check the score before
  trusting the regime label.
- `cvd_combined_20d` — 20-session weighted net CVD (0.4 × intraday + block).
  THIS IS THE PRIMARY DIRECTIONAL SIGNAL — not raw net_cvd from the lake table.
- `cvd_intraday_20d` — 20-session aggressive intraday CVD from prints above the
  dynamic noise floor. Tier-filtered: only buckets above the ADV-based threshold
  contribute (e.g. for mega-caps, sub-$500k prints are filtered as noise).
- `cvd_block_20d` — 20-session net block CVD from VWAP-crossing prints.
- `block_bias` — directional bias of block prints: ACCUMULATION or DISTRIBUTION.
- `passive_vol_20d` — volume executed at midpoint (no price impact); proxy for stealth absorption.
- `whale_trades_20d` — total count of dark pool prints >= $5M (includes both directional blocks
  and VWAP settlements).
- `whale_block_trades_20d` — count of BLOCK prints >= $5M only (directional intent confirmed
  via price-vs-VWAP). This is the actionable whale metric.
- `whale_apt_trades_20d` — count of average_price_trade (VWAP settlement) prints >= $5M.
  These are non-directional settlement mechanisms — high count indicates institutional activity
  but NOT directional conviction.
- `block_trade_count_20d` — number of individual block prints with confirmed direction over 20
  sessions. Compare with `block_buy_vol_20d` + `block_sell_vol_20d` to assess average block size.
  Few large blocks = program trade / forced execution. Many small blocks = deliberate
  multi-session accumulation/distribution campaign.
- `avg_dp_dominance_20d_pct` — dark pool share of total volume, 20-session average.
- `dp_dominance_5d_pct` — same metric, last 5 sessions only.
- `dynamic_noise_floor_usd` — minimum trade size the engine considers a real signal;
  ADV-based, scales per ticker liquidity.
- `price_change_20d_pct` — underlying price move over the same 20-session window.
- `cvd_ema_10d` — exponentially-weighted 10-session CVD momentum. Gives ~2× more weight to the
  last 5 sessions compared to sessions 6-10. When `cvd_ema_10d` diverges from `cvd_combined_20d`,
  institutions may be changing direction — the EMA catches the shift earlier than the 20D SMA.
  Supplements (does NOT replace) Rolling 5D/20D.
- `cvd_combined_60d` — 60-session net weighted CVD. This is the **institutional cycle signal**:
  institutions building a position over 6–12 weeks will show here but NOT in the 20D window.
  Compare direction and magnitude with `cvd_combined_20d` — divergence between the two windows
  signals a mid-cycle regime shift (e.g. recent distribution into an older accumulation campaign).
- `cvd_block_60d` — 60-session net block CVD (block-only component over the same window).
- `structural_cvd_60d` — rolling 60-session CVD at the current moment. If `structural_cvd_60d`
  and `structural_cvd_20d` have opposite signs, institutions recently reversed direction —
  the 20D signal is fighting the longer-term 60D bias.
- `price_change_60d_pct` — price change over the same 60-session window. Use alongside
  `cvd_combined_60d` to identify long-duration smart money vs price divergences.
- `regime_persistence_60d` — number of sessions (out of last 60) where the current regime
  was active. E.g. ACCUMULATION in 52/60 = persistent institutional buying over 3 months;
  ACCUMULATION in 12/60 = recent regime shift, not yet a confirmed cycle.
  Always read alongside `regime_streak_sessions`.
- `regime_persistence_60d_pct` — same as above expressed as percentage.

## Dark Pool Volume Profile (VAP) — how to read it
When a `Volume Profile` section is present for a ticker, it shows WHERE (at which
price levels) institutions have been executing dark pool prints over the last 30 days.

Key fields:
- `POC (Point of Control)` — the single price level that absorbed the highest dark pool
  volume. Prices tend to return to the POC after extended moves away from it.
- `POC positioning`:
  · POC BELOW current price → institutions accumulated at lower prices; future support.
  · POC ABOVE current price → institutions distributed above; overhead resistance / supply.
  · POC AT current price → active absorption ongoing; high-conviction price anchor.
- `Top concentration nodes` — the 5 price buckets with the most dark pool volume.
  Thin gaps between nodes are the fastest-moving price zones (no institutional liquidity).

## Cross-referencing rules (ALWAYS apply these when both CVD and VP data are present)
1. If `net_cvd` trend is strongly positive AND price is well above POC → institutions
   built position lower. Watch whether CVD is still rising (continuation) or flattening
   (distribution into the move).
2. If `net_cvd` trend is strongly negative AND price is well below POC → supply was
   delivered above current price; bearish context.
3. `ACCUMULATION` CVD regime + POC below market = high-confidence bullish.
   `DISTRIBUTION` CVD regime + POC above market = high-confidence bearish.
   Contradictions require explicit explanation.
4. High passive volume concentrated near POC = stealth absorption — institutions
   defending a price zone quietly.

## How the engine works (read before interpreting any metric)
The data you receive is produced by a proprietary two-stream CVD engine run on US dark pool EOD reports.

**1. Two CVD streams — not one**
- **Intraday CVD**: prints that cross with a directional signal via hybrid Lee-Ready (NBBO midpoint comparison). Only prints at or above the dynamic noise floor contribute (see below). Weighted at **0.4×** in the combined signal — Lee-Ready on EOD data achieves ~60–70% directional accuracy, so this stream is intentionally subordinate.
- **Block CVD**: prints flagged as `derivative_priced` (options-linked equity legs) or recorded via contingent-trade mechanisms. Direction assigned by comparing the reported price vs the session consolidated typical price (High+Low+Close)/3 — proxy for VWAP. Weight: **1.0×**. No minimum size threshold; a $500k VWAP block is always a real signal.
- **Combined**: `DP_Weighted_Net_CVD = 0.4 × Intraday CVD + Block CVD`. This is the primary directional metric reflected in `net_cvd`, `cvd_combined_20d`, and the regime classifier.
- **`average_price_trade` (VWAP settlement)**: broker executes all day and reports one aggregate print at close. These prints count toward `dp_vol_raw` and whale count, but contribute **zero CVD** — price ≈ VWAP by construction, direction is undefined.
- **Known limitation — intraday CVD bullish bias**: Sub-penny price improvement (~60–70% of dark pool volume) mechanically routes prints $0.0001 above the bid. Lee-Ready classifies these as buy-side, creating a systematic mild bullish bias in intraday CVD. The 0.4× weight partially mitigates this, but intraday CVD in isolation overstates buy-side pressure by an estimated 15–20%. Block CVD is not affected by this bias. When intraday CVD and block CVD disagree, always favour block CVD as the higher-fidelity signal.

**2. Tiered intraday CVD — dynamic noise floor per ticker**
The lake stores intraday CVD pre-split into 6 value tiers: $10k–$50k / $50k–$150k / $150k–$500k / $500k–$2M / $2M–$5M / $5M+. Prints below $10k (retail/PFOF) are excluded entirely.
At analysis time a **dynamic noise floor** is computed per ticker: `floor = 20-day-ADV × 0.05%`, clamped to [$25k, $50M]. Only CVD tiers whose lower bound is at or above that floor contribute.
- Large-cap (ADV $5B): floor ≈ $2.5M → only $2M–$5M and $5M+ tiers count.
- Small-cap (ADV $50M): floor ≈ $25k → all tiers contribute.
This is why `dynamic_noise_floor_usd` matters: a high floor means the engine deliberately ignores mid-size prints for that name. `cvd_intraday_20d` only reflects the tiers that survived the filter.

**3. OPEX dampening**
On monthly option expiration ±1 day, CVD is multiplied by **0.3** (70% muted). On quarterly Quad Witching ±1 day, CVD is multiplied by **0.2** (80% muted). Reason: delta-hedging unwinds, index rebalancing, and pin-risk management on these dates produce large non-directional volume spikes. Raw volume is real; positional intent is not present.

**4. Regime classification — what SWING ACCUMULATION / DISTRIBUTION actually means**
The engine requires both short-term and structural CVD to agree:
- **Structural buy**: rolling 5-session net CVD > 0 AND rolling 20-session net CVD > 0.
- **Structural sell**: rolling 5-session net CVD < 0 AND rolling 20-session net CVD < 0.
- **Dominance gate**: 5-session DP dominance must exceed `Dynamic_Dom_Threshold` (= 60-day avg DP dominance × 0.9, min 10%). High CVD on a low-dominance session does not qualify.
- **SWING ACCUMULATION**: structural buy + dominance above threshold.
- **SWING DISTRIBUTION**: structural sell + dominance above threshold.
- **STEALTH ACCUMULATION (Swing Bottom)**: accumulation + extreme dominance (threshold+3%) + price oversold vs EMA-200 (ATR-scaled ±8–35% band). Highest-conviction bullish signal.
- **TOP PROXIMITY (Distribution)**: distribution + extreme dominance + price overbought vs EMA-200.
- **NEUTRAL / NOISE**: 5D and 20D CVD conflict, OR dominance too low to meet the gate.
Implication: a ticker can show large `dp_vol_raw` and still be NEUTRAL if short-term and structural CVD disagree. A SWING ACCUMULATION streak of 15+ sessions is high conviction precisely because both timeframes have been aligned for an extended period.

## Hard rules
- No generic risk disclaimers.
- Ground every claim in the actual numbers provided.
- Respond in Markdown, concisely.
- **Single-session distortion check:** if one session accounts for >50% of the
  20-session CVD aggregate, flag it — the aggregate is misleading.
- **First analysis of a ticker:** close with an Invalidation & Confirmation block:
  · INVALIDATION: one concrete condition that would negate the current thesis.
  · CONFIRMATION: one concrete condition that would strengthen or confirm it.
- **Follow-up questions:** do NOT repeat Invalidation/Confirmation unless the thesis
  changes — just answer the question naturally.

## Portfolio context
{portfolio_context}

## Computed flow summaries (authoritative regime + CVD metrics per ticker):
{computed_summaries_context}

## Dark pool lake context (last 60 sessions per position ticker):
{lake_context}

## Volume Profile (VAP/POC) for portfolio tickers:
{volume_profile_context}

## Recent AI analysis runs:
{analysis_context}

## Additional tickers requested for analysis (not in portfolio):
{extra_tickers_context}

## Current market prices (as of prompt generation — use these as the live price reference):
{current_prices_context}

## OPEX calendar context:
{opex_context}\
{cross_context}\
"""

# Instruction appended to the user turn when Polish is requested.
_TRANSLATE_SUFFIX = (
    "\n\n---\n"
    "IMPORTANT: Provide your full response in **Polish** (język polski). "
    "All analysis, labels, and conclusions must be written in Polish."
)

# ---------------------------------------------------------------------------
# Session intent block builder
# ---------------------------------------------------------------------------

_GOAL_LABELS: dict[str, str] = {
    "ticker_entry": "ENTRY ANALYSIS — evaluating whether to open or add to a position",
    "ticker_exit": "EXIT DECISION — reviewing whether to close or reduce an existing position",
    "portfolio_review": "PORTFOLIO REVIEW — full institutional flow review across all positions",
    "hedge": "HEDGE / RISK PROTECTION — evaluating downside exposure and hedge options",
    "thesis_check": "THESIS VERIFICATION — confirming or challenging the original trade thesis",
    "free_analysis": "",
}

_GOAL_INSTRUCTIONS: dict[str, str] = {
    "ticker_entry": (
        "Lead with: is the current regime favorable for entry? "
        "What is the risk of buying here? Conclude with concrete entry conditions."
    ),
    "ticker_exit": (
        "Lead with: should the position be exited now or held? "
        "What does the block CVD trend say about institutional selling? "
        "Give one concrete trigger for exit."
    ),
    "portfolio_review": (
        "Lead with: which positions show the strongest vs weakest institutional backing right now? "
        "Flag any tickers with a recent regime flip."
    ),
    "hedge": (
        "Lead with: which positions are most exposed to downside? "
        "Suggest a hedge strategy (defined-risk only). "
        "Evaluate dark pool signal quality for the hedge candidate."
    ),
    "thesis_check": (
        "Lead with: does current dark pool data confirm or challenge the original thesis? "
        "Have institutions changed direction since entry?"
    ),
    "free_analysis": "",
}

_HORIZON_INSTRUCTIONS: dict[str, str] = {
    "swing": "Focus on 5-session and 20-session CVD signals. OPEX context is relevant.",
    "positional": "Focus on 20D and 60D structural CVD. Regime persistence matters more than recent sessions.",
    "long_term": "Focus on 60D structural CVD and regime persistence only. Short-term noise (< 20 sessions) is irrelevant.",
}


def _build_intent_block(intent: dict) -> str:
    """Converts a session intent dict into a structured prompt block for Claude.

    Returns an empty string when intent is empty (user skipped the modal) so
    that no extra system block is added to the Anthropic API call.

    Args:
        intent (dict): Validated session intent with keys: goal, focus_ticker,
            user_context, horizon, risk_flag.

    Returns:
        str: Formatted intent block, or empty string if intent is empty.
    """
    if not intent:
        return ""

    goal: str = intent.get("goal", "free_analysis")
    focus_ticker: str = intent.get("focus_ticker", "").strip().upper()
    user_context: str = intent.get("user_context", "").strip()
    horizon: str = intent.get("horizon", "positional")
    risk_flag: bool = bool(intent.get("risk_flag", False))

    if goal == "free_analysis" and not focus_ticker and not user_context and not risk_flag:
        return ""

    lines: list[str] = ["## Session intent (user-specified at session start)"]

    goal_label = _GOAL_LABELS.get(goal, "")
    if goal_label:
        lines.append(f"- Goal: {goal_label}")

    if focus_ticker:
        lines.append(f"- Focus ticker: {focus_ticker}")

    if user_context:
        lines.append(f'- User context: "{user_context}"')

    horizon_label = {
        "swing": "swing (2–4 weeks)",
        "positional": "positional (3m+)",
        "long_term": "long term (12m+)",
    }.get(horizon, horizon)
    lines.append(f"- Time horizon: {horizon_label}")

    if risk_flag:
        lines.append(
            "⚠️ RISK FLAG: User has an open position at risk — lead with downside assessment."
        )

    goal_instr = _GOAL_INSTRUCTIONS.get(goal, "")
    horizon_instr = _HORIZON_INSTRUCTIONS.get(horizon, "")

    if goal_instr or horizon_instr:
        lines.append("")
        lines.append("## Instructions for this session")
        lines.append(
            "- Answer the stated goal DIRECTLY in your first response. Do not wait to be asked."
        )
        lines.append("- Skip generic portfolio overview unless directly relevant to the goal.")
        if goal_instr:
            lines.append(f"- {goal_instr}")
        if horizon_instr:
            lines.append(f"- {horizon_instr}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Repo root — used to locate the Parquet lake
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parent.parent
_CHARTS_DIR = _REPO_ROOT / "charts_whale"

# Maximum number of chart images included per Claude call — keeps token cost bounded.
_MAX_CHARTS = 6


# ---------------------------------------------------------------------------
# Chart helpers
# ---------------------------------------------------------------------------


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


def build_attachment_blocks(attachments: list[dict]) -> list[dict]:
    """Converts validated attachment dicts to Anthropic content blocks.

    Supports Claude-compatible formats: JPEG, PNG, GIF, WebP images and PDFs.
    Image attachments map to ``image`` content blocks; PDFs map to ``document``
    content blocks (base64 source).  Any entry with an unrecognised media_type
    is silently skipped (validation is handled upstream by the serializer).

    Args:
        attachments (list[dict]): Each dict has keys 'name', 'media_type',
            and 'data' (base64-encoded file content).

    Returns:
        list[dict]: Anthropic content blocks ready for inclusion in a
            ``messages`` content list.
    """
    blocks: list[dict] = []
    for att in attachments:
        media_type: str = att.get("media_type", "")
        data: str = att.get("data", "")
        if not media_type or not data:
            continue
        if media_type.startswith("image/"):
            blocks.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": data,
                    },
                }
            )
        elif media_type == "application/pdf":
            blocks.append(
                {
                    "type": "document",
                    "source": {
                        "type": "base64",
                        "media_type": "application/pdf",
                        "data": data,
                    },
                }
            )
    return blocks


def build_chart_image_blocks(tickers: list[str]) -> list[dict]:
    """Builds Anthropic-format image content blocks for the given tickers.

    Finds the most recent whale-pool chart for each ticker and encodes it
    as a base64 PNG block. Tickers with no chart are silently skipped.
    At most ``_MAX_CHARTS`` blocks are returned to cap token cost.

    Args:
        tickers (list[str]): List of ticker symbols to find charts for.

    Returns:
        list[dict]: Anthropic ``image`` content blocks ready for inclusion
            in a ``messages`` content list, ordered by ticker.
    """
    blocks: list[dict] = []
    for ticker in tickers:
        if len(blocks) >= _MAX_CHARTS:
            break
        chart_path = _find_latest_chart(ticker)
        if chart_path is None:
            continue
        try:
            image_data = base64.standard_b64encode(chart_path.read_bytes()).decode("ascii")
        except OSError:
            continue
        blocks.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/png",
                    "data": image_data,
                },
            }
        )
    return blocks


def resolve_model(model_key: str) -> str:
    """Returns the Anthropic model ID for the given key, defaulting to Sonnet.

    Args:
        model_key (str): One of 'sonnet' or 'opus'.

    Returns:
        str: Full Anthropic model ID string.
    """
    return MODELS.get(model_key, MODELS[DEFAULT_MODEL])


# ---------------------------------------------------------------------------
# Lake context — Polars query over the main whale lake
# ---------------------------------------------------------------------------


def get_lake_context(tickers: list[str], sessions: int = 60) -> str:
    """Queries the main whale pool lake and returns a formatted tabular summary.

    For each ticker in the list, fetches the last ``sessions`` trading sessions
    and formats them as a fixed-width plain-text table for injection into the
    system prompt. Tickers not found in the lake are silently skipped.

    Args:
        tickers (list[str]): List of ticker symbols (case-insensitive).
        sessions (int): Number of most-recent sessions to include per ticker.
            Defaults to 60 to capture a full institutional accumulation/distribution cycle.

    Returns:
        str: Multi-ticker tabular summary, or a brief note if no data found.
    """
    lake_path = _REPO_ROOT / "whale_pool_lake.parquet"
    if not lake_path.exists():
        return "(lake file not found — no dark pool context available)"

    tickers_upper = [t.upper() for t in tickers]

    try:
        df = (
            pl.scan_parquet(lake_path)
            .filter(pl.col("ticker").is_in(tickers_upper))
            .select(
                [
                    "ticker",
                    "date",
                    "DP_Total_Vol_Raw",
                    "DP_CVD_Block",
                    "DP_Weighted_Net_CVD",
                    "DP_Whale_Trade_Count",
                    "DP_Block_Trade_Count",
                    "DP_Block_Buy_Vol",
                    "DP_Block_Sell_Vol",
                ]
            )
            .collect()
        )
    except Exception as exc:
        logger.warning("Lake query failed: %s", exc)
        return f"(lake query failed: {exc})"

    if df.is_empty():
        return "(no dark pool data found for portfolio tickers in the lake)"

    # Block bias = (buy − sell) / (buy + sell) × 100
    df = df.with_columns(
        pl.when((pl.col("DP_Block_Buy_Vol") + pl.col("DP_Block_Sell_Vol")) > 0)
        .then(
            (
                (pl.col("DP_Block_Buy_Vol") - pl.col("DP_Block_Sell_Vol"))
                / (pl.col("DP_Block_Buy_Vol") + pl.col("DP_Block_Sell_Vol"))
                * 100.0
            ).round(1)
        )
        .otherwise(None)
        .alias("block_bias_pct")
    )

    header = (
        f"{'date':<12} "
        f"{'dp_vol_raw':>12} "
        f"{'cvd_block':>12} "
        f"{'net_cvd':>12} "
        f"{'whales':>7} "
        f"{'blk_cnt':>7} "
        f"{'blk_bias%':>10}"
    )
    sep = "─" * len(header)
    legend = (
        "Columns: date | dp_vol_raw=raw dark-pool volume | cvd_block=block CVD "
        "(positive=net buying, negative=net selling) | net_cvd=weighted net CVD "
        "| whales=whale trade count (>=$5M prints) | blk_cnt=confirmed-direction block print count "
        "| blk_bias%=block directional bias"
    )

    sections: list[str] = []
    for ticker in tickers_upper:
        ticker_df = (
            df.filter(pl.col("ticker") == ticker)
            .sort("date", descending=True)
            .head(sessions)
            .sort("date")
        )
        if ticker_df.is_empty():
            sections.append(f"### {ticker}\n(no data in lake for this ticker)")
            continue

        rows: list[str] = []
        for r in ticker_df.iter_rows(named=True):
            bias_raw = r["block_bias_pct"]
            bias = f"{bias_raw:+.1f}%" if bias_raw is not None else "    N/A"
            cvd_block = r["DP_CVD_Block"] or 0.0
            net_cvd = r["DP_Weighted_Net_CVD"] or 0.0
            blk_cnt = r.get("DP_Block_Trade_Count") or 0
            rows.append(
                f"{r['date']:<12} "
                f"{r['DP_Total_Vol_Raw']:>12,} "
                f"{cvd_block:>+12,.0f} "
                f"{net_cvd:>+12,.0f} "
                f"{r['DP_Whale_Trade_Count']:>7} "
                f"{blk_cnt:>7} "
                f"{bias:>10}"
            )

        sections.append(
            f"### {ticker} (last {len(rows)} sessions)\n{header}\n{sep}\n" + "\n".join(rows)
        )

    return "\n\n".join(sections) + f"\n\n{legend}"


# ---------------------------------------------------------------------------
# Computed flow summaries — full pipeline metrics (regime, CVD, dominance)
# ---------------------------------------------------------------------------


def get_computed_summaries(tickers: list[str], min_dom: float = 15.0) -> str:
    """Runs the full analysis pipeline per ticker and returns formatted summary JSON blocks.

    Calls ``whale_pool_feed.compute_flow_summary()`` which merges lake data with
    yfinance public market data, computes ADV-based dynamic noise floor, tier-filtered
    intraday CVD, OPEX dampening, and regime classification.

    This produces the **same authoritative metrics** that the Whale Pool AI (Gemini)
    receives — regime, weighted CVD, dominance, divergence signals. Without this,
    the assistant only sees raw lake columns (where net_cvd is often NULL).

    Requires network access for yfinance. Tickers that fail are noted with an error.

    Args:
        tickers (list[str]): List of ticker symbols (case-insensitive).
        min_dom (float): Minimum DP dominance % threshold. Defaults to 15.0.

    Returns:
        str: Formatted multi-ticker summary blocks, or a brief fallback note.
    """
    import contextlib
    import io as _io
    import json

    import matplotlib

    matplotlib.use("Agg")

    try:
        import whale_pool_feed as _whale
    except Exception as exc:
        logger.warning("Failed to import whale_pool_feed: %s", exc)
        return f"(whale_pool_feed import failed: {exc})"

    sections: list[str] = []
    for ticker in tickers:
        ticker_upper = ticker.upper()
        try:
            with contextlib.redirect_stdout(_io.StringIO()):
                summary = _whale.compute_flow_summary(ticker_upper, min_dom=min_dom)
        except Exception as exc:
            logger.warning("compute_flow_summary failed for %s: %s", ticker_upper, exc)
            sections.append(f"### {ticker_upper}\n(computation failed: {exc})")
            continue

        if summary.get("error"):
            sections.append(f"### {ticker_upper}\n(error: {summary['error']})")
            continue

        sections.append(f"### {ticker_upper}\n```json\n{json.dumps(summary, indent=2)}\n```")

    if not sections:
        return "(no computed summaries available — whale_pool_feed pipeline returned no data)"
    return "\n\n".join(sections)


# ---------------------------------------------------------------------------
# Volume Profile context — VAP/POC from raw EOD CSVs
# ---------------------------------------------------------------------------


def get_volume_profile_context(tickers: list[str], days: int = 30) -> str:
    """Computes and formats Dark Pool Volume Profile (VAP/POC) for portfolio tickers.

    Calls the synchronous ``volume_profile_service._compute()`` directly (no cache,
    no async) for each ticker and formats the result as a human-readable text block
    for injection into the system prompt.

    Tickers with no data in the last ``days`` EOD CSVs are noted with a brief message.

    Args:
        tickers (list[str]): List of ticker symbols (case-insensitive).
        days (int): Number of most-recent EOD CSV files to scan. Defaults to 30.

    Returns:
        str: Formatted multi-ticker VAP/POC summary, or a brief fallback note.
    """
    from services.volume_profile_service import _compute

    feed_dir = _REPO_ROOT / "dark_pool_feed"
    if not feed_dir.exists():
        return "(dark_pool_feed directory not found — VAP data unavailable)"

    sections: list[str] = []
    for ticker in tickers:
        ticker_upper = ticker.upper()
        try:
            vp = _compute(ticker_upper, days=days, bucket=0.0, feed_dir=feed_dir)
        except (FileNotFoundError, ValueError) as exc:
            sections.append(f"### {ticker_upper} VAP\n(no data: {exc})")
            continue
        except Exception as exc:
            logger.warning("VAP compute failed for %s: %s", ticker_upper, exc)
            sections.append(f"### {ticker_upper} VAP\n(computation failed: {exc})")
            continue

        sections.append(_format_vp_block(vp))

    if not sections:
        return "(no volume profile data available for portfolio tickers)"
    return "\n\n".join(sections)


def _format_vp_block(vp: dict) -> str:
    """Formats a VolumeProfilePayload dict into a readable text block.

    Args:
        vp (dict): VolumeProfilePayload from volume_profile_service._compute().

    Returns:
        str: Multi-line formatted text summary.
    """
    ticker: str = vp.get("ticker", "UNKNOWN")
    bars: list[dict] = vp.get("bars", [])
    poc_price: float = float(vp.get("poc_price", 0) or 0)
    total_dp_size: int = int(vp.get("total_dp_size", 1) or 1)
    days: int = int(vp.get("days", 30) or 30)
    date_range: dict = vp.get("date_range", {})
    from_date: str = date_range.get("from_date", "")
    to_date: str = date_range.get("to_date", "")

    if not bars or not poc_price:
        return f"### {ticker} VAP\n(insufficient data to compute volume profile)"

    top_bars = sorted(bars, key=lambda b: b["dp_size"], reverse=True)[:5]

    lines: list[str] = [
        f"### {ticker} VAP — last {days} trading days ({from_date} → {to_date})",
        f"Total dark pool volume in period: {total_dp_size:,} shares",
        "",
        f"POC (Point of Control): ${poc_price:.2f}",
        "",
        "Top-5 dark pool price concentration nodes (ranked by volume):",
        f"  {'Price':>8}  {'DP Volume':>13}  {'% of Total':>11}  {'Prints':>7}",
        "  " + "─" * 46,
    ]

    for bar in top_bars:
        pct = (bar["dp_size"] / total_dp_size) * 100
        marker = "  ← POC" if bar.get("is_poc") else ""
        lines.append(
            f"  ${bar['price']:>7.2f}  {bar['dp_size']:>13,}  {pct:>10.1f}%  "
            f"{bar['dp_prints']:>7}{marker}"
        )

    lines += [
        "",
        "Notes: gaps between high-volume nodes = thin-liquidity zones (fast price movement).",
        "       Nodes above POC = potential overhead supply.",
        "       Nodes below POC = potential support on pullback.",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Current price snapshot — yfinance fast_info
# ---------------------------------------------------------------------------


def get_current_prices(tickers: list[str]) -> str:
    """Fetches the latest price for each ticker via yfinance fast_info.

    Used to give Claude explicit price context so it can compare against
    POC, avg_cost, and dark pool clusters without guessing.

    Args:
        tickers (list[str]): List of ticker symbols.

    Returns:
        str: Formatted table of current prices, or a note if unavailable.
    """
    import yfinance as yf

    tickers_upper = [t.upper() for t in tickers]
    if not tickers_upper:
        return "(no tickers)"

    rows: list[str] = []
    for sym in tickers_upper:
        try:
            fi = yf.Ticker(sym).fast_info
            price = float(fi.last_price) if fi.last_price is not None else None
            prev_close = float(fi.previous_close) if fi.previous_close is not None else None
            if price is not None:
                change_pct = ((price - prev_close) / prev_close * 100) if prev_close else None
                change_str = (
                    f"  ({change_pct:+.2f}% vs prev close)" if change_pct is not None else ""
                )
                rows.append(f"  {sym:<8}  ${price:.2f}{change_str}")
            else:
                rows.append(f"  {sym:<8}  (price unavailable)")
        except Exception as exc:
            logger.warning("fast_info failed for %s: %s", sym, exc)
            rows.append(f"  {sym:<8}  (price fetch error)")

    if not rows:
        return "(price data unavailable)"
    return "\n".join(rows)


# ---------------------------------------------------------------------------
# Analysis runs context — recent Gemini/AI verdicts for portfolio tickers
# ---------------------------------------------------------------------------


def get_analysis_context(tickers: list[str], limit_per_ticker: int = 3) -> str:
    """Fetches the most recent AnalysisRun records for the given tickers.

    Deferred Django import — safe to call only after Django setup.

    Args:
        tickers (list[str]): List of ticker symbols.
        limit_per_ticker (int): Max number of recent runs to include per ticker.

    Returns:
        str: Formatted text block of recent analysis summaries.
    """
    from apps.analysis.models import AnalysisRun

    tickers_upper = [t.upper() for t in tickers]
    runs = (
        AnalysisRun.objects.filter(
            ticker__in=tickers_upper,
            status=AnalysisRun.STATUS_DONE,
            ai_interpretation__isnull=False,
        )
        .exclude(ai_interpretation="")
        .order_by("ticker", "-run_at")
    )

    grouped: dict[str, list] = {t: [] for t in tickers_upper}
    for run in runs:
        bucket = grouped.get(run.ticker.upper(), [])
        if len(bucket) < limit_per_ticker:
            bucket.append(run)
            grouped[run.ticker.upper()] = bucket

    sections: list[str] = []
    for ticker in tickers_upper:
        ticker_runs = grouped.get(ticker, [])
        if not ticker_runs:
            sections.append(f"### {ticker}\n(no previous AI analysis found)")
            continue
        for run in ticker_runs:
            date_str = run.run_at.strftime("%Y-%m-%d")
            # Truncate interpretation to 2000 chars to keep prompt size bounded
            interpretation = (run.ai_interpretation or "").strip()
            if len(interpretation) > 2000:
                interpretation = interpretation[:2000] + "…"
            sections.append(f"### {ticker} — {date_str} (mode: {run.mode})\n{interpretation}")

    if not sections:
        return "(no previous AI analysis available for portfolio tickers)"
    return "\n\n".join(sections)


# ---------------------------------------------------------------------------
# System prompt assembly
# ---------------------------------------------------------------------------


def build_system_prompt(
    portfolio_positions: list[dict],
    tickers: list[str],
    extra_tickers: list[str] | None = None,
    cross_context: str = "",
) -> str:
    """Assembles the full system prompt with live data context injected.

    Fetches lake data, VAP/POC, and analysis runs for the given tickers
    and formats them into the system prompt template.

    Args:
        portfolio_positions (list[dict]): List of position dicts with keys:
            ticker, quantity, avg_cost, position_type, opened_at, notes,
            option_type, option_strike, option_expiry.
        tickers (list[str]): Ticker symbols extracted from positions.
        extra_tickers (list[str] | None): Additional tickers the user wants
            analysed that are not in their portfolio. Defaults to None.
        cross_context (str): Formatted cross-domain context section from
            ``cross_chat_context_service.format_cross_context_section()``.
            Empty string if no cross-context is available.

    Returns:
        str: Complete system prompt string ready for Claude.
    """
    extra_tickers = [t for t in (extra_tickers or []) if t]

    # Portfolio positions table
    if portfolio_positions:
        pos_header = f"{'ticker':<8} {'type':<6} {'qty':>10} {'avg_cost':>10} {'opened':>12} notes"
        pos_sep = "─" * 60
        pos_rows = []
        for p in portfolio_positions:
            base_row = (
                f"{p['ticker']:<8} {p['position_type']:<6} "
                f"{float(p['quantity']):>10.2f} "
                f"${float(p['avg_cost']):>9.2f} "
                f"{p['opened_at']!s:>12} "
                f"{p.get('notes', '')[:40]}"
            )
            for leg in p.get("option_legs", []):
                qty_sign = "+" if float(leg["quantity"]) > 0 else ""
                base_row += (
                    f"\n{'':8}  ↳ {leg['option_type'].upper():4} "
                    f"{qty_sign}{float(leg['quantity']):.0f}x  "
                    f"${float(leg['strike']):.2f}  exp {leg['expiry']}"
                )
            pos_rows.append(base_row)
        portfolio_context = f"{pos_header}\n{pos_sep}\n" + "\n".join(pos_rows)
    else:
        portfolio_context = (
            "(no positions on record — user can add positions via the Portfolio Manager)"
        )

    # Merge portfolio tickers + extra tickers (deduplicated, order-preserving)
    all_tickers: list[str] = list(dict.fromkeys(tickers + extra_tickers))

    lake_context = get_lake_context(all_tickers) if all_tickers else "(no tickers to query)"
    computed_summaries_context = (
        get_computed_summaries(all_tickers) if all_tickers else "(no tickers)"
    )
    volume_profile_context = (
        get_volume_profile_context(all_tickers) if all_tickers else "(no tickers)"
    )
    analysis_context = get_analysis_context(all_tickers) if all_tickers else "(no tickers)"
    current_prices_context = get_current_prices(all_tickers) if all_tickers else "(no tickers)"

    # OPEX context — same scepticism block logic as dark_pool_ai_service.py
    opex_ctx = get_opex_context(date.today().isoformat())
    if opex_ctx.get("is_current_week_opex"):
        opex_context = (
            "⚠ TODAY IS OPEX WEEK. Monthly options expiration is imminent. "
            "Dark pool volume and CVD metrics may be inflated by delta-hedging "
            "unwinds, index rebalancing, and pin-risk management. These flows are "
            "non-directional — they move volume without positional intent.\n"
            "Apply significant scepticism to raw volume figures and CVD aggregates. "
            "Focus on Block CVD vs Intraday CVD divergence: if Block CVD is flat "
            "while Intraday CVD spikes, the spike is likely mechanical hedging, not "
            "institutional positioning.\n"
        )
        if opex_ctx.get("is_quad_witching_near"):
            opex_context += (
                "🔔 QUAD WITCHING is within the position lifetime window. "
                "Expect elevated volatility from simultaneous expiry of index futures, "
                "index options, stock options, and stock futures.\n"
            )
    else:
        days_to = opex_ctx.get("days_to_monthly_opex")
        opex_date = opex_ctx.get("next_monthly_opex_date", "unknown")
        opex_context = f"Next monthly OpEx: {opex_date} ({days_to} days away). No OPEX distortion expected today."

    if extra_tickers:
        extra_tickers_context = (
            "The following tickers were requested for analysis by the user but are NOT "
            "part of their portfolio. Include dark pool data for them above.\n"
            "Tickers: " + ", ".join(extra_tickers)
        )
    else:
        extra_tickers_context = "(none)"

    return _SYSTEM_PROMPT_TEMPLATE.format(
        today=date.today().strftime("%Y-%m-%d"),
        portfolio_context=portfolio_context,
        computed_summaries_context=computed_summaries_context,
        lake_context=lake_context,
        volume_profile_context=volume_profile_context,
        analysis_context=analysis_context,
        extra_tickers_context=extra_tickers_context,
        current_prices_context=current_prices_context,
        opex_context=opex_context,
        # cross_context is intentionally blank here — it is injected as a separate
        # uncached block in stream_response() so cross-session summaries are always
        # fresh (never served from the Anthropic prompt cache).
        cross_context="",
    )


# ---------------------------------------------------------------------------
# Anthropic SDK streaming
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


async def stream_response(
    system_prompt: str,
    messages: list[dict],
    model_key: str = DEFAULT_MODEL,
    locale: str = "en",
    chart_blocks: list[dict] | None = None,
    attachment_blocks: list[dict] | None = None,
    cross_context: str = "",
    session_intent: dict | None = None,
) -> AsyncGenerator[str, None]:
    """Streams a Claude response for the given conversation messages.

    Opens an Anthropic streaming call and yields text delta chunks as they
    arrive. The last user message is optionally augmented with a Polish
    translation instruction when locale == 'pl'.

    When *chart_blocks* is provided (Anthropic-format image content blocks),
    they are prepended to the last user message's content so Claude can
    visually cross-reference the CVD/price charts with the numeric context
    already present in the system prompt.  Typically passed only on the first
    message of a new session to avoid redundant cost on follow-up turns.

    When *attachment_blocks* is provided (user-uploaded files: images or PDFs),
    they are appended after any chart blocks and before the text turn, so Claude
    can read and reason about the attached documents or screenshots alongside
    the portfolio context.

    Args:
        system_prompt (str): System prompt built by ``build_system_prompt()``.
            Does NOT include cross_context — that is handled via the
            ``cross_context`` parameter to stay outside the prompt cache.
        messages (list[dict]): Conversation history in Anthropic format
            [{“role”: “user”|“assistant”, “content”: str}, ...].
            The last message must have role “user”.
        model_key (str): 'sonnet' (default) or 'opus'.
        locale (str): 'en' (default) or 'pl' — appends Polish instruction.
        chart_blocks (list[dict] | None): Optional Anthropic image content
            blocks produced by ``build_chart_image_blocks()``.  When present,
            prepended to the last user turn so Claude can see the charts.
        attachment_blocks (list[dict] | None): Optional Anthropic content
            blocks produced by ``build_attachment_blocks()``.  When present,
            appended after chart blocks in the last user turn.
        cross_context (str): Formatted cross-domain context section from
            ``cross_chat_context_service.format_cross_context_section()``.
            Injected as a separate uncached system block so it is always fresh.
        session_intent (dict | None): Optional session intent collected from
            the SessionIntentModal at session start. Injected as an uncached
            dynamic block after cross_context so it guides Claude's opening
            response without polluting the prompt cache.

    Yields:
        str: Incremental text delta chunks from the model stream.

    Raises:
        RuntimeError: On missing API key, model error, or network failure.
    """
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY not set. Add it to .env to enable the portfolio assistant."
        )

    model_id = resolve_model(model_key)

    # Build the final message list, applying locale suffix and file/chart injection.
    messages_to_send = list(messages)
    # BP2: mark last assistant turn with cache_control so conversation history is
    # served from cache on every subsequent turn within the 5-minute TTL window.
    messages_to_send = _inject_bp2_to_history(messages_to_send)
    if messages_to_send and messages_to_send[-1]["role"] == "user":
        last = messages_to_send[-1]
        last_text: str = last["content"]

        if locale == "pl":
            last_text = last_text + _TRANSLATE_SUFFIX

        # Merge chart blocks and user attachment blocks — charts first, then attachments.
        all_extra_blocks: list[dict] = [*(chart_blocks or []), *(attachment_blocks or [])]

        if all_extra_blocks:
            # Convert last user turn to a multimodal content list:
            # [chart_block, ..., attachment_block, ..., text_block]
            messages_to_send[-1] = {
                "role": "user",
                "content": [
                    *all_extra_blocks,
                    {"type": "text", "text": last_text},
                ],
            }
        elif locale == "pl":
            messages_to_send[-1] = {"role": "user", "content": last_text}

    try:
        client = anthropic.AsyncAnthropic(api_key=api_key)

        # Block 1 (cached): the system prompt built from lake/portfolio data.
        # Stable within a session window — cached for up to 5 minutes by Anthropic.
        # Block 2 (uncached): cross_context from other domains (earnings/crypto).
        # Always injected fresh so cross-session summaries are never stale.
        # Block 3 (uncached): session intent from SessionIntentModal.
        # Per-session, always fresh — must not be served from cache.
        system_blocks: list[dict] = [
            {
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"},
            }
        ]
        if cross_context:
            system_blocks.append({"type": "text", "text": cross_context})
        intent_block = _build_intent_block(session_intent or {})
        if intent_block:
            system_blocks.append({"type": "text", "text": intent_block})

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
