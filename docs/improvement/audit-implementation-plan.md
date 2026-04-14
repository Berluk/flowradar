# FlowRadar — Analytical Accuracy Improvement Plan

> **Created:** 2026-04-14
> **Source:** Full audit of `whale_pool_feed.py`, Gemini/Claude prompts, and service layer.
> **Goal:** Improve analytical accuracy from ~65-70% to ~75-80% for investment decision support.

---

## Overview

This plan contains 8 implementation tasks derived from a rigorous audit of the
FlowRadar dark pool CVD engine, AI prompts, and service layer. Tasks are sorted
by impact on analytical accuracy (highest first). All tasks use existing data —
no paid external APIs or data sources required.

### Sprint grouping

| Sprint | Tasks | Theme |
|--------|-------|-------|
| Sprint 1 | Task 1, 2, 5 | CVD engine + lake schema changes (requires re-ingestion) |
| Sprint 2 | Task 3, 4, 8 | AI prompts + assistant improvements (no engine changes) |
| Sprint 3 | Task 6, 7 | Isolated refinements (no dependencies) |

### Re-ingestion note

Tasks 1, 2, and 5 modify `update_data_lake()` aggregation and lake schema.
After implementing all three, run a one-time re-ingestion of all CSVs from
`dark_pool_feed/` to rebuild the lake with the new columns. Backwards
compatibility is maintained via `OPTIONAL_COLS` defaults in `get_data_from_lake()`.

---

## Task 1 — Add `regime_score` to regime classifier

**Priority:** CRITICAL — largest single impact on AI accuracy
**Problem:** Current regime classifier is binary — `SWING ACCUMULATION` and
`SWING DISTRIBUTION` carry no intensity information. AI cannot distinguish
a marginal +500 share CVD signal from a massive +5M share accumulation.
A 15-session streak of +100 shares/day is labeled identically to 15 sessions
of +1M shares/day.

### Files to modify

| File | Function/section |
|------|-----------------|
| `whale_pool_feed.py` | `apply_institutional_regimes()` — add `Regime_Score` column |
| `whale_pool_feed.py` | `compute_flow_summary()` — add `regime_score` to return dict |
| `whale_pool_feed.py` | `analyze_quantamental_flow()` — print score in tear sheet |
| `services/gemini_service.py` | `_SYSTEM_PROMPT` — add `regime_score` to data legend |
| `services/portfolio_assistant_service.py` | `_SYSTEM_PROMPT_TEMPLATE` — add `regime_score` to data legend + computed summaries section |

### Implementation details

1. In `analyze_quantamental_flow()`, after computing `Rolling_20D_Weighted_CVD`,
   compute a normalised intensity score:

   ```python
   # ADV in shares (not dollars) for CVD normalisation
   adv_shares_20d = df["Public_Total_Vol"].rolling(window=20, min_periods=5).mean()
   # Regime score: how much CVD relative to normal daily volume (0.0–1.0)
   # 1% of ADV = maximum score (institutional flow is 1%+ of daily volume)
   raw_score = (df["Rolling_20D_Weighted_CVD"].abs() / (adv_shares_20d * 0.01)).clip(upper=1.0)
   df["Regime_Score"] = raw_score.fillna(0.0)
   ```

2. In `apply_institutional_regimes()`, accept `df` with `Regime_Score` already
   computed — no changes to the function itself (score is orthogonal to regime label).

3. In `compute_flow_summary()`, add to return dict:
   ```python
   "regime_score": round(float(df["Regime_Score"].iloc[-1]), 3),
   ```

4. In AI prompts (both Gemini and Claude), add to data legend:
   ```
   - `regime_score` — normalised intensity of the current regime (0.0–1.0).
     Measures how much CVD flow has occurred relative to the ticker's normal
     daily volume. 0.0 = negligible flow, 1.0 = extreme institutional activity
     (CVD >= 1% of 20-day average daily volume). A regime label of
     SWING ACCUMULATION with score 0.15 is marginal; with score 0.85 it is
     high-conviction. Always check the score before trusting the regime label.
   ```

### Tests

- `regime_score` = 0.0 when CVD is zero
- `regime_score` = 1.0 when CVD >= 1% of ADV
- Score scales proportionally between 0 and 1
- Score is present in `compute_flow_summary()` output
- Score is independent of regime direction (ACCUMULATION and DISTRIBUTION both produce positive scores)

---

## Task 2 — Split `DP_Whale_Trade_Count` into block vs APT

**Priority:** HIGH — whale count is inflated by VWAP settlement prints
**Problem:** `DP_Whale_Trade_Count` counts ALL prints >= $5M, including
`average_price_trade` (VWAP settlement mechanisms). APT prints have zero
directional intent — they are settlement artifacts. For tickers with heavy
APT activity (ETFs, SPY, QQQ), whale count is significantly inflated,
misleading the AI about institutional conviction.

### Files to modify

| File | Function/section |
|------|-----------------|
| `whale_pool_feed.py` | `update_data_lake()` step 7 — add two new aggregation columns |
| `whale_pool_feed.py` | `get_data_from_lake()` — add new columns to `OPTIONAL_COLS` |
| `whale_pool_feed.py` | `compute_flow_summary()` — add both counts to return dict |
| `whale_pool_feed.py` | `analyze_quantamental_flow()` — show split in tear sheet |
| `services/whale_main_service.py` | `build_history_snapshot()` — optionally add column |
| `services/gemini_service.py` | `_SYSTEM_PROMPT` — update data legend |
| `services/portfolio_assistant_service.py` | `_SYSTEM_PROMPT_TEMPLATE` — update data legend |

### Implementation details

1. In `update_data_lake()` step 7, add two new aggregation expressions:

   ```python
   # Whale block count: directional block prints >= $5M
   (
       (pl.col("stream") == "BLOCK") & (pl.col("trade_value") >= 5_000_000)
   ).sum().alias("DP_Whale_Block_Count"),

   # Whale APT count: VWAP settlement prints >= $5M (non-directional)
   (
       (pl.col("stream") == "NEUTRAL") & (pl.col("trade_value") >= 5_000_000)
   ).sum().alias("DP_Whale_APT_Count"),
   ```

2. Keep existing `DP_Whale_Trade_Count` as the sum of both (backwards compat).

3. In `get_data_from_lake()`, add to `OPTIONAL_COLS`:
   ```python
   "DP_Whale_Block_Count": 0,
   "DP_Whale_APT_Count": 0,
   ```

4. In `compute_flow_summary()`, add:
   ```python
   "whale_block_trades_20d": int(recent_20d["DP_Whale_Block_Count"].sum()),
   "whale_apt_trades_20d": int(recent_20d["DP_Whale_APT_Count"].sum()),
   ```

5. In AI prompts, update data legend:
   ```
   - `whale_trades_20d` — total count of dark pool prints >= $5M (includes both
     directional blocks and VWAP settlements).
   - `whale_block_trades_20d` — count of BLOCK prints >= $5M only (directional
     intent confirmed via price-vs-VWAP). This is the actionable whale metric.
   - `whale_apt_trades_20d` — count of average_price_trade (VWAP settlement)
     prints >= $5M. These are non-directional settlement mechanisms — high count
     indicates institutional activity but NOT directional conviction.
   ```

### Tests

- `DP_Whale_Block_Count` = 0 when no BLOCK prints >= $5M exist
- `DP_Whale_APT_Count` = 0 when no NEUTRAL prints >= $5M exist
- `DP_Whale_Trade_Count` = `DP_Whale_Block_Count` + `DP_Whale_APT_Count`
- Backwards compat: old lake files without new columns → defaults to 0

---

## Task 3 — Add OPEX context to portfolio assistant (Claude)

**Priority:** HIGH — analytical safety gap
**Problem:** Gemini dark pool service automatically detects OPEX week and injects
a scepticism block into the prompt. The portfolio assistant (Claude) has NO
equivalent mechanism. If a user asks Claude about positions during OPEX week,
Claude may give bullish/bearish calls based on inflated non-directional volume
without any OPEX caveat.

### Files to modify

| File | Function/section |
|------|-----------------|
| `services/portfolio_assistant_service.py` | `_SYSTEM_PROMPT_TEMPLATE` — add `{opex_context}` placeholder |
| `services/portfolio_assistant_service.py` | `build_system_prompt()` — compute and inject OPEX context |

### Implementation details

1. Import `opex_calendar.get_opex_context` at the top of
   `portfolio_assistant_service.py`.

2. In `build_system_prompt()`, compute OPEX context:
   ```python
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
   ```

3. Add `{opex_context}` placeholder to `_SYSTEM_PROMPT_TEMPLATE`, immediately
   after the `{current_prices_context}` section:
   ```
   ## OPEX calendar context:
   {opex_context}
   ```

4. Pass `opex_context=opex_context` to the `.format()` call.

### Tests

- `build_system_prompt()` output contains "OPEX WEEK" string when today is OPEX week
- `build_system_prompt()` output contains "No OPEX distortion" on normal days
- Quad Witching flag appears when applicable
- No crash when `get_opex_context` returns empty/None fields

---

## Task 4 — Increase analysis runs truncation from 600 → 2000 chars

**Priority:** MEDIUM — Claude sees incomplete Gemini analyses
**Problem:** `get_analysis_context()` truncates `ai_interpretation` to 600 chars
(~80 words). Gemini outputs are typically 2000-4000 chars. The truncation cuts off
the conclusion, Invalidation/Confirmation block, and conviction score — the most
valuable parts of the analysis.

### Files to modify

| File | Function/section |
|------|-----------------|
| `services/portfolio_assistant_service.py` | `get_analysis_context()` — change truncation limit |

### Implementation details

1. Change the truncation limit from 600 to 2000:
   ```python
   if len(interpretation) > 2000:
       interpretation = interpretation[:2000] + "…"
   ```

2. That's it. Simple change, significant impact on Claude's context quality.

### Tests

- Interpretation of 3000 chars is truncated to 2000 + "…"
- Interpretation of 1500 chars is preserved in full
- Interpretation of 600 chars is preserved in full (regression check)

---

## Task 5 — Add `block_trade_count` per session to lake

**Priority:** MEDIUM — distinguishes program trades from multi-manager accumulation
**Problem:** Current lake stores block VOLUME but not block COUNT. One block of
5M shares is a single program trade; 50 blocks of 100k shares each is multi-manager
accumulation. These are fundamentally different institutional patterns, but the
current schema cannot distinguish them.

### Files to modify

| File | Function/section |
|------|-----------------|
| `whale_pool_feed.py` | `update_data_lake()` step 7 — add `DP_Block_Trade_Count` agg |
| `whale_pool_feed.py` | `get_data_from_lake()` — add to `OPTIONAL_COLS` |
| `whale_pool_feed.py` | `compute_flow_summary()` — add `block_trade_count_20d` |
| `whale_pool_feed.py` | `analyze_quantamental_flow()` — show in tear sheet |
| `services/whale_main_service.py` | `build_history_snapshot()` — add column |
| `services/portfolio_assistant_service.py` | `get_lake_context()` — add column |
| `services/gemini_service.py` | `_SYSTEM_PROMPT` — update data legend |
| `services/portfolio_assistant_service.py` | `_SYSTEM_PROMPT_TEMPLATE` — update data legend |

### Implementation details

1. In `update_data_lake()` step 7, add aggregation:
   ```python
   # Count of individual block prints with confirmed direction
   (
       (pl.col("stream") == "BLOCK") & pl.col("dir_block").is_not_null()
   ).sum().alias("DP_Block_Trade_Count"),
   ```

2. In `get_data_from_lake()`, add to `OPTIONAL_COLS`:
   ```python
   "DP_Block_Trade_Count": 0,
   ```

3. In `compute_flow_summary()`, add to return dict:
   ```python
   "block_trade_count_20d": int(recent_20d["DP_Block_Trade_Count"].sum()),
   ```

4. In `build_history_snapshot()` and `get_lake_context()`, add `DP_Block_Trade_Count`
   to the select list and formatted table output as `blk_cnt` column.

5. In AI prompts, add to data legend:
   ```
   - `block_trade_count_20d` — number of individual block prints with confirmed
     direction over 20 sessions. Compare with `block_buy_vol_20d` + `block_sell_vol_20d`
     to assess average block size. Few large blocks = program trade / forced execution.
     Many small blocks = deliberate multi-session accumulation/distribution campaign.
   ```

### Tests

- `DP_Block_Trade_Count` = 0 when no BLOCK prints exist
- Count matches expected number of block prints in test CSV
- Backwards compat: old lake without column → defaults to 0
- Present in `compute_flow_summary()` output

---

## Task 6 — Adaptive bucket size in Volume Profile

**Priority:** MEDIUM — $1 bucket is too coarse/fine depending on stock price
**Problem:** Fixed $1 bucket width means a $500 stock has 500 buckets (too many,
dilutes signal) while a $15 stock has only 15 (too few, loses resolution).

### Files to modify

| File | Function/section |
|------|-----------------|
| `services/volume_profile_service.py` | `_compute()` — add auto-bucket logic |
| `services/volume_profile_service.py` | `get_volume_profile()` — pass through auto |
| `apps/lake/views.py` (or wherever VP API view is) | Accept `bucket=auto` param |

### Implementation details

1. In `_compute()`, add auto-bucket calculation at the top of the function body:
   ```python
   if bucket == 0:  # 0 = auto mode
       # Read last price from the filtered data
       prices = df_filtered["price"].cast(pl.Float64)
       if prices.len() > 0:
           last_price = float(prices.tail(1).item())
           # 0.5% of price, minimum $0.50, rounded to nearest $0.25
           bucket = max(0.50, round(last_price * 0.005 * 4) / 4)
       else:
           bucket = 1.0  # fallback
   ```

2. Update `_VALID_BUCKETS` to include `0.0` (auto):
   ```python
   _VALID_BUCKETS: frozenset[float] = frozenset({0.0, 0.5, 1.0, 2.0})
   ```

3. In the API view, accept `bucket=auto` query param → map to `0.0`.
   Default bucket should change from `1.0` to `0.0` (auto).

4. The portfolio assistant's `get_volume_profile_context()` already passes
   `bucket=1.0` — change to `bucket=0.0` for auto.

### Tests

- Stock at $500 → auto bucket ≈ $2.50
- Stock at $100 → auto bucket ≈ $0.50 (floor)
- Stock at $15 → auto bucket = $0.50 (floor)
- Explicit bucket override (0.5, 1.0, 2.0) still works
- `bucket=0` triggers auto mode

---

## Task 7 — Add EMA-based CVD momentum indicator

**Priority:** LOW — nice-to-have, improves responsiveness
**Problem:** Rolling 5D and 20D CVD (SMA) gives equal weight to all sessions in
the window. Session from 20 days ago contributes identically to yesterday's session.
An EMA decay would better capture "what institutions are doing NOW" vs historical.

### Files to modify

| File | Function/section |
|------|-----------------|
| `whale_pool_feed.py` | `compute_flow_summary()` — add EMA CVD metric |
| `whale_pool_feed.py` | `analyze_quantamental_flow()` — add EMA CVD to tear sheet |
| `services/gemini_service.py` | `_SYSTEM_PROMPT` — add to data legend |
| `services/portfolio_assistant_service.py` | `_SYSTEM_PROMPT_TEMPLATE` — add to data legend |

### Implementation details

1. In both `compute_flow_summary()` and `analyze_quantamental_flow()`, add:
   ```python
   df["EMA_10D_CVD"] = df["DP_Weighted_Net_CVD"].ewm(span=10, adjust=False).mean()
   ```

2. In `compute_flow_summary()`, add to return dict:
   ```python
   "cvd_ema_10d": round(float(df["EMA_10D_CVD"].iloc[-1]), 0),
   ```

3. In AI prompts, add to data legend:
   ```
   - `cvd_ema_10d` — exponentially-weighted 10-session CVD momentum. Gives ~2×
     more weight to the last 5 sessions compared to sessions 6-10. When
     `cvd_ema_10d` diverges from `cvd_combined_20d`, institutions may be
     changing direction — the EMA catches the shift earlier than the 20D SMA.
   ```

4. Do NOT replace existing Rolling 5D/20D — EMA supplements them.

### Tests

- EMA responds faster to CVD direction changes than 20D SMA
- EMA = 0 when all daily CVD = 0
- EMA output is present in `compute_flow_summary()` return dict
- No regression in existing Rolling 5D/20D calculations

---

## Task 8 — Add intraday CVD bullish bias disclaimer to AI prompts

**Priority:** LOW — minimal effort, 1-2 sentences
**Problem:** Sub-penny price improvement (~60-70% of DP volume) mechanically
routes prints $0.0001 above the bid. Lee-Ready classifies these as buy-side,
creating a systematic mild bullish bias in intraday CVD. The AI models don't
know about this asymmetry.

### Files to modify

| File | Section |
|------|---------|
| `services/gemini_service.py` | `_SYSTEM_PROMPT` — section "1. Two CVD streams" |
| `services/portfolio_assistant_service.py` | `_SYSTEM_PROMPT_TEMPLATE` — section "1. Two CVD streams" |

### Implementation details

1. In both prompts, append the following paragraph after the existing Intraday CVD
   description in the "Two CVD streams" section:

   ```
   **Known limitation — intraday CVD bullish bias:** Sub-penny price improvement
   (~60-70% of dark pool volume) mechanically routes prints $0.0001 above the bid.
   Lee-Ready classifies these as buy-side, creating a systematic mild bullish bias
   in intraday CVD. The 0.4× weight partially mitigates this, but intraday CVD
   in isolation overstates buy-side pressure by an estimated 15-20%. Block CVD
   is not affected by this bias. When intraday CVD and block CVD disagree,
   always favour block CVD as the higher-fidelity signal.
   ```

2. No logic changes — prompt text only.

### Tests

- None required (copy change, not logic)
- Verify the text appears in system prompt output if you have prompt-rendering tests

---

## Checklist for re-ingestion after Sprint 1

After completing Tasks 1, 2, and 5, the lake schema has new columns:
- `DP_Whale_Block_Count` (Task 2)
- `DP_Whale_APT_Count` (Task 2)
- `DP_Block_Trade_Count` (Task 5)

Run full re-ingestion:
```bash
# From project root, with venv activated
python -c "
import whale_pool_feed as w
import glob, os

csvs = sorted(glob.glob('dark_pool_feed/dp-eod-report-*.csv'))
print(f'Re-ingesting {len(csvs)} CSVs...')

# Remove existing lake to force clean rebuild
if os.path.exists('whale_pool_lake.parquet'):
    os.rename('whale_pool_lake.parquet', 'whale_pool_lake.parquet.pre-audit-backup')

for csv in csvs:
    w.update_data_lake(csv)

print('Done. Run lake_integrity.py to verify.')
"
```

**Important:** This re-ingests the MAIN lake only. The invariant requires all 3
lakes to be updated together. Use `services/lake_ingestion.py → stream_all_lakes()`
instead if the other feed engines (legacy, beta) also need schema updates.
`Regime_Score` from Task 1 does NOT require re-ingestion — it is computed at
analysis time, not stored in the lake.
