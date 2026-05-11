---
description: "Use when writing or modifying Python code: Django apps, DRF views, serializers, Polars lake ops, dark pool feed engines, services, or tests. Covers dark pool domain rules, Polars patterns, Django+DRF conventions, lake ingestion invariants, and code quality standards."
applyTo: "**/*.py"
---

# FlowRadar — Backend Instructions

---

> ⚠️ **MIGRATION IN PROGRESS**
>
> The backend is being migrated from **FastAPI → Django 5 + DRF**.
> Full plan: [`docs/migration/django-migration-plan.md`](../../docs/migration/django-migration-plan.md)
>
> **Frozen (FastAPI layer — `backend/` directory only):**
>
> - ❌ No new features in `backend/` — bug fixes only
> - ❌ No new SQLAlchemy models — `backend/models/` is frozen
> - ❌ No new tables via `init_db()` — SQLite schema is frozen
>
> **Active (Django layer — all new code goes here):**
>
> - ✅ New endpoints → `apps/<app>/views.py`
> - ✅ New models → `apps/<app>/models.py` + `manage.py makemigrations`
>
> **Framework-agnostic (never frozen — always editable):**
>
> - ✅ `whale_pool_feed.py`, Polars lake ops, `services/` — modify as needed for correctness or performance; preserve existing column contracts and lake schema

---

## Stack

### Current (FastAPI — read-only during migration)

- **Python 3.12.13** (venv at `.venv/`) — `source .venv/bin/activate`
- **FastAPI** — async, SSE streaming via `sse-starlette`
- **SQLAlchemy 2.0** — ORM for `whale_history.db` (SQLite)
- `backend/` directory — **DO NOT add new code here**

### Target (Django — all new code goes here)

- **Django 5.x + Django REST Framework** — API layer
- **PostgreSQL 16+** — replaces SQLite
- **django-allauth + simplejwt** — auth
- **dj-stripe** — billing and subscriptions
- **Django Admin** — management UI at `/admin`
- `apps/` directory — all new backend code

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
# backend/services/lake_ingestion.py
await stream_all_lakes(csv_path)
```

### Feed directory invariant

Every uploaded CSV must be persisted to `dark_pool_feed/`:

```python
# backend/routers/lake.py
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

## FastAPI Patterns (legacy — `backend/` only, no new code)

### SSE Streaming

All long-running operations (analysis, ingestion) stream via SSE:

```python
from sse_starlette.sse import EventSourceResponse

@router.post("/upload/main")
async def upload(file: UploadFile = File(...)) -> EventSourceResponse:
    return EventSourceResponse(stream_all_lakes(tmp_path))
```

SSE event shape:

```python
{"event": "log",       "data": "[MAIN] 🌊 Starting ingestion..."}
{"event": "integrity", "data": "🔬 Running checks..."}
{"event": "done",      "data": "✅ All lakes updated."}
{"event": "error",     "data": "❌ Something failed."}
```

### Blocking code → thread pool

Never block the event loop:

```python
import anyio
result = await anyio.to_thread.run_sync(blocking_function)
```
