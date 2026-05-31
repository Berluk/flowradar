# FlowRadar — Claude Code Instructions

> Read this file fully before writing any code. All rules apply to every task, regardless of file type.

---

## Project Overview

**FlowRadar** is a dark pool institutional flow tracker. It ingests daily dark pool EOD CSV
reports, computes Cumulative Volume Delta (CVD) metrics across tiers, and surfaces signals
when institutions build or exit positions over days/weeks.

- **Owner:** Łukasz — chat in **Polish**, all code & comments in **English**
- **Python:** 3.12.13 arm64, venv at `.venv/` managed by `uv`
- **Repo root:** `/Users/lukasz/flowradar/`

---

## Migration Status

- **Phases 0–3 COMPLETE** — Backend migrated to Django 5 + DRF + PostgreSQL.
  The `backend/` (FastAPI) directory has been deleted. All API endpoints live in `apps/`.
- **Phase 4 — Billing (dj-stripe)** — not yet started.
- Full plan: `docs/migration/django-migration-plan.md`

---

## Stack

| Layer          | Technology                                                                      |
| -------------- | ------------------------------------------------------------------------------- |
| Backend        | Python 3.12.13, **Django 5 + DRF**, async `StreamingHttpResponse` for SSE       |
| Dep management | `uv` + `pyproject.toml` + `uv.lock`                                             |
| API auth       | `django-allauth` + `djangorestframework-simplejwt` (JWT)                        |
| Billing        | `dj-stripe` — Phase 4 (not yet active)                                          |
| Admin          | Django Admin at `/admin/`                                                       |
| AI             | Anthropic Claude API (`claude-sonnet-4-6` default) — all AI pipelines           |
| Data           | **Polars** (lake ops), Pandas only where forced (yfinance, matplotlib)           |
| Storage        | Parquet lakes + **PostgreSQL** (`flowradar_dev`)                                |
| Migrations     | `python manage.py makemigrations` / `migrate`                                   |
| Frontend       | Vue 3 + TypeScript + Tailwind (Vite) + auth layer                               |
| Tests          | pytest — ~340 tests (unit + integration)                                        |

---

## Project Map

```
flowradar/
├── pyproject.toml                  # All dependencies (uv) — runtime + dev groups
├── uv.lock                         # Pinned lockfile — always commit
├── manage.py                       # Django entry point
├── whale_pool_feed.py              # Main CVD engine (tiered schema)
├── whale_pool_feed_legacy.py       # Legacy CVD engine
├── whale_pool_feed_beta.py         # Beta/experimental engine
├── lake_integrity.py               # Integrity checker (runs after every upload)
├── dark_pool_feed/                 # Source CSVs — dp-eod-report-YYYY-MM-DD.csv
│
├── apps/                           # ★ All new backend code goes here
│   ├── accounts/                   # User model, allauth, JWT auth
│   ├── analysis/                   # AnalysisRun, AnalysisFeedback + SSE endpoints
│   ├── lake/                       # CSV upload + lake status
│   ├── market/                     # Market quotes
│   ├── ai/                         # Claude dark pool interpretation (SSE)
│   ├── assistant/                  # PortfolioPosition, ChatSession, ChatMessage + SSE
│   ├── earnings/                   # Earnings analyzer
│   ├── margin/                     # Margin risk calculator
│   ├── watchlist/                  # User watchlist (persisted)
│   ├── oi_swing/                   # OI scanner endpoints
│   ├── crypto/                     # RWA/tokenization assistant (SSE + file upload)
│   └── billing/                    # dj-stripe, SubscriptionPlan (Phase 4)
│
├── flowradar/                      # Django project config
│   ├── settings/                   # base.py / development.py / production.py
│   ├── urls.py                     # Root URL conf — all /api/* prefixes
│   └── asgi.py                     # ASGI entry point (uvicorn)
│
├── services/                       # Framework-agnostic service layer
│   ├── lake_ingestion.py           # ★ stream_all_lakes() — upload invariant
│   ├── whale_main_service.py
│   ├── whale_legacy_service.py
│   ├── whale_beta_service.py
│   ├── dark_pool_ai_service.py     # Claude dark pool AI
│   ├── oi_swing_ai_service.py      # Claude OI swing AI
│   ├── portfolio_assistant_service.py
│   ├── crypto_assistant_service.py
│   └── market_quotes_service.py
│
├── frontend/src/
│   ├── views/                      # Vue page components
│   ├── components/                 # Reusable UI components
│   ├── stores/                     # Pinia stores (one per domain)
│   ├── composables/                # useSSE.ts, useMoodColor.ts, useAuth.ts
│   └── i18n/                       # en.ts + pl.ts
│
├── tests/
│   ├── main/                       # Unit tests — whale_pool_feed
│   ├── legacy/                     # Unit tests — whale_pool_feed_legacy
│   ├── integration/                # Lake completeness & calendar integrity
│   └── swing/                      # OI swing scanner tests
│
└── scripts/
    ├── fix_phantom_date.py         # Remove phantom dates (dry-run / --apply)
    ├── sync_legacy_lake.py         # Sync legacy lake from dark_pool_feed/
    └── migrate_sqlite_to_pg.py     # One-time SQLite → PostgreSQL migration
```

---

## Three Lake Variants

| File                        | Lake                             | Schema              |
| --------------------------- | -------------------------------- | ------------------- |
| `whale_pool_feed.py`        | `whale_pool_lake.parquet`        | Main — tiered CVD   |
| `whale_pool_feed_legacy.py` | `whale_pool_lake_legacy.parquet` | Legacy weighted CVD |
| `whale_pool_feed_beta.py`   | `whale_pool_lake_beta.parquet`   | Experimental        |

---

## NON-NEGOTIABLE RULES

### 1 — Lake Ingestion Invariants (CRITICAL)

**Every CSV upload must ingest into all three lakes. Never bypass.**

```python
# services/lake_ingestion.py
await stream_all_lakes(csv_path)
```

**Feed directory invariant:** Every uploaded CSV must be persisted to `dark_pool_feed/`
via `_persist_csv_to_feed_dir()` before the tempfile is created.

**Atomicity:** If ingestion fails for any lake, roll back or skip all three. Never leave
one lake with a date the others do not have.

```python
try:
    await stream_all_lakes(csv_path)
except Exception as e:
    logger.error(f"Lake ingestion failed for {filename}: {e}")
    raise RuntimeError(f"Ingestion aborted — {filename}: {e}") from e
```

**Deduplication:** Lake merge always uses `keep="last"` on `["ticker", "date"]`:

```python
combined = pl.concat([existing, new_data]).unique(
    subset=["ticker", "date"], keep="last"
)
```

**Upload failure handling:** Log the exception with filename, raise a descriptive error —
never swallow exceptions silently.

### 2 — Polars Only for Lake Ops

- **No `for` loops over DataFrames** — vectorized Polars expressions only
- **No Pandas** for lake/DataFrame work — Pandas only where forced by yfinance/matplotlib

```python
# ✅ CORRECT
df = df.with_columns(
    pl.when(pl.col("price") > pl.col("vwap")).then(pl.lit(1))
    .otherwise(pl.lit(-1)).alias("direction")
)

# ❌ WRONG
for i, row in df.iterrows():
    ...
```

### 3 — Code Quality

- **Type hints** on every function
- **Google-style docstrings** on every function
- Max line length: 100 chars
- No wildcard imports
- No hardcoded secrets — use `os.getenv()` or `.env`

```python
def compute_cvd(df: pl.DataFrame, tier: str) -> pl.DataFrame:
    """Compute Cumulative Volume Delta for a given tier.

    Args:
        df: Raw trade DataFrame filtered of cancelled trades.
        tier: One of "institutional", "block", "retail".

    Returns:
        DataFrame with added `cvd` column.

    Raises:
        ValueError: If tier is not recognised.
    """
```

### 4 — Terminal Rules (CRITICAL for Claude Code)

**NEVER use heredoc** — it freezes the VS Code integrated terminal silently:

```bash
# ❌ NEVER — freezes terminal
cat > file.py << 'EOF'
print("hello")
EOF

# ❌ NEVER — freezes terminal
python3 << 'EOF'
import os
print(os.getcwd())
EOF
```

**NEVER write files via terminal** — use file edit tools only (Write, Edit, MultiEdit).

**Single-line commands only** — always pipe long output through `| tail -N`:

```bash
# ✅ CORRECT
python -m pytest tests/ -v --tb=short 2>&1 | tail -40

# ❌ WRONG — multi-line python -c
python3 -c "
import polars as pl
print(pl.read_parquet('lake.parquet').shape)
"
```

**Fix for multi-line Python:** write a script file first, then run it:
```bash
# Step 1: Write the script via file tools → scripts/_tmp_check.py
# Step 2: python -u scripts/_tmp_check.py 2>&1 | tail -20
```

### 5 — File Lifecycle

- New file **fully replaces** old one (content migrated, no unique logic) → **delete** the old file
- Old file had **unique business logic / algorithm / history** worth keeping → **move to `.github/archive/`** and add a row to `.github/archive/README.md`
- **Never** leave superseded files in their original location without one of the above actions

### 6 — Documentation

After completing any feature (new Django app, service, Vue view/store/component) →
**update `README.md`**: Project Structure tree, the relevant sections, and any affected
workflow/command examples. Do this as the **final step** of every feature implementation.

### 7 — Dry-run Before Destructive Ops

Always run dry-run first for lake writes, file deletes, or migrations:

```bash
python scripts/fix_phantom_date.py        # dry-run
python scripts/fix_phantom_date.py --apply  # then apply
```

---

## Backend — Django + DRF Patterns

### SSE Streaming (never `EventSourceResponse`)

Use `StreamingHttpResponse` — never `sse-starlette` or `EventSourceResponse` in `apps/`:

```python
from django.http import StreamingHttpResponse
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated

class AnalysisStreamView(APIView):
    permission_classes = [IsAuthenticated]

    async def get(self, request):
        ticker = request.query_params.get("ticker", "").upper()

        async def event_generator():
            async for event in service.run_analysis_stream(ticker):
                yield f"event: {event['event']}\ndata: {event['data']}\n\n"

        response = StreamingHttpResponse(
            event_generator(),
            content_type="text/event-stream",
        )
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response
```

### SSE Event Shape (must match `useSSE.ts`)

```
event: log\ndata: <message>\n\n
event: done\ndata: <payload>\n\n
event: error\ndata: <message>\n\n
event: integrity\ndata: <message>\n\n
```

Do not invent new event names — the frontend only handles these four.

### `sync_to_async` for All ORM Calls in Async Views

Never call ORM synchronously inside an async view — raises `SynchronousOnlyOperation`:

```python
from asgiref.sync import sync_to_async

# ✅ Correct
user = await sync_to_async(User.objects.get)(pk=user_id)
run = await sync_to_async(AnalysisRun.objects.create)(ticker=ticker, status="running")

# ✅ Correct — queryset evaluation
get_run = sync_to_async(lambda: AnalysisRun.objects.filter(ticker=ticker).last())
run = await get_run()

# ❌ Wrong — blocks the event loop
user = User.objects.get(pk=user_id)
```

### JWT Auth in Async Views

```python
from asgiref.sync import sync_to_async

get_user = sync_to_async(lambda: request.user)
user = await get_user()
if not user.is_authenticated:
    return Response({"error": "Unauthorized"}, status=401)
```

### DRF Serializers

```python
# apps/analysis/serializers.py
from rest_framework import serializers

class AnalysisRunSerializer(serializers.ModelSerializer):
    class Meta:
        model = AnalysisRun
        fields = ["id", "ticker", "mode", "status", "run_at", "chart_path"]
```

### URL Registration

```python
# apps/<app>/urls.py
from django.urls import path
from . import views

urlpatterns = [
    path("analysis/stream", views.AnalysisStreamView.as_view()),
]

# flowradar/urls.py
urlpatterns = [
    path("api/", include("apps.analysis.urls")),
    path("api/", include("apps.lake.urls")),
]
```

---

## Dark Pool Domain Rules

### Trade Flag Handling

| Flag | Meaning              | Rule                                                                                         |
| ---- | -------------------- | -------------------------------------------------------------------------------------------- |
| `.C` | Cancel               | **Exclude** from all calculations — filter first                                             |
| `.Z` | Out of Sequence      | **Exclude** from VWAP and CVD                                                                |
| `.T` | Form T (after-hours) | Exclude from intraday CVD; keep for block CVD                                                |
| `.X` | Cross                | Include in block CVD if direction deterministic; exclude otherwise. Add inline comment.      |

Always filter `.C` first, before any aggregation:

```python
df = df.filter(pl.col("canceled") != "t")
```

### Trade Classification

- Retail: `trade_value < $10k` — exclude entirely (PFOF noise)
- Institutional / intraday: `trade_value >= $10k`
- Block: `average_price_trade`, `derivative_priced` — use price-vs-VWAP direction
- `TIER_HARD_FLOOR_USD = 10_000` — hard floor, exclude entirely

### Polars Preferred Dtypes

| Column type        | Dtype        |
| ------------------ | ------------ |
| Prices             | `pl.Float32` |
| Volume / size      | `pl.Int32`   |
| Flags / categories | `pl.Categorical` |
| Date strings       | `pl.Utf8`    |

---

## Testing — Non-Negotiable

Every new feature **must ship with tests** in the same implementation.

### Test Location

```
tests/
  <app_name>/
    __init__.py
    test_views.py       # integration tests — HTTP endpoints
    test_<service>.py   # unit tests — service layer
  integration/          # cross-app lake integrity
  main/ legacy/         # feed engine unit tests
```

### Required Coverage Per New App

| What                 | Where            | What to test                                             |
| -------------------- | ---------------- | -------------------------------------------------------- |
| DRF / async views    | `test_views.py`  | HTTP status, response shape, auth (401), user scoping    |
| SSE streaming views  | `test_views.py`  | `[ERROR]` on bad input, chunks streamed, DB state after  |
| Service functions    | `test_<svc>.py`  | Happy path, partial failures return safe defaults        |
| Model create/cascade | `test_views.py`  | FK cascade on delete, field defaults                     |

### SSE Test Pattern (consume INSIDE `with patch(...)`)

```python
# ✅ CORRECT — generator runs while mock is active
with patch("apps.foo.views.some_service.stream_fn", side_effect=_fake_gen):
    response = client.post("/api/foo/", ...)
    text = _collect_sse(response)          # ← INSIDE with block

# ❌ WRONG — mock restored before generator runs
with patch(...):
    response = client.post("/api/foo/", ...)
_collect_sse(response)                     # ← outside with block
```

### Async Generator Mock

```python
async def _fake_stream(**kwargs):
    yield {"event": "log", "data": "chunk one"}
    yield {"event": "done", "data": "{}"}

with patch("services.foo_service.stream_fn", side_effect=_fake_stream):
    ...
```

---

## Frontend — Vue 3 + TypeScript Rules

### TypeScript

- **No `any`** — use proper types or `unknown` + narrowing
- All `ref()` values must be typed: `ref<string>("")`, `ref<number[]>([])`
- All `emit` events must be declared with typed signature

### Vue 3

- Always use `<script setup lang="ts">` — no Options API, no `defineComponent`
- All user-visible strings go through `vue-i18n` — no hardcoded strings in templates
- Dark theme default — all UI is dark (`bg-gray-900`, `text-gray-100`)
- Tailwind utility classes directly — no `@apply` in `<style>` blocks
- **Terminal rule applies here too** — never run multi-line `node -e "..."` or heredoc in npm scripts; use file tools instead

### Pinia Stores

One store per domain, stored in `frontend/src/stores/`. Existing stores:
`analysisStore`, `betaStore`, `marketQuotesStore`, `watchlistStore`, `swingStore`,
`authStore`, `assistantStore`, `earningsStore`, `marginStore`, `dataReadinessStore`, `cryptoStore`

### SSE on Frontend

```typescript
const es = new EventSource("/api/analysis/stream?ticker=AAPL");
es.addEventListener("log", (e) => logs.value.push(e.data));
es.addEventListener("done", () => { isDone.value = true; es.close(); });
es.addEventListener("error", () => { hasError.value = true; es.close(); });
// Always handle SSE 'error': set error state, close EventSource, surface message.
```

### i18n — Both Files Always Together

```typescript
// en.ts
export default { myFeature: { title: "My Feature" } };

// pl.ts
export default { myFeature: { title: "Moja funkcja" } };
```

Files: `frontend/src/i18n/en.ts` and `frontend/src/i18n/pl.ts` — update both.

---

## Project Commands Cheatsheet

```bash
# Activate venv
source /Users/lukasz/flowradar/.venv/bin/activate

# Install / add deps
uv sync --dev
uv add <package>

# Django
python manage.py makemigrations 2>&1 | tail -10
python manage.py migrate 2>&1 | tail -10
python manage.py shell

# Tests
python -m pytest tests/main/ tests/legacy/ -v --tb=short 2>&1 | tail -30
python -m pytest tests/integration/ -m integration -v --tb=short 2>&1 | tail -30
python -m pytest tests/ -v --tb=short 2>&1 | tail -50

# Start / stop backend
make start   # runs uvicorn — background process
make stop

# Lake tools
python lake_integrity.py 2>&1
python scripts/fix_phantom_date.py           # dry-run
python scripts/fix_phantom_date.py --apply
python scripts/sync_legacy_lake.py           # dry-run
python scripts/sync_legacy_lake.py --apply

# Frontend
cd frontend && npm run dev          # dev server (background)
cd frontend && npm run build 2>&1 | tail -20
cd frontend && npx vue-tsc --noEmit 2>&1 | tail -20
```

---

## AI Layer

| Service                              | Purpose                       | Model default       |
| ------------------------------------ | ----------------------------- | ------------------- |
| `services/dark_pool_ai_service.py`   | Dark pool analysis (SSE)      | claude-sonnet-4-6   |
| `services/oi_swing_ai_service.py`    | OI swing analysis (SSE)       | claude-sonnet-4-6   |
| `services/portfolio_assistant_service.py` | Portfolio assistant (SSE) | claude-sonnet-4-6   |
| `services/crypto_assistant_service.py`    | Crypto/RWA assistant (SSE)| claude-sonnet-4-6   |

- Env vars: `ANTHROPIC_API_KEY`, `CLAUDE_MODEL` (optional override)
- Temperature: 0.4 (dark pool), 0.3 (OI swing)
- Zero Google genai dependency in services

---

## Architecture Decisions Log

| Date       | Decision                                    | Rationale                                           |
| ---------- | ------------------------------------------- | --------------------------------------------------- |
| 2026-03-17 | 1 upload → 3 lakes                          | Prevents phantom dates & desync                     |
| 2026-03-17 | `_persist_csv_to_feed_dir()` on every upload| Source CSV must always exist in `dark_pool_feed/`   |
| 2026-03-20 | SQLite → PostgreSQL                         | Multi-user writes, dj-stripe requirement            |
| 2026-03-20 | FastAPI → Django 5 + DRF                    | Stripe billing, social auth, Django Admin           |
| 2026-04-04 | Local LLM (Ollama) — REJECTED permanently   | 7B–9B models hallucinate strikes/price levels       |

---

## Detail Files

> **Read the relevant detail file before working on that layer.**

| Topic                      | File                                                    |
| -------------------------- | ------------------------------------------------------- |
| Backend rules & patterns   | `.github/instructions/backend.instructions.md`          |
| Frontend rules & patterns  | `.github/instructions/frontend.instructions.md`         |
| Terminal rules             | `.github/instructions/terminal.instructions.md`         |
| Django async/SSE patterns  | `.github/instructions/django-async-sse.instructions.md` |
| Lake ingestion invariants  | `.github/instructions/lake-invariants.instructions.md`  |
| ADRs                       | `docs/adr/README.md`                                    |
| Migration plan (6 phases)  | `docs/migration/django-migration-plan.md`               |
| System architecture        | `docs/architecture/system-overview.md`                  |
