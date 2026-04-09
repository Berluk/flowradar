# .github/archive — Historical Reference Files

Files in this directory are **no longer active** in the project but are kept
for historical context — to understand past logic, decisions, or patterns
that were intentionally changed.

---

## When to archive vs delete

| Situation | Action |
|---|---|
| File fully replaced, no unique logic (e.g. guidelines rewritten) | **Delete** |
| File replaced but had unique business logic / algorithm | **Archive here** |
| Old routing/schema that explains why current design is different | **Archive here** |
| Temp scripts, diagnostics, one-off fixes | **Delete** |

---

## Archive log

 File  Archived  Replaced by  Reason kept
------------
 `backend/`  2026-03-20  `apps/*/views.py` + `services/`  FastAPI routers + SQLAlchemy models. Unique SSE patterns, router logic, and Pydantic schemas that document the pre-migration design. Reference for Phase 4+ if subtle behaviour differences emerge.
 `whale_pool_feed_legacy.py`  2026-04-08  removed (Legacy tab dropped)  Legacy weighted CVD v1 algorithm with Lee-Ready direction classification — unique algorithm, different from main tiered CVD engine.
 `services/whale_legacy_service.py`  2026-04-08  removed (Legacy tab dropped)  Service wrapper for legacy feed engine — SSE streaming logic for legacy analysis runs.
 `frontend/src/views/LegacyView.vue`  2026-04-08  removed (Legacy tab dropped)  Legacy Vue view — full UI for legacy analysis, upload, and charts.
 `tests/tests_legacy/`  2026-04-08  removed (Legacy tab dropped)  pytest unit tests for whale_pool_feed_legacy.py algorithm.
 `scripts/sync_legacy_lake.py`  2026-04-08  removed (Legacy tab dropped)  One-off sync script for legacy lake — reprocessed missing dates from dark_pool_feed/ into whale_pool_lake_legacy.parquet.

---

## Agent rule

When creating a file that supersedes an existing one:
1. If the old file has **unique logic or history worth understanding** → move to `.github/archive/`, add a row to the log above.
2. If the old file's content was **fully migrated** into the new file → delete it, no archive needed.
3. Never leave superseded files in their original location without either action.
