# Red Team Audit — Dark Pool CVD Swing Model

**Date:** 2026-04-09
**Scope:** `whale_pool_feed.py` — market microstructure, statistics, institutional psychology
**Perspective:** Lead Quantitative Researcher, HFT firm (NYSE/NASDAQ)

---

## Executive Summary

The architecture is significantly above amateur-hour. Tiered CVD storage, dynamic ADV-based noise floors, and the dual-stream separation are genuine alpha-preserving design choices. That said, **seven structural vulnerabilities** were found that will generate false signals — some fatal for a swing book.

---

## 1. BLOCK CVD DIRECTION — The `average_price_trade` Paradox

### What was done right
`average_price_trade` correctly moved to `NEUTRAL_VOL_ONLY` — price ≈ VWAP by construction, so direction is undefined.

### What will destroy you
`contingent_trade` and `derivative_priced` are still in the BLOCK stream, and their direction is classified via `price > daily_vwap`. This has a fatal flaw:

The daily VWAP is computed from **intraday dark pool prints only** (lines 214–225 in `whale_pool_feed.py`):

```python
vwap = (
    df_raw.filter(pl.col("stream") == "INTRADAY")
    .group_by(["ticker", "date"]).agg(...)
)
```

This is **dark pool VWAP**, not consolidated tape VWAP. Dark pool prints are a biased sample of total flow — they skew toward midpoint and passive fills. The VWAP is systematically lower than true consolidated VWAP on up days and higher on down days, because aggressive lit-market prints that push price are excluded.

**Consequence:** On a +2% up day, the DP-only VWAP lags consolidated VWAP. Block prints at the real VWAP get classified as `BUY_SIDE` (price > low_vwap) when they're actually neutral. **This creates a systematic bullish bias in DP_CVD_Block on up-trending days and bearish bias on down-trending days.** The "block signal" partially just echoes the price trend — destroying the divergence signal being hunted.

### Patch
Compute VWAP from Yahoo Finance OHLCV as a proxy for consolidated VWAP:

$$VWAP_{consolidated} \approx \frac{High + Low + Close}{3}$$

This "typical price" is a well-known proxy that eliminates the dark-pool-only sample bias. Compare block price against this, not against DP-computed VWAP. It's imperfect but far less biased than a dark-pool-only VWAP.

---

## 2. LEE-READY ON EOD DATA — Fighting Ghosts

### The core problem
Lee-Ready (1991) classifies trade direction by comparing trade price to NBBO midpoint. The original paper assumes **tick-by-tick sequential data** where the NBBO is contemporaneous with the trade.

The data here is **EOD aggregated**. The `nbbo_bid` and `nbbo_ask` in the CSV are snapshots — likely the NBBO **at the time of the print**, but there is no guarantee of temporal ordering within the day. Two prints at $100.05 might have had completely different NBBOs at 10:02 AM vs 3:47 PM. They are treated identically.

**Worse:** For dark pool prints specifically, the NBBO is the **reference price** (dark pools must execute at or within NBBO). This means dark pool trades mechanically cluster around the midpoint by regulation (Rule 606 / NMS). Lee-Ready will classify ~50% of trades as `dir_intraday = 0` (at midpoint), and the remaining directional signal is dominated by **which side of the midpoint the print happened to land on** — often determined by sub-penny price improvement, not by institutional intent.

The code confirms this — midpoint prints are counted as "passive volume":
```python
pl.when(
    (pl.col("stream") == "INTRADAY")
    & (pl.col("dir_intraday") == 0)
    & (pl.col("trade_value") >= TIER_HARD_FLOOR_USD)
)
.then(pl.col("size").cast(pl.Float64))
```

### What this means for P&L
On a typical day, ~60-70% of dark pool volume executes within the spread. Intraday CVD is built on the remaining 30-40% that lands at bid or ask — and even those are contaminated by sub-penny price improvement programs (retail wholesalers like Citadel/Virtu execute at-or-better-than NBBO specifically to appear as "buy side" when they're actually internalizing sell flow).

**Intraday CVD has substantially less signal-to-noise ratio than assumed.** The block CVD stream is doing most of the real work.

### Patch
1. **Weight intraday CVD lower in the combined signal.** Currently it's `DP_Weighted_Net_CVD = Intraday + Block` — equal weight. Consider:

$$CVD_{combined} = \alpha \cdot CVD_{intraday} + (1 - \alpha) \cdot CVD_{block}, \quad \alpha \in [0.3, 0.5]$$

Backtest α on the existing 42 sessions.

2. **Add a spread-width filter.** When `nbbo_ask - nbbo_bid` is very tight (< 1 cent), Lee-Ready direction is noise. Only trust directional classification when spread > median spread for that ticker.

---

## 3. OPEX / WITCHING FRIDAY CONTAMINATION — The Missing Calendar Filter

### The blind spot
The regime classifier and CVD computation have **zero awareness of options expiration**. On monthly OPEX (3rd Friday) and especially quarterly witching (March/June/Sep/Dec), dark pool volume spikes 40-80% due to:

- **Delta hedging unwinds** — Market makers who were short gamma all month aggressively hedge/unhedge via dark pools. This creates massive volume with **zero directional intent** — it's mechanical, not discretionary.
- **Pin risk management** — Near max-pain strikes, MMs execute large offsetting positions through dark pools to manage their book. This looks like "accumulation" or "distribution" in CVD but it's portfolio insurance, not a position build.
- **Index rebalancing** — ETF creation/redemption flows on quarterly rebalance dates route heavily through dark pools. Massive volume, zero alpha.

**The model will read OPEX week as "SWING ACCUMULATION" or "SWING DISTRIBUTION" based on which side of VWAP the hedging flow happened to land.** This is a false positive factory.

Note: `opex_calendar.py` exists in the repo — but it's never imported or referenced in `whale_pool_feed.py`.

### Quantified impact
Date range: 2026-02-02 → 2026-04-08 = ~45 sessions. Monthly OPEX hit on Feb 20, Mar 20, Apr 17. Quarterly witching was Mar 20. **At least 3-4 sessions (7-9% of the dataset) are contaminated by non-directional hedging flow** — and the surrounding days (T-2 to T+1 around OPEX) are also affected by gamma positioning adjustments.

### Patch
```python
# Proposed: OPEX dampening factor
# On OPEX ±1 day, scale CVD contribution by 0.3-0.5x
# On quarterly witching ±1 day, scale by 0.2x
# This preserves the data in the lake but reduces its weight in rolling windows
opex_weight = 1.0  # normal day
if is_opex_window(date):
    opex_weight = 0.3
elif is_quarterly_witching_window(date):
    opex_weight = 0.2
```

Apply this weight **at analysis time** (in `analyze_quantamental_flow`), not at ingestion — consistent with the design philosophy of not destroying lake data.

---

## 4. DIVERGENCE SIGNAL — Statistically Undefined

### Current divergence logic (lines 656–672):
```python
if price_change_20d < -1.0 and cvd_sum_20d > 0 and structural_cvd_20d > 0:
    print("⚠️  BULLISH DIVERGENCE: ...")
```

### Three problems

**A. The -1% threshold is arbitrary and not vol-adjusted.**
A -1% move on SPY (14% annualized vol) is a 0.8σ event. A -1% move on MARA (90% vol) is a 0.12σ event — barely noise. The fix:

$$\text{threshold} = k \cdot \sigma_{20D}, \quad k \in [-0.5, -1.0]$$

**B. No statistical significance test on CVD.**
"CVD > 0" could be +1 share or +10M shares. CVD is not normalized by its own historical distribution. A CVD of +50,000 shares on AAPL (200M daily vol) is meaningless. On a micro-cap with 500K daily vol, it's a thesis.

Normalize:

$$z_{CVD} = \frac{CVD_{20D} - \mu_{CVD,60D}}{\sigma_{CVD,60D}}$$

Fire the divergence signal only when $z_{CVD} > 1.5$ and $z_{price} < -1.0$.

**C. No base rate analysis.**
How often does the "bullish divergence" signal fire? If it fires on 30% of all 20D windows, it has no edge — it's just describing normal market noise. Required check:

$$P(\text{price up next 20D} \mid \text{bullish divergence}) \quad \text{vs} \quad P(\text{price up next 20D} \mid \text{no signal})$$

The beta engine's `validate_cvd_predictiveness()` computes Spearman correlation on block CVD — extend this to the divergence signal specifically.

---

## 5. DOMINANCE RATIO — DENOMINATOR PROBLEM

### Current formula (line 546):
```python
df["DP_Dominance_Pct"] = (df["DP_Total_Vol_Raw"] / df["Public_Total_Vol"]) * 100
```

### The issue
`Public_Total_Vol` is Yahoo Finance volume = **consolidated tape volume** (lit exchanges + dark pools + TRF). Dark pool volume is already **included** in Yahoo's number. The dominance ratio is:

$$Dom = \frac{V_{DP}}{V_{DP} + V_{lit}} \quad \checkmark$$

This is mathematically correct (noted in the code comment). **However**, `DP_Total_Vol_Raw` is only the volume from **the CSV data source** — it's not total dark pool volume. It's the subset the data provider reports. Different ATS venues have different reporting. The numerator is a sample of dark pool volume, while the denominator is total consolidated volume.

**Consequence:** The "dominance" metric is really "data-provider's reported DP share." Day-to-day fluctuations in this ratio may reflect **changes in which venues reported** or **latency in TRF reporting**, not actual changes in institutional dark pool activity.

### When this kills you
If the data provider adds a new ATS venue mid-dataset, dominance jumps overnight — false regime change signal. If a venue has reporting issues for 2 days, dominance drops — false distribution signal.

### Patch
Use dominance as a **relative** metric, not absolute. Replace the fixed `min_dom` threshold with a z-score:

$$z_{dom} = \frac{Dom_t - \overline{Dom}_{60D}}{\sigma_{Dom,60D}}$$

The existing `Dynamic_Dom_Threshold` (90% of 30D average) partially addresses this, but 30D is too short — a single OPEX week distorts the average. Use 60D minimum.

---

## 6. SPOOFING / WASH TRADING BLINDNESS

### What the model is missing entirely
The model has **no defense against spoofed or manipulated dark pool prints**. Specific attack vectors:

**A. Late/corrected prints.** The `.C` (cancel) filter works, but corrected prints that arrive the next day create phantom volume on the wrong date. Dedup uses `keep="last"` on `[ticker, date]` — this handles duplicate lake rows but not duplicate **trades within a single day's CSV**.

**B. Closing cross contamination.** The NYSE/NASDAQ closing auction (4:00 PM) generates massive volume at the close price. Some of this routes through dark pools as "closing cross" prints. These are non-directional (auction-matched) but Lee-Ready will classify them as directional based on close-vs-midpoint. On days where close is above VWAP, all closing cross volume gets tagged as BUY — amplifying the block CVD trend-echo problem from Point 1.

**C. Self-matching / wash prints.** Some broker-dealers internalize both sides of a trade and report it as dark pool volume. The volume is real in the TRF sense but has zero directional information. This can't be filtered from EOD data, but it should be known that it inflates `DP_Total_Vol_Raw` without adding signal.

### Partial patch
Add a **closing-hour filter**. If the CSV has timestamps (even approximate), exclude or down-weight prints in the last 15 minutes (3:45-4:00 PM). If no timestamps: accept this as a known limitation and document it in the regime confidence scoring.

---

## 7. REGIME STREAK — SURVIVORSHIP BIAS IN SMALL SAMPLES

### Current streak logic:
```python
regime_series = df["Swing_Regime"].values[::-1]
_diff_mask = np.not_equal(regime_series, current_regime)
regime_streak = int(np.argmax(_diff_mask)) if bool(_diff_mask.any()) else len(regime_series)
```

With only **42 sessions** in the lake, a "streak of 10 sessions" covers 24% of the entire dataset. This is not statistically meaningful for a regime classification. It is impossible to distinguish between:
- Genuine institutional accumulation over 2 weeks
- A 2-week period where VWAP-bias and OPEX contamination happened to align

### Minimum viable dataset
For a 5D/20D rolling window regime model, **at minimum 250 sessions (1 year)** are needed for statistical power. At 42 sessions, the 20D window has exactly 2.1 independent samples. Any backtest on this dataset has a confidence interval wider than the signal itself.

**This is not a code fix — it's a fundamental constraint.** Document it, and do not trust regime classifications until 6+ months of data are accumulated.

---

## Summary — Priority-Ranked Fixes

| # | Vulnerability | Severity | Fix Complexity | Impact on False Positives |
|---|---|---|---|---|
| 1 | DP-only VWAP biases Block CVD | **CRITICAL** | Low — use HLC/3 from Yahoo | Eliminates trend-echo in core signal |
| 3 | OPEX/witching unfiltered | **HIGH** | Low — `opex_calendar.py` already exists | Removes 7-9% contaminated sessions |
| 4 | Divergence thresholds not vol-adjusted | **HIGH** | Medium — add z-score normalization | Eliminates false divergences on high-beta names |
| 2 | Lee-Ready on EOD dark pool data is weak | **MEDIUM** | Low — weight intraday CVD at 0.3-0.5x | Reduces noise in combined CVD |
| 5 | Dominance ratio = sample artifact | **MEDIUM** | Low — switch to 60D z-score | Prevents false regime triggers from data coverage changes |
| 6 | Closing cross / late prints | **LOW** | Hard — needs timestamp data | Accept as known limitation |
| 7 | 42-session sample size | **LOW** | None — time solves this | Don't overtrust until 250+ sessions |

Fixes 1 and 3 are highest ROI — minimal code changes, maximum false-positive reduction. Start there.
