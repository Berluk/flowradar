# FlowRadar — Backend Instructions

---

## Stack

- **Python 3.10.7** (venv at `env/`) — `source env/bin/activate`
- **FastAPI** — async, SSE streaming via `sse-starlette`
- **Polars** — primary data library (lake ops, analytics)
- **Pandas** — only where forced by external libs (yfinance, matplotlib)
- **SQLite** — `whale_history.db` via `backend/db/database.py`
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

| Column type | Dtype |
|---|---|
| Prices | `pl.Float32` |
| Volume / size | `pl.Int32` |
| Flags / categories | `pl.Categorical` |
| Date strings | `pl.Utf8` (store as string in lake) |

**Null handling:**
```python
df = df.drop_nulls(["price", "size"])          # drop
df = df.with_columns(pl.col("x").fill_null(0)) # fill
```

---

## Dark Pool Domain Rules

### Trade Flag Handling

| Flag | Meaning | Rule |
|---|---|---|
| `.C` | Cancel | **Exclude** from all calculations |
| `.Z` | Out of Sequence | **Exclude** from VWAP and CVD |
| `.T` | Form T (after-hours) | Exclude from intraday CVD; keep for block CVD |
| `.X` | Cross | Context-dependent — document explicitly in code |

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

## FastAPI Patterns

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

---

## Testing

### Structure
```
tests/
├── main/         # Unit tests for whale_pool_feed.py
├── legacy/       # Unit tests for whale_pool_feed_legacy.py
└── integration/  # Lake completeness + calendar integrity (require real files)
```

### Rules
- Test every non-trivial filter or aggregation
- Edge cases required: empty DataFrame, unexpected flags, NaN, outliers
- Integration tests marked `@pytest.mark.integration`

### Reference test pattern
```python
import polars as pl
import pytest

def test_cancel_trades_excluded() -> None:
    """Cancelled trades (.C flag) must be excluded from CVD."""
    df = pl.DataFrame({"canceled": ["t", "f", "f"], "size": [100, 200, 300]})
    result = df.filter(pl.col("canceled") != "t")
    assert len(result) == 2
    assert result["size"].sum() == 500
```

### Run commands
```bash
# Unit tests
python -m pytest tests/main/ tests/legacy/ -v --tb=short 2>&1 | tail -30

# Integration tests (requires real lake files)
python -m pytest tests/integration/ -m integration -v --tb=short 2>&1 | tail -30

# Integrity check only
python lake_integrity.py 2>&1
```

---

## Backend File Map

| File | Responsibility |
|---|---|
| `backend/main.py` | FastAPI app, router registration |
| `backend/routers/lake.py` | Universal CSV upload (`_handle_upload`, `_persist_csv_to_feed_dir`) |
| `backend/routers/lake_beta.py` | Beta upload — delegates to `_handle_upload` |
| `backend/routers/analysis.py` | SSE analysis stream (main) |
| `backend/routers/analysis_beta.py` | SSE analysis stream (beta) |
| `backend/routers/history.py` | Analysis run history |
| `backend/routers/market_quotes.py` | Live market data |
| `backend/routers/ai_analysis.py` | Gemini AI narrative |
| `backend/services/lake_ingestion.py` | ★ `stream_all_lakes()` — THE upload invariant |
| `backend/services/whale_main_service.py` | Wrapper for `whale_pool_feed.py` |
| `backend/services/whale_legacy_service.py` | Wrapper for `whale_pool_feed_legacy.py` |
| `backend/services/whale_beta_service.py` | Wrapper for `whale_pool_feed_beta.py` |
| `backend/services/gemini_service.py` | Gemini API calls |
| `backend/services/market_quotes_service.py` | yfinance / market data |
| `backend/db/database.py` | SQLite setup |
| `backend/models/analysis_run.py` | SQLAlchemy model |
| `whale_pool_feed.py` | Main lake engine (tiered CVD, dual-stream) |
| `whale_pool_feed_legacy.py` | Legacy lake engine |
| `whale_pool_feed_beta.py` | Beta lake engine |
| `lake_integrity.py` | Post-ingest integrity checks |

