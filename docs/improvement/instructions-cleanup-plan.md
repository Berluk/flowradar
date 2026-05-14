# FlowRadar — AI Instructions Cleanup Plan

**Date:** 2026-05-14
**Status:** Approved — ready to execute
**Scope:** Fix stale content in AI instruction files, add MCP servers, add skill files

---

## Task 1 — `terminal.instructions.md`: Fix critical environment errors

**File:** `.github/instructions/terminal.instructions.md`

Changes required:
- Replace `Python: 3.10.7 via pyenv (~/.pyenv/versions/3.10.7/)` → `Python: 3.12.13 arm64`
- Replace `Venv: env/ at repo root` → `Venv: .venv/ managed by uv`
- Add missing Django management commands to the cheatsheet:

| Task | Command |
|---|---|
| Make migrations | `python manage.py makemigrations 2>&1 \| tail -10` |
| Apply migrations | `python manage.py migrate 2>&1 \| tail -10` |
| Django shell | `python manage.py shell` |

---

## Task 2 — `backend.instructions.md`: Remove stale FastAPI content

**File:** `.github/instructions/backend.instructions.md`

### 2a — Replace migration banner at the top

The "MIGRATION IN PROGRESS" block is obsolete. Phases 0–3 are complete. `backend/` directory has been deleted.

Replace the entire warning block with:
```
> ✅ Migration complete — all backend code lives in `apps/`. The `backend/` directory
> (FastAPI + SQLAlchemy) has been deleted. Do not reference it.
```

### 2b — Remove "FastAPI Patterns (legacy)" section

The entire section at the bottom of the file (`## FastAPI Patterns (legacy — backend/ only, no new code)`) must be deleted. Keeping it causes the AI to generate `sse-starlette` / `EventSourceResponse` code in new Django views.

### 2c — Fix wrong paths in Lake Ingestion comments

- `# backend/services/lake_ingestion.py` → `# services/lake_ingestion.py`
- `# backend/routers/lake.py` → `# apps/lake/views.py`

### 2d — Add missing apps to Target stack section

Add to the apps list: `assistant/`, `earnings/`, `margin/`, `watchlist/`

---

## Task 3 — `frontend.instructions.md`: Update maps to reflect reality

**File:** `.github/instructions/frontend.instructions.md`

### 3a — Remove the auth migration context banner

The block starting with `> 📋 **MIGRATION CONTEXT — Phase 2 will add auth to the frontend**` is obsolete.
Auth is fully implemented: `authStore.ts`, `LoginView.vue`, `RegisterView.vue`, router guards — all exist and work.

Replace with a single note:
```
> ✅ Auth is fully implemented (Phase 2–3 complete). JWT via localStorage,
> `authStore.ts`, protected routes via `meta: { requiresAuth: true }` navigation guard.
```

### 3b — Update Store map table

Add missing stores:

| Store | Responsibility | Status |
|---|---|---|
| `assistantStore.ts` | Portfolio assistant state, SSE chat, session + message management | ✅ Exists |
| `earningsStore.ts` | Earnings analyzer state | ✅ Exists |
| `marginStore.ts` | Margin risk calculator state | ✅ Exists |
| `dataReadinessStore.ts` | Global data readiness indicator | ✅ Exists |

### 3c — Update "Existing files" view table

Add missing views:

| File | Responsibility |
|---|---|
| `views/LegacyView.vue` | Legacy tab — upload + analysis (legacy lake) |
| `views/LoginView.vue` | Email + password login form |
| `views/RegisterView.vue` | Registration form |
| `views/AssistantView.vue` | AI portfolio assistant (ChatPanel + PortfolioManager) |
| `views/MarginView.vue` | Margin risk calculator |
| `views/EarningsView.vue` | Earnings analyzer |
| `views/ChatHistoryView.vue` | Assistant chat session history |

Add missing components:

| File | Responsibility |
|---|---|
| `components/ChatPanel.vue` | SSE-based chat UI for portfolio assistant |
| `components/PortfolioManager.vue` | Portfolio positions CRUD |
| `components/EarningsChatPanel.vue` | Earnings analyzer AI chat |

### 3d — Delete "Files to add in Phase 2" section

All items in this section are implemented. Delete the entire section.

### 3e — Delete "Files to update in Phase 2–3" section

All auth header updates are done. Delete the entire section.

---

## Task 4 — `copilot-instructions.md`: Sync facts to reality

**File:** `.github/copilot-instructions.md`

### 4a — Update test count

`293 tests` → `~340 tests`

### 4b — Fix AI service references

- `ai/` app description: `Gemini AI endpoints` → `Claude AI endpoints (Anthropic)`
- Any reference to `GEMINI_API_KEY` → `ANTHROPIC_API_KEY`
- Note: `services/gemini_service.py` and `services/gemini_oi_service.py` filenames are kept as-is (historical names), but they use the Anthropic SDK internally

### 4c — Add missing apps to project map

Add to the `apps/` table:

| Directory | Responsibility |
|---|---|
| `apps/assistant/` | PortfolioPosition, ChatSession, ChatMessage models + SSE chat endpoints |
| `apps/earnings/` | Earnings analyzer |
| `apps/margin/` | Margin risk calculator |
| `apps/watchlist/` | User watchlist (persisted) |

### 4d — Add missing frontend views to project map

Add to the `frontend/src/views/` list:
- `AssistantView.vue`, `LoginView.vue`, `RegisterView.vue`
- `MarginView.vue`, `EarningsView.vue`, `ChatHistoryView.vue`

### 4e — Update migration status note

Below "Next: Phase 4 — Billing (dj-stripe)" add:
```
> Frontend auth (Phase 2–3) is also complete — authStore, LoginView, RegisterView,
> router guards, and JWT token lifecycle are all implemented.
```

---

## Task 5 — Add MCP: PostgreSQL (read-only)

**Action:** Create `.vscode/mcp.json` with PostgreSQL MCP server.

### Prerequisites (must be done manually before enabling)

1. Create a dedicated read-only PostgreSQL user:
```sql
CREATE USER copilot_ro WITH PASSWORD '<strong_random_pw>';
GRANT CONNECT ON DATABASE flowradar_dev TO copilot_ro;
GRANT USAGE ON SCHEMA public TO copilot_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO copilot_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO copilot_ro;
```

2. Add to `.env` (do NOT use the main `DATABASE_URL` — never expose write credentials to MCP):
```
COPILOT_DB_URL=postgresql://copilot_ro:<pw>@localhost/flowradar_dev
```

3. Never hardcode the password in `.vscode/mcp.json` — read from env var only.

### What this enables
- AI can inspect live schema, migration state, model row counts without terminal commands
- Verify `AnalysisFeedback`, `PortfolioPosition`, `ChatMessage` data inline during development
- Debug ORM queries by running them directly

### What is NOT enabled
INSERT, UPDATE, DELETE, DDL — the read-only user blocks all writes at the database level.

### Security notes
- MCP connection string is read-only — even if the AI is prompted to write, the DB user prevents it
- Do not use `DATABASE_URL` (write user) for MCP under any circumstances
- Add `.vscode/mcp.json` to `.gitignore` if it will contain any credentials (prefer env var references)

---

## Task 6 — Add MCP: Fetch (documentation lookup)

**Action:** Add Fetch MCP server to `.vscode/mcp.json`.

### Approved domains (document in `copilot-instructions.md`)

The AI should only fetch from these trusted domains during coding tasks:
- `docs.djangoproject.com`
- `www.django-rest-framework.org`
- `pola-rs.github.io`
- `docs.anthropic.com`
- `docs.pola.rs`

### Security note
Fetch MCP is a potential prompt injection vector — a fetched page can contain hidden text
attempting to override AI instructions. Restricting to the approved domain list mitigates this.
The AI should refuse to fetch arbitrary URLs when using this MCP during coding tasks.

### Cost note
No additional service cost. Fetched content increases context token usage per session
(roughly 1–5k tokens per doc page). Acceptable tradeoff vs. accuracy of API usage.

---

## Task 7 — Create skill: `lake-invariants`

**Action:** Create `.github/instructions/lake-invariants.instructions.md`

**applyTo:** `services/lake_ingestion.py`, `apps/lake/**`, `**/upload*`

### Content to include

1. **Three-lake invariant** — every CSV upload must call `stream_all_lakes()`. Never ingest to a single lake in isolation. No exceptions.

2. **Feed directory invariant** — every uploaded CSV must be persisted to `dark_pool_feed/` via `_persist_csv_to_feed_dir()` before the tempfile is created.

3. **Atomicity rule** — if ingestion fails for any one of the three lakes, roll back or skip all three. Never leave the system in a state where one lake has a date that the others do not.

4. **Deduplication** — lake merge always uses `keep="last"` on `["ticker", "date"]`:
```python
combined = pl.concat([existing, new_data]).unique(
    subset=["ticker", "date"], keep="last"
)
```

5. **Upload failure handling** — log the exception with the filename, raise a descriptive error back to the caller, never swallow silently.

### Why a separate skill
This is the most critical safety rule in the codebase. Currently it is buried deep in
`backend.instructions.md` which loads for every `.py` file edit — making it easy to miss
when working far from the lake code. Isolating it as a targeted skill ensures it loads
with high priority specifically when the AI touches upload or ingestion code.

---

## Task 8 — Create skill: `django-async-sse`

**Action:** Create `.github/instructions/django-async-sse.instructions.md`

**applyTo:** `apps/**/views.py`

### Content to include

1. **SSE via `StreamingHttpResponse`** — never use `sse-starlette` or `EventSourceResponse` in `apps/`:
```python
from django.http import StreamingHttpResponse

async def event_generator():
    async for event in service.run_stream():
        yield f"event: {event['event']}\ndata: {event['data']}\n\n"

response = StreamingHttpResponse(event_generator(), content_type="text/event-stream")
response["Cache-Control"] = "no-cache"
response["X-Accel-Buffering"] = "no"
```

2. **`sync_to_async` for all ORM calls** — never call ORM synchronously inside an async view:
```python
from asgiref.sync import sync_to_async

# Correct
user = await sync_to_async(User.objects.get)(pk=user_id)

# Wrong — blocks the event loop
user = User.objects.get(pk=user_id)
```

3. **JWT auth in async views** — wrap the user lookup in `sync_to_async`:
```python
get_user = sync_to_async(lambda: request.user)
user = await get_user()
```

4. **SSE event shape** — must match the existing frontend `useSSE.ts` composable:
```
event: log\ndata: <message>\n\n
event: done\ndata: <payload>\n\n
event: error\ndata: <message>\n\n
event: integrity\ndata: <message>\n\n
```

### Why a separate skill
The most common AI error in this codebase is calling ORM synchronously inside async views,
causing `SynchronousOnlyOperation` errors at runtime. A dedicated skill with the exact
pattern prevents this class of bug without loading the full backend instructions every time.

---

## Scope: what is NOT changed

- Logic of any existing instruction rule — no rule reversals
- Code examples and patterns in existing files — they are correct
- ADR files (`docs/adr/`) — no changes needed
- `docs/migration/` reference docs — reference material, not active instructions
- Python REPL MCP — **rejected**: local code execution by AI carries higher risk than benefit
  for this project. The current write-script → run workflow is safer and already documented
  in `terminal.instructions.md`.
