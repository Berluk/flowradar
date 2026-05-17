---
description: "Use when writing or modifying Python code: Django apps, DRF views, serializers, Polars lake ops, dark pool feed engines, services, or tests. Covers dark pool domain rules, Polars patterns, Django+DRF conventions, lake ingestion invariants, and code quality standards."
applyTo: "**/*.py"
---

# FlowRadar — Backend Instructions

---

> ✅ Migration complete — all backend code lives in `apps/`. The `backend/` directory
> (FastAPI + SQLAlchemy) has been deleted. Do not reference it.

---

## Stack

### Current (Django 5 + DRF)

- **Python 3.12.13** (venv at `.venv/`) — `source .venv/bin/activate`
- **Django 5.x + Django REST Framework** — API layer
- **PostgreSQL 16+** — primary database (`flowradar_dev`)
- **django-allauth + simplejwt** — auth
- **dj-stripe** — billing and subscriptions (Phase 4, not yet active)
- **Django Admin** — management UI at `/admin`
- **Anthropic Claude API** — all AI pipelines (`claude-sonnet-4-6` default)
- `apps/` directory — all backend code
  - `accounts/` — user model, allauth, JWT auth
  - `analysis/` — AnalysisRun, AnalysisFeedback + SSE analysis endpoints
  - `lake/` — CSV upload + lake status (3-lake invariant)
  - `market/` — market quotes
  - `ai/` — Claude dark pool interpretation (SSE)
  - `oi_swing/` — OI scanner endpoints
  - `assistant/` — PortfolioPosition, ChatSession, ChatMessage + SSE chat
  - `earnings/` — earnings analyzer + document parsing
  - `margin/` — margin risk calculator
  - `watchlist/` — user watchlist (persisted)
  - `crypto/` — RWA/tokenization assistant (SSE chat + file upload)
  - `billing/` — dj-stripe, SubscriptionPlan (Phase 4)

### Unchanged (framework-agnostic — always safe to modify)

- **Polars** — primary data library (lake ops, analytics)
- **Pandas** — only where forced by external libs (yfinance, matplotlib)
- **pytest** — unit + integration tests

---

## Code Quality — Non-Negotiable

### Type Hints

Every function must be fully typed:

```python
def process_lake(df: pl.DataFrame, date: str) -> pl.DataFrame:
```

### Docstrings — Google Style

```python
def foo(x: int) -> str:
    """
    One-line summary.

    Args:
        x (int): Description.

    Returns:
        str: Description.

    Raises:
        RuntimeError: When something goes wrong.
    """
```

### Error Handling

Wrap all risky operations — never let raw exceptions bubble up silently:

```python
try:
    df = pl.read_parquet(path)
except Exception as e:
    raise RuntimeError(f"Failed to read lake: {e}") from e
```

### PEP8

- Max line length: 100 chars
- No wildcard imports
- No hardcoded secrets — use `os.getenv()` or `.env`

---

## Polars — Rules

**NEVER use `for` loops over DataFrames. Always vectorized expressions.**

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

**Preferred dtypes — always cast explicitly:**

| Column type        | Dtype                               |
| ------------------ | ----------------------------------- |
| Prices             | `pl.Float32`                        |
| Volume / size      | `pl.Int32`                          |
| Flags / categories | `pl.Categorical`                    |
| Date strings       | `pl.Utf8` (store as string in lake) |

**Null handling:**

```python
df = df.drop_nulls(["price", "size"])          # drop
df = df.with_columns(pl.col("x").fill_null(0)) # fill
```

---

## Dark Pool Domain Rules

### Trade Flag Handling

| Flag | Meaning              | Rule                                                                                                                                       |
| ---- | -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| `.C` | Cancel               | **Exclude** from all calculations                                                                                                          |
| `.Z` | Out of Sequence      | **Exclude** from VWAP and CVD                                                                                                              |
| `.T` | Form T (after-hours) | Exclude from intraday CVD; keep for block CVD                                                                                              |
| `.X` | Cross                | Include in block CVD if price-vs-VWAP direction is deterministic; exclude otherwise. Always add an inline comment explaining the decision. |

**Always filter `.C` first**, before any aggregation:

```python
df = df.filter(pl.col("canceled") != "t")
```

### Volume vs Price

- **Volume** = source of truth
- **Price** = secondary signal

### Trade Classification

- Retail: `trade_value < $10k` — exclude entirely (PFOF noise)
- Institutional / intraday: `trade_value >= $10k`
- Block: `average_price_trade`, `derivative_priced` — use price-vs-VWAP direction

### Noise Floor

```python
TIER_HARD_FLOOR_USD = 10_000  # exclude entirely — pure retail/PFOF
```

---

## Lake Ingestion — Critical Invariants

### Upload invariant (NEVER bypass)

Any CSV upload must ingest into **all three lakes**:

```python
# services/lake_ingestion.py
await stream_all_lakes(csv_path)
```

### Feed directory invariant

Every uploaded CSV must be persisted to `dark_pool_feed/`:

```python
# apps/lake/views.py
_persist_csv_to_feed_dir(filename, content)  # called before tempfile creation
```

### Deduplication

Lake merge always uses `keep="last"` on `["ticker", "date"]`:

```python
combined = pl.concat([existing, new_data]).unique(
    subset=["ticker", "date"], keep="last"
)
```

---

## Django + DRF Patterns (target stack)

### SSE Streaming in Django (replaces `EventSourceResponse`)

Never use `sse-starlette` in `apps/`. Django async views stream via `StreamingHttpResponse`:

```python
# apps/<app>/views.py
from django.http import StreamingHttpResponse
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated

class AnalysisStreamView(APIView):
    permission_classes = [IsAuthenticated]

    async def get(self, request):
        ticker = request.query_params.get("ticker", "").upper()
        min_dom = float(request.query_params.get("min_dom", 15.0))

        async def event_generator():
            # services/ layer is UNCHANGED — same async generators as FastAPI
            async for event in whale_main_service.run_analysis_stream(ticker, min_dom):
                yield f"event: {event['event']}\ndata: {event['data']}\n\n"

        response = StreamingHttpResponse(
            event_generator(),
            content_type="text/event-stream",
        )
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response
```

SSE event shapes are **identical** to FastAPI — `useSSE.ts` composable requires no changes.

### Blocking code → thread pool (Django async views)

```python
# Django equivalent of anyio.to_thread.run_sync()
from asgiref.sync import sync_to_async

result = await sync_to_async(blocking_polars_function)(arg1, arg2)
```

### DRF Serializers (replaces Pydantic schemas in routers)

```python
# apps/analysis/serializers.py
from rest_framework import serializers

class AnalysisRunSerializer(serializers.ModelSerializer):
    class Meta:
        model = AnalysisRun
        fields = ["id", "ticker", "mode", "min_dom", "status", "run_at", "chart_path"]
```

### URL registration

```python
# apps/<app>/urls.py
from django.urls import path
from . import views

urlpatterns = [
    path("analysis/stream", views.AnalysisStreamView.as_view()),
]

# flowradar/urls.py — include all app URLs
urlpatterns = [
    path("api/", include("apps.analysis.urls")),
    path("api/", include("apps.lake.urls")),
    # ...
]
```

### Pydantic in Django views (standalone — no DRF serializer needed for simple validation)

```python
from pydantic import BaseModel, ValidationError
import json

class AnalysisRequest(BaseModel):
    ticker: str
    min_dom: float = 15.0

class AnalysisStreamView(APIView):
    async def get(self, request):
        try:
            payload = AnalysisRequest(
                ticker=request.query_params.get("ticker", ""),
                min_dom=float(request.query_params.get("min_dom", 15.0)),
            )
        except ValidationError as e:
            return Response({"error": e.errors()}, status=422)
```

---

## Testing — Non-Negotiable

Every new feature (Django app, service, view, model) **must ship with tests**.
Tests are never optional and must be written in the same PR as the feature code.

### Test location

```
tests/
  <app_name>/          # one subdirectory per Django app
    __init__.py
    test_views.py      # integration tests — HTTP endpoints (mock all external I/O)
    test_<service>.py  # unit tests — service layer (mock external APIs / DB)
  integration/         # cross-app lake integrity tests
  main/ legacy/        # feed engine unit tests
```

### Required coverage for every new app

| What                 | Where                     | What to test                                                     |
| -------------------- | ------------------------- | ---------------------------------------------------------------- |
| DRF / async views    | `test_views.py`           | HTTP status codes, response shape, auth (401), user scoping      |
| SSE streaming views  | `test_views.py`           | `[ERROR]` on bad input, chunks streamed, DB state after stream   |
| Service functions    | `test_<service>.py`       | Happy path, partial failures return safe defaults (never raises) |
| Model create/cascade | `test_views.py` (via API) | FK cascade on delete, field defaults                             |

### Patterns

**SSE streaming — consume INSIDE the `with patch(...)` block:**

```python
# ✅ CORRECT — generator runs while mock is active
with patch("apps.foo.views.some_service.stream_fn", side_effect=_fake_gen):
    response = client.post("/api/foo/", ...)
    text = _collect_sse(response)          # ← INSIDE with block

# ❌ WRONG — mock is restored before generator runs
with patch(...):
    response = client.post("/api/foo/", ...)
_collect_sse(response)                     # ← outside with block — real API called
```

**Async service mocking:**

```python
from unittest.mock import AsyncMock, patch

with patch("services.foo_service.some_async_fn", new=AsyncMock(return_value={...})):
    result = await foo_service.my_function()
```

**Async generator mock (for SSE services):**

```python
async def _fake_stream(**kwargs):
    yield "chunk one"
    yield "chunk two"

with patch("apps.foo.views.bar_service.stream_fn", side_effect=_fake_stream):
    ...
```

**SSE consumer helper (copy this into every test module that tests streaming views):**

```python
import asyncio, inspect

def _collect_sse(response) -> str:
    if hasattr(response, "streaming_content"):
        content = response.streaming_content
        if inspect.isasyncgen(content):
            async def _drain() -> bytes:
                parts: list[bytes] = []
                async for chunk in content:
                    parts.append(chunk if isinstance(chunk, bytes) else chunk.encode())
                return b"".join(parts)
            return asyncio.run(_drain()).decode()
        return b"".join(content).decode()
    return response.content.decode()
```

**Implementation plan checklist — every phase must include tests:**
When writing an implementation plan (e.g. phases A/B/C/D), add a dedicated
**"Tests"** phase at the end. The plan is not complete without it. Example:

```
Phase A — Models + migration
Phase B — Service layer
Phase C — Views + URLs
Phase D — Frontend
Phase E — Tests  ← REQUIRED: views integration + service unit tests
```

### Running tests

```bash
source .venv/bin/activate
python -m pytest                          # full suite
python -m pytest tests/crypto/ -v        # single app
python -m pytest --tb=short -q           # compact output
```
