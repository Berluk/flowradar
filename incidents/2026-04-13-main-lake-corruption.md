# Incident: Main Lake Parquet Corruption

**Date:** 2026-04-13
**Severity:** High — main lake unreadable, upload pipeline blocked
**Status:** Resolved

---

## What happened

Upload of `dp-eod-report-2026-04-13.csv` failed with:

```
❌ ERROR: Data lake update failed: parquet: File out of specification: Invalid thrift: protocol error
```

`whale_pool_lake.parquet` was corrupt and unreadable by Polars. The BETA lake
completed successfully (252 560 rows). The MAIN lake was left in a broken state.

The backup created during that upload (`lake_backup_20260413_200315.parquet`) was
also corrupt — it was a `shutil.copy2` of the already-broken file made **before**
the merge step, meaning the file was corrupt prior to this upload attempt.

---

## Root cause

`whale_pool_feed.py` wrote directly to the target file path:

```python
combined.write_parquet(lake_filepath)   # ← non-atomic, unsafe
```

If the process is interrupted (crash, OOM, signal) during the write, the file is
left in a partially-written state — a valid-looking file that fails to parse
(invalid Thrift footer). This is a known hazard with Parquet column-chunk writes.

The corruption most likely occurred during the **previous upload session** (visible
from backup timestamps: the `20260413_200252` backup — taken before that session's
merge — was still valid at 247 659 rows).

---

## Actions taken

### 1. Restore from last good backup

```bash
cp backups/lake_backup_20260413_200252.parquet whale_pool_lake.parquet
# Verified: shape (247659, 16), max_date 2026-04-10
```

### 2. Re-ingest 2026-04-13 data

Re-ran `stream_all_lakes()` with `dp-eod-report-2026-04-13.csv`.
Result: both lakes at 252 560 rows, max_date 2026-04-13, all integrity checks passed.

### 3. Applied atomic write fix

Changed both `whale_pool_feed.py` (line 526) and `whale_pool_feed_beta.py` (line 673)
from a direct write to a write-then-replace pattern:

```python
# Before (unsafe)
combined.write_parquet(lake_filepath)

# After (atomic — POSIX os.replace is guaranteed atomic on same filesystem)
tmp_path = lake_filepath + ".tmp"
combined.write_parquet(tmp_path)
os.replace(tmp_path, lake_filepath)
```

`os.replace()` is atomic on POSIX: the lake file is either the old complete version
or the new complete version — a partial write can never replace the target.

---

## Final state

| Lake | Rows | Max date | Status |
|---|---|---|---|
| `whale_pool_lake.parquet` | 252 560 | 2026-04-13 | ✅ OK |
| `whale_pool_lake_beta.parquet` | 252 560 | 2026-04-13 | ✅ OK |

---

## Prevention

- Atomic write (`tmp` + `os.replace`) now applied to both MAIN and BETA lake writes.
- The backup step already runs before each merge — this saved the data.
  The backup itself is safe because it copies the **existing** file before any write starts.
