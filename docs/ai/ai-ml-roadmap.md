# FlowRadar — AI/ML Roadmap

**Date:** 2026-04-04
**Status:** Planned

> **Context:** FlowRadar currently uses Gemini API for AI interpretation of dark pool and OI signals.
> The user provides a ticker; the system computes flow metrics and sends them to the model for analysis.
> This document covers the future AI/ML evolution of the platform after the foundation
> (feedback loop + data collection) is operational.
>
> **What we are building now (foundation — not covered here):**
>
> - `AnalysisFeedback` Django model to capture each analysis + ex-post forward returns
> - yfinance cron job that auto-fills `forward_5d / forward_10d / forward_20d` and `was_correct`
> - Local LLM (Ollama) as a cost-reduction layer for simple/clear signals

---

## Why This Matters

FlowRadar generates trading signals used with **real money**. The current Gemini-based AI layer
has three structural weaknesses that will compound as the platform grows:

| Weakness | Impact |
| --- | --- |
| No memory — every call starts fresh | Model cannot learn from which signals worked |
| Context is a JSON snapshot — no time-series awareness | Model cannot see how a regime evolved |
| Per-token cost at scale | Hundreds of USD/month at active usage |
| Non-deterministic — same ticker, different verdict | Hard to audit or compare analyses over time |

The roadmap below addresses each of these weaknesses in sequence,
gated on having enough labeled data to do it responsibly.

---

## Foundation (Current — Building Now)

Before any ML model can be trained, the labeled dataset must exist.
These items are prerequisite to everything below and are being implemented now:

1. **`AnalysisFeedback` model** — records every analysis: ticker, date, regime, signal strength, and AI verdict
2. **yfinance backfill cron** — after 5/10/20 sessions, fetches price change and marks `was_correct`
3. **Local LLM routing** (Ollama) — routes clear-signal cases away from Gemini to reduce token burn

---

## Phase 2 — Signal Confidence Scorer

**Prerequisite:** ≥ 6 months of `AnalysisFeedback` data (~130 sessions, ~3 000–8 000 labeled pairs)

### What it is

A lightweight ML model (XGBoost or LightGBM) trained on lake features + feedback labels.
For a given ticker and date it outputs a **confidence score (0–100)** indicating
how much historical evidence supports the current dark pool regime signal.

This is **not** a price prediction model. It answers:
> "Given dark pool features that look like this, how often was the regime signal correct in the past?"

### Input features

| Feature | Source |
| --- | --- |
| `cvd_block_trend_slope` | Rolling slope of `DP_CVD_Block` over last N sessions |
| `whale_count_zscore` | Z-score of `DP_Whale_Trade_Count` vs ticker's own history |
| `block_buy_sell_ratio` | `DP_Block_Buy_Vol / DP_Block_Sell_Vol` |
| `passive_vol_pct` | `DP_Weighted_Passive_Vol / DP_Total_Vol_Raw` |
| `regime_streak` | Consecutive sessions in the current regime |
| `intraday_vs_block_divergence` | Sign divergence between `DP_CVD_Intraday` and `DP_CVD_Block` |
| `high_tier_dominance` | `DP_CVD_Intraday_t5m_10m + t10m_25m + t25m_plus` share of total intraday CVD |
| `dp_dominance_delta` | 5-day dominance vs 20-day dominance |

### Label

```text
was_correct (bool) — from AnalysisFeedback
    True  → regime was ACCUMULATION and forward_10d > 0
            OR regime was DISTRIBUTION and forward_10d < 0
    False → directional call was wrong
```

### Output integration

The scorer runs **before** the LLM call. Its output is injected into the AI prompt:

```text
Signal confidence: 73/100
Based on 47 historical setups with similar dark pool features,
the ACCUMULATION regime was correct 73% of the time (forward 10-session return).
```

This gives the LLM a data-driven anchor instead of relying purely on heuristics.

### Infrastructure

- Trained model serialised to `models/signal_scorer_v1.joblib`
- Retrained monthly via Django management command `train_signal_scorer`
- No GPU required — XGBoost on CPU trains in < 5 minutes
- Inference: < 1ms per ticker

---

## Phase 3 — Full ML-Augmented Analysis Pipeline

**Prerequisite:** ≥ 12 months of labeled data (~250 sessions), Phase 2 scorer operational

### Architecture

```text
User → ticker
           │
           ▼
   compute_flow_summary()       ← unchanged dark pool engine
           │
           ▼
   Signal Confidence Scorer     ← Phase 2: score + historical match count
           │
    ┌──────┴───────┐
    │ score < 40   │ score 40-70     │ score > 70
    │ (weak)       │ (moderate)      │ (strong)
    ▼              ▼                 ▼
  Local LLM    Local LLM         Gemini Pro
  (flag as     (standard         (deep-dive
   low signal)  analysis)         analysis)
           │              │                 │
           └──────────────┴─────────────────┘
                          │
                          ▼
                AnalysisFeedback.save()   ← always record for future training
                          │
                          ▼
                   Response to user
```

### What this achieves

| Metric | Current | Phase 3 |
| --- | --- | --- |
| Gemini calls | 100% of analyses | ~20-30% (complex/high-confidence only) |
| AI context quality | JSON snapshot | JSON + scorer context + regime history |
| Determinism | Low (temperature 0.4) | Higher — scorer anchors the LLM |
| Cost | High (all tokens to Gemini) | ~70-80% lower |
| Feedback into model | None | Continuous — every analysis improves scorer |

### Regime memory

The Local LLM (or Gemini) will receive not just the current snapshot but a structured
regime history summary generated from `AnalysisFeedback`:

```text
Previous 5 analyses for SPY:
  2026-10-01 | ACCUMULATION | score: 68 | forward_10d: +3.2% | was_correct: True
  2026-10-08 | ACCUMULATION | score: 71 | forward_10d: +1.1% | was_correct: True
  2026-10-15 | NEUTRAL      | score: 41 | forward_10d: -0.4% | —
  2026-10-22 | DISTRIBUTION | score: 77 | forward_10d: -4.8% | was_correct: True
  2026-10-29 | DISTRIBUTION | score: 82 | forward_10d: ?      | pending
```

This is the "time-series awareness" that the current system completely lacks.

---

## Phase 4 — Specialised Model (Optional, Long-Horizon)

**Prerequisite:** ≥ 24 months of data, Phase 3 operational and validated

This phase is intentionally vague — the specific approach depends on what Phase 2 and 3 reveal
about where the remaining signal quality gaps are.

**Candidate directions:**

| Option | When it makes sense |
| --- | --- |
| Fine-tune a small LLM (e.g. Mistral 7B) on FlowRadar analysis pairs | If Local LLM quality is consistently below Gemini and we have 1000+ labeled good analyses |
| Sequence model (LSTM / Transformer) on raw CVD time series | If the scorer reveals that time-series patterns matter more than cross-sectional features |
| Regime classifier with macro features (VIX, sector rotation) | If mis-signals cluster around macro events (OPEX, FOMC, earnings) |

**Constraint that will not change:** No model trained on synthetic or backfill-free data
will be used as a primary signal for real-money positions. Ground truth only.

---

## Data Requirements Summary

| Phase | Minimum sessions | Minimum labeled pairs | Est. calendar time |
| --- | --- | --- | --- |
| Foundation (now) | 42 (current) | 0 | — |
| Phase 2 | 130 | ~3 000 | 6 months from data collection start |
| Phase 3 | 250 | ~8 000 | 12 months |
| Phase 4 | 500+ | ~20 000+ | 24 months |

---

## Risk Register

| Risk | Mitigation |
| --- | --- |
| Overfit scorer on limited data | Strict train/test split by date; never shuffle time series |
| Feedback loop corrupts if yfinance data is stale/missing | Cron validates data freshness; `was_correct` only set if price data is confirmed |
| Local LLM quality degrades trust in the platform | A/B compare Local LLM vs Gemini verdicts on same inputs before full rollout |
| Synthetic data temptation | Hard rule: no synthetic price or volume data in training pipeline — ever |
| Model staleness — market regime changes | Monthly retraining; explicit model version logged in `AnalysisFeedback` |
