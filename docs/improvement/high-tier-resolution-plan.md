# High-Tier Resolution Plan

> **Created:** 2026-04-26
> **Status:** ✅ IMPLEMENTED 2026-04-26 — 390 tests passing, all tasks complete
> **Source:** Post-implementation review of the LATE_ASYNC guard and follow-up diagnosis of zeroed intraday CVD on high-liquidity names.
> **Goal:** Restore meaningful `DP_CVD_Intraday` signal for highly liquid large-cap names without weakening the dynamic ADV-based noise floor.

---

## Goal

Prevent the highest intraday CVD bucket from collapsing to zero for liquid large-cap names when the dynamic noise floor rises above `$5M`.

Target failure mode:

- The current highest intraday tier is a single open-ended bucket: `t5m_plus`
- Analysis includes or excludes a whole tier using only that tier's lower bound
- When `Dynamic_Noise_Floor_USD > 5_000_000`, the full `t5m_plus` bucket is excluded
- This zeroes `DP_CVD_Intraday` even when the bucket contains truly large prints far above the floor

Examples observed during diagnosis:

- `SPY`: noise floor around `$23M`, `cvd_intraday_20d = 0`
- `AAPL`: noise floor around `$5.5M`, `cvd_intraday_20d = 0`
- `MSFT`: noise floor around `$6.6M`, `cvd_intraday_20d = 0`
- `NVDA`: noise floor around `$14.2M`, `cvd_intraday_20d = 0`

## Root Cause

Current tier model in `whale_pool_feed.py` stores all prints above `$5M` in one bucket:

- `t5m_plus = [$5M, +inf)`

Current analysis logic includes a tier only when:

- `tier_lower_bound >= Dynamic_Noise_Floor_USD`

That rule is valid for closed ranges, but it loses too much information for an open-ended upper bucket.

Consequence:

- If floor = `$5.5M`, the full `t5m_plus` bucket is excluded even if it contains `$10M` or `$20M` prints
- If floor = `$23M`, the same bucket is excluded even if it contains `$30M` or `$50M` prints

This issue is not caused by the `LATE_ASYNC` patch. It is a separate analysis-layer resolution problem at the top of the tier ladder.

## Ship Decision

Split the current `t5m_plus` bucket into multiple higher-resolution buckets while keeping the existing dynamic noise-floor rule unchanged.

Recommended replacement:

- `t5m_10m = [$5M, $10M)`
- `t10m_25m = [$10M, $25M)`
- `t25m_plus = [$25M, +inf)`

Rationale:

- `AAPL`-like names with floor around `$5M` to `$7M` regain signal through `t10m_25m` and `t25m_plus`
- `SPY`-like names with floor around `$20M` to `$25M` regain signal only from the truly exceptional top bucket
- The existing analysis formula remains intact
- No change is required to regime math, noise floor math, or block-flow logic

## Scope

Included:

- Expand highest intraday tier resolution
- Expand highest late-async tier resolution to match intraday schema
- Update lake backfill compatibility for older parquet schemas
- Add focused regression tests around high-floor tickers
- Preserve current downstream API shape except for additive lake columns

Excluded:

- Lowering the dynamic noise floor
- Changing the ADV multiplier formula
- Modifying `LATE_ASYNC`
- Redesigning block CVD
- Replacing tier-based filtering with per-row filtering
- Updating Gemini or Claude prompts

## Design

### 1. Tier Boundary Update

Replace:

- `(5_000_000, float("inf"), "t5m_plus")`

With:

- `(5_000_000, 10_000_000, "t5m_10m")`
- `(10_000_000, 25_000_000, "t10m_25m")`
- `(25_000_000, float("inf"), "t25m_plus")`

This applies symmetrically to:

- `DP_CVD_Intraday_*`
- `DP_CVD_LateAsync_*`

### 2. Ingest Behavior

Keep stream classification unchanged:

- `EXCLUDE`
- `NEUTRAL`
- `BLOCK`
- `LATE_ASYNC`
- `INTRADAY`

Only the tier routing changes for rows with value `>= $5M`.

Rows in clean intraday stream go into one of:

- `DP_CVD_Intraday_t5m_10m`
- `DP_CVD_Intraday_t10m_25m`
- `DP_CVD_Intraday_t25m_plus`

Rows in late-async stream go into one of:

- `DP_CVD_LateAsync_t5m_10m`
- `DP_CVD_LateAsync_t10m_25m`
- `DP_CVD_LateAsync_t25m_plus`

### 3. Analysis Behavior

Do not change the filtering rule:

- keep `mask = tier_lower_bound >= Dynamic_Noise_Floor_USD`

Expected consequences:

- floor = `$5.5M`
  - `t5m_10m` excluded
  - `t10m_25m` included
  - `t25m_plus` included

- floor = `$14M`
  - `t5m_10m` excluded
  - `t10m_25m` excluded
  - `t25m_plus` included

- floor = `$23M`
  - `t5m_10m` excluded
  - `t10m_25m` excluded
  - `t25m_plus` included

This restores a principled signal path for very large prints without diluting the floor.

### 4. Backward Compatibility

Older lakes will not contain the new columns.

`get_data_from_lake()` must backfill missing columns to zero for:

- `DP_CVD_Intraday_t5m_10m`
- `DP_CVD_Intraday_t10m_25m`
- `DP_CVD_Intraday_t25m_plus`
- `DP_CVD_LateAsync_t5m_10m`
- `DP_CVD_LateAsync_t10m_25m`
- `DP_CVD_LateAsync_t25m_plus`

Old `t5m_plus` files are not semantically equivalent to the new split schema, so compatibility here means readable history, not exact reconstruction of upper-tier detail.

## Files To Modify

### Core

- `whale_pool_feed.py`
  - update `TIER_BOUNDARIES`
  - update ingest aggregation loops
  - update optional column backfill
  - ensure all analysis loops automatically pick up the new tier list

### Tests

- `tests/conftest.py`
  - add fixtures for synthetic high-value prints in the new top buckets

- `tests/main/test_whale_pool_feed.py`
  - add focused regression tests for high-floor tier selection
  - extend late-async tests to reflect the new upper-tier names where necessary

## Strict TDD Plan

### Phase 1. Red

Write tests first. Do not modify production code yet.

#### Test 1. Mid-High Whale Print Survives Above 5M Floor

Scenario:

- synthetic intraday trade lands in `$10M-$25M`
- synthetic analysis day has `Dynamic_Noise_Floor_USD` around `$5.5M`

Expected result:

- `DP_CVD_Intraday_t10m_25m` is positive in the lake
- filtered `DP_CVD_Intraday` includes that bucket
- `cvd_intraday_20d` is non-zero

Purpose:

- proves that a floor slightly above `$5M` no longer wipes all high-end signal

#### Test 2. Ultra-Whale Print Survives Above 20M Floor

Scenario:

- synthetic intraday trade lands in `$25M+`
- synthetic analysis day has `Dynamic_Noise_Floor_USD` around `$23M`

Expected result:

- `DP_CVD_Intraday_t25m_plus` is positive in the lake
- filtered `DP_CVD_Intraday` includes that bucket
- `cvd_intraday_20d` is non-zero

Purpose:

- proves that SPY-like floors still allow truly exceptional prints through

#### Test 3. 5M-10M Tier Is Correctly Excluded Above 5.5M Floor

Scenario:

- synthetic print lands in `$5M-$10M`
- floor is `$5.5M`

Expected result:

- `DP_CVD_Intraday_t5m_10m` is present in raw lake
- filtered intraday contribution from that tier is zero

Purpose:

- proves the new tier split still respects the floor

#### Test 4. Late Async High-Tier Rows Stay Out Of Clean Intraday

Scenario:

- same `$10M+` or `$25M+` print, but with `time = "11:00:00"`
- row is routed to `LATE_ASYNC`

Expected result:

- signed flow lands only in `DP_CVD_LateAsync_t10m_25m` or `DP_CVD_LateAsync_t25m_plus`
- matching clean `DP_CVD_Intraday_*` columns stay zero
- `DP_Total_Vol_Raw` still includes volume

Purpose:

- preserves the previous security boundary after the schema expansion

#### Test 5. Older Lakes Remain Readable

Scenario:

- load a parquet missing the new split columns

Expected result:

- `get_data_from_lake()` backfills all new columns to zero
- no crash in analysis

Purpose:

- keeps mixed-schema history readable

### Phase 2. Green

After tests fail for the intended reasons:

1. Update `TIER_BOUNDARIES`
2. Let existing aggregation loops create the new tier columns
3. Update late-async aggregation automatically through the same boundary list
4. Update `OPTIONAL_COLS` backfill in `get_data_from_lake()`
5. Adjust any test fixtures or expected column names

### Phase 3. Refactor

Only if all focused tests pass:

- remove duplicated expected-column lists in tests if they become noisy
- centralize top-tier fixture builders if repeated
- do not change behavior beyond the tested scope

## Proposed Test Fixtures

Add small, explicit fixtures rather than overloading old ones.

Recommended examples:

- `csv_intraday_t10m_25m_buy`
- `csv_intraday_t25m_plus_buy`
- `csv_late_async_t10m_25m_buy`
- `csv_late_async_t25m_plus_buy`

Each fixture should:

- use a realistic ask-side aggressive print
- set `time` explicitly
- make trade value deterministic by construction
- isolate one tier at a time

## Verification Sequence

1. Run only the new high-tier tests
2. Run the full `tests/main/test_whale_pool_feed.py`
3. Run diagnostics for:
   - `whale_pool_feed.py`
   - `tests/conftest.py`
   - `tests/main/test_whale_pool_feed.py`
4. Recompute spot checks for:
   - `SPY`
   - `AAPL`
   - `MSFT`
   - `NVDA`
5. Confirm:
   - `SPY` may still often be near zero if there are no `$25M+` prints
   - `AAPL` and `MSFT` should recover signal more often when `$10M+` prints exist
   - `LATE_ASYNC` still does not leak into clean intraday CVD

## Risks And Tradeoffs

### More Columns In Lake

Risk:

- wider parquet schema
- slightly more aggregation overhead

Assessment:

- acceptable
- blast radius is low because loops are already tier-driven

### Historical Comparability

Risk:

- old `t5m_plus` history is not directly comparable to the new split buckets

Mitigation:

- keep additive backward-compatible backfill for readability
- rebuild the lake when exact historical comparison of upper tiers matters

### SPY May Still Often Show Zero

Risk:

- user may expect `SPY` intraday CVD to always reappear

Reality:

- if `SPY` has no `$25M+` directional intraday prints after filtering, zero remains correct
- this plan restores resolution, not guaranteed non-zero output

## Recommendation

Ship this as a separate, focused fix after the late-async work.

Reason:

- it addresses a real analysis-layer defect
- it does not weaken the dynamic noise floor
- it preserves the current mental model of the pipeline
- it solves the specific information-loss problem at the top end of the tier ladder
