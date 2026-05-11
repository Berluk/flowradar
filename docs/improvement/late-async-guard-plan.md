# Late Async Guard Plan

## Goal

Prevent suspicious late or asynchronous prints from contaminating clean intraday dark-pool CVD while preserving their contribution to daily reported dark-pool volume.

Target failure mode:

- A trade executed materially earlier in the session is delivered into the EOD dark-pool feed and currently gets classified as fresh aggressive intraday accumulation or distribution.
- This can inflate `DP_Weighted_Net_CVD` and create a false close-of-session signal.

## Recommended Approach

Implement an additive ingest-layer guard in `whale_pool_feed.py`:

- Add a dedicated stream bucket: `LATE_ASYNC`
- Use the existing CSV `time` column as the per-row execution-time proxy
- Preserve `DP_Total_Vol_Raw`
- Store suspicious signed flow in separate late-async tier columns
- Keep `LATE_ASYNC` fully out of clean `INTRADAY` tiers and therefore out of `DP_Weighted_Net_CVD`

This addresses the false “aggressive accumulation at the close” scenario without discarding daily volume information.

## Scope

Included:

- Additive `LATE_ASYNC` stream classification
- Time-based guard derived from distance to regular-session close
- New lake columns for late-async signed flow
- Regression tests proving that stale midday prints do not affect closing weighted CVD

Excluded:

- Expanding `EXCLUDE_ALWAYS` with more hardcoded flag strings
- Redesigning block-flow logic
- Changing downstream regime formulas
- Introducing new source columns not already present in the feed

## Assumptions

Current feed limitations:

- The raw CSV exposes `time`, but not a second row-level `report_time`
- Therefore, the first implementation uses `time` as the best available proxy for execution time
- “Reported at 15:59:59” is modeled operationally as a suspicious EOD-arriving row whose embedded trade time is materially earlier than the close

If the feed later exposes both execution and report timestamps, the same `LATE_ASYNC` bucket can be retained and the predicate can be upgraded from a close-distance heuristic to a direct time-delta rule.

## Design

### 1. New Classification Bucket

Current stream model:

- `EXCLUDE`
- `NEUTRAL`
- `BLOCK`
- `INTRADAY`

Proposed addition:

- `LATE_ASYNC`

Intent:

- Suspicious prints remain in the lake
- They contribute to raw daily volume
- They do not contaminate clean intraday directional flow

### 2. Time-Based Guard

Add explicit close-time constants in `whale_pool_feed.py`:

- `REGULAR_SESSION_CLOSE_SECONDS = 16 * 60 * 60`
- `LATE_ASYNC_MIN_SECONDS_FROM_CLOSE = 30 * 60`

Recommended minimal rule:

- Parse `time` to seconds from midnight
- Compute `seconds_to_close = REGULAR_SESSION_CLOSE_SECONDS - trade_seconds`
- A row qualifies as `LATE_ASYNC` when:
  - it would otherwise be treated as `INTRADAY`, and
  - the parsed `time` is valid, and
  - `seconds_to_close > LATE_ASYNC_MIN_SECONDS_FROM_CLOSE`

Rationale:

- A threshold in seconds is more precise and auditable than a coarse hour-based rule
- A 30-minute guard is sufficient for the extreme stale-midday-print scenario while leaving legitimate close-window trades untouched

### 3. Aggregation Strategy

Keep raw daily volume intact:

- `DP_Total_Vol_Raw` continues to include `LATE_ASYNC`

Add separate signed-flow storage:

- `DP_CVD_LateAsync_t10k_50k`
- `DP_CVD_LateAsync_t50k_150k`
- `DP_CVD_LateAsync_t150k_500k`
- `DP_CVD_LateAsync_t500k_2m`
- `DP_CVD_LateAsync_t2m_5m`
- `DP_CVD_LateAsync_t5m_plus`

Keep clean signal path unchanged:

- `DP_CVD_Intraday_t*` remains clean intraday only
- `DP_CVD_Block` remains block only
- `DP_Weighted_Net_CVD` remains based on clean intraday tiers plus block CVD

Required behavior boundary:

- `LATE_ASYNC` must not contribute to `DP_Weighted_Net_CVD`
- `LATE_ASYNC` must not contribute to `DP_Whale_Trade_Count`
- `LATE_ASYNC` must not contribute to block buy/sell volumes

### 4. Direction Handling

For auditability, `LATE_ASYNC` can reuse the existing intraday direction inference:

- same `dir_intraday`
- same signed-size construction

But the signed result must be aggregated into late-async tier columns only, never into clean intraday tiers.

## Implementation Steps

1. In `whale_pool_feed.py`, add constants for regular-session close and minimum suspicious distance-to-close threshold.
2. In `update_data_lake()`, extend preprocessing to parse `time` into seconds-from-midnight.
3. In `update_data_lake()`, derive a boolean late-async predicate before final stream assignment.
4. Modify STEP 4 stream classification so suspicious would-be intraday rows land in `LATE_ASYNC` instead of `INTRADAY`.
5. Keep existing `EXCLUDE`, `NEUTRAL`, and `BLOCK` semantics intact.
6. Reuse current intraday direction logic for `LATE_ASYNC` rows.
7. Add additive late-async tier aggregations mirroring the existing intraday tier layout.
8. Ensure `DP_Total_Vol_Raw` still counts `LATE_ASYNC` volume.
9. Keep `DP_Weighted_Net_CVD` unchanged so only clean intraday plus block flow determine the analysis signal.
10. Update `get_data_from_lake()` backfill logic to support the new late-async columns.

## Files To Modify

- `/Users/lukasz/flowradar/whale_pool_feed.py`
  - Add time-to-close guard constants
  - Extend ingest preprocessing
  - Add `LATE_ASYNC` stream classification
  - Add `DP_CVD_LateAsync_t*` aggregation
  - Backfill optional late-async columns in `get_data_from_lake()`

- `/Users/lukasz/flowradar/tests/conftest.py`
  - Add dedicated stale-print fixture(s)

- `/Users/lukasz/flowradar/tests/main/test_whale_pool_feed.py`
  - Add focused regression tests for `LATE_ASYNC`

## Regression Tests

### Test 1. Extreme Stale Print Goes To LATE_ASYNC

Scenario:

- Large buy at ask
- `time = "11:00:00"`
- Trade value large enough to land in a visible tier

Expected result:

- `DP_CVD_LateAsync_t*` is positive
- matching `DP_CVD_Intraday_t*` remains zero

### Test 2. Volume Is Preserved

Scenario:

- Same stale-print row as above

Expected result:

- `DP_Total_Vol_Raw` includes the full size

### Test 3. Stale Print Does Not Feed Weighted CVD

Required proof test:

- Create a synthetic day where the only large positive directional row is the stale print with `time = "11:00:00"`
- Run the same tier-filtering logic used by analysis

Expected result:

- clean intraday tier contribution is zero
- incremental contribution to `DP_Weighted_Net_CVD` is zero

This is the core regression that proves the false close signal is removed.

### Test 4. Legitimate Close-Window Trade Still Works

Scenario:

- Large aggressive buy close to the close window
- valid `time` inside the allowed close-distance threshold

Expected result:

- row remains `INTRADAY`
- clean intraday tier is positive
- weighted CVD still increases as before

### Test 5. Older Lakes Remain Readable

Scenario:

- Read a lake file lacking new late-async columns

Expected result:

- `get_data_from_lake()` backfills late-async columns to zero
- no analysis failure on mixed schema history

## Verification Sequence

1. Run the new late-async-specific tests in `tests/main/test_whale_pool_feed.py`.
2. Run the full `tests/main/test_whale_pool_feed.py` file.
3. Run file-scoped diagnostics for:
   - `/Users/lukasz/flowradar/whale_pool_feed.py`
   - `/Users/lukasz/flowradar/tests/conftest.py`
   - `/Users/lukasz/flowradar/tests/main/test_whale_pool_feed.py`
4. Confirm manually that:
   - stale midday prints still count in raw volume
   - clean intraday CVD remains uncontaminated
   - closing weighted CVD no longer reacts to the stale-print-only scenario

## Risks And Tradeoffs

### False Positives vs False Negatives

Risk:

- An overly aggressive threshold could mute genuine late-session trades

Mitigation:

- Keep the rule narrow and tied to explicit distance-to-close
- Add a preservation test for legitimate close-window intraday trades

### Feed Semantics

Risk:

- Without a separate row-level report timestamp, this remains a heuristic

Mitigation:

- Persist suspicious flow instead of discarding it
- Isolate it from the main signal path
- Upgrade the predicate later if richer feed metadata becomes available

## Recommendation

Ship the minimal additive version first:

- `LATE_ASYNC` stream
- time-to-close guard
- late-async tier columns
- proof-driven regression tests

That gives you a defensible safety boundary immediately, with minimal blast radius and no need to redesign the rest of the whale-flow pipeline.
