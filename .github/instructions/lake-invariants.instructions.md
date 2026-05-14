---
description: "Use when modifying lake ingestion code, CSV upload views, or any code that touches dark pool lake files. Enforces three-lake invariant, feed directory invariant, atomicity, deduplication, and upload failure handling."
applyTo: "services/lake_ingestion.py, apps/lake/**, **/upload*"
---

# FlowRadar — Lake Ingestion Invariants

> These are the most critical safety rules in the codebase.
> Any violation risks phantom dates, lake desync, or silent data corruption.

---

## Rule 1 — Three-Lake Invariant (NEVER bypass)

Every CSV upload **must** ingest into all three lakes. Never write to a single lake in isolation.

```python
# services/lake_ingestion.py
await stream_all_lakes(csv_path)
```

The three lakes are:

- `whale_pool_lake.parquet` — main tiered CVD schema
- `whale_pool_lake_legacy.parquet` — legacy weighted CVD
- `whale_pool_lake_beta.parquet` — experimental

**No exceptions.** Even if only one lake is broken, do not ingest to the other two alone.

---

## Rule 2 — Feed Directory Invariant

Every uploaded CSV must be persisted to `dark_pool_feed/` via `_persist_csv_to_feed_dir()`
**before** the tempfile is created. The source CSV must always exist on disk.

```python
# apps/lake/views.py
_persist_csv_to_feed_dir(filename, content)  # called before tempfile creation
```

---

## Rule 3 — Atomicity

If ingestion fails for any one lake, roll back or skip **all three**. Never leave the system
in a state where one lake has a date the others do not.

```python
# Correct pattern — all-or-nothing
try:
    await stream_all_lakes(csv_path)
except Exception as e:
    logger.error(f"Lake ingestion failed for {filename}: {e}")
    raise RuntimeError(f"Ingestion aborted — {filename}: {e}") from e
```

---

## Rule 4 — Deduplication

Lake merge always uses `keep="last"` on `["ticker", "date"]`:

```python
combined = pl.concat([existing, new_data]).unique(
    subset=["ticker", "date"], keep="last"
)
```

Never use `keep="first"` — re-uploads must overwrite stale rows.

---

## Rule 5 — Upload Failure Handling

- Log the exception with the filename
- Raise a descriptive error back to the caller
- Never swallow exceptions silently
- The lake must remain consistent — do not partially write

```python
except Exception as e:
    logger.error(f"Failed to ingest {filename}: {e}")
    raise RuntimeError(f"Upload failed for {filename}: {e}") from e
```
