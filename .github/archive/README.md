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

---

## Agent rule

When creating a file that supersedes an existing one:
1. If the old file has **unique logic or history worth understanding** → move to `.github/archive/`, add a row to the log above.
2. If the old file's content was **fully migrated** into the new file → delete it, no archive needed.
3. Never leave superseded files in their original location without either action.
