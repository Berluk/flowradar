# FlowRadar — Django Backend Reference

> **Status:** Phase 1 skeleton — fill in during Phase 2 & 3.
> This document must be complete before Phase 3 (API Migration) begins.

---

## Project Structure

```
flowradar/                      ← Django project config
├── settings/
│   ├── base.py                 ← Shared settings (env-read, INSTALLED_APPS, DRF, CORS)
│   ├── development.py          ← DEBUG=True, PostgreSQL flowradar_dev
│   └── production.py           ← DEBUG=False, HTTPS, strict security
├── urls.py                     ← Root URL conf
├── asgi.py                     ← ASGI entry: uvicorn flowradar.asgi:application
└── wsgi.py                     ← WSGI fallback

apps/
├── analysis/                   ← AnalysisRun model + SSE analysis endpoints (Phase 1 ✅)
├── accounts/                   ← Custom User, allauth, JWT (Phase 2)
├── billing/                    ← dj-stripe, SubscriptionPlan (Phase 4)
├── lake/                       ← CSV upload + lake status (Phase 3)
├── market/                     ← Market quotes (Phase 3)
├── ai/                         ← Gemini SSE endpoints (Phase 3)
└── oi_swing/                   ← OI scanner endpoints (Phase 3)

services/                       ← Framework-agnostic services (Phase 3 move from backend/services/)
manage.py                       ← Django entry point
```

---

## Settings & Environment

**Active module:** `DJANGO_SETTINGS_MODULE=flowradar.settings.development`

**`.env` variables (development):**

| Key | Example | Purpose |
|---|---|---|
| `SECRET_KEY` | `django-dev-...` | Django secret key |
| `DEBUG` | `True` | Debug mode |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Allowed hosts |
| `DATABASE_URL` | `postgresql://localhost/flowradar_dev` | PostgreSQL connection |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173` | Vue dev server |
| `GEMINI_API_KEY` | `your-key` | Google Gemini AI |

Read via `django-environ`:
```python
# flowradar/settings/base.py
import environ
env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")
DATABASE_URL = env.db("DATABASE_URL")
```

---

## App Layout Convention

Every `apps/<name>/` follows this structure:

```
apps/<name>/
├── __init__.py
├── apps.py          ← AppConfig with name = "apps.<name>"
├── models.py        ← Django ORM models
├── serializers.py   ← DRF serializers
├── views.py         ← DRF APIViews / ViewSets
├── urls.py          ← App-level URL conf (included in flowradar/urls.py)
├── admin.py         ← Django Admin registration
├── tests.py         ← or tests/ directory
└── migrations/
    └── 0001_initial.py
```

**AppConfig pattern (required for `apps.*` namespace):**
```python
# apps/<name>/apps.py
from django.apps import AppConfig

class MyConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.<name>"           # ← must match INSTALLED_APPS entry
    verbose_name = "My App"
```

**Add to `INSTALLED_APPS` in `flowradar/settings/base.py`:**
```python
LOCAL_APPS = [
    "apps.analysis",
    "apps.accounts",   # Phase 2
    "apps.billing",    # Phase 4
    # ... add each app here
]
```

**Include URLs in `flowradar/urls.py`:**
```python
from django.urls import include, path

urlpatterns = [
    ...
    path("api/", include("apps.analysis.urls")),
    path("api/", include("apps.lake.urls")),
    # etc.
]
```

---

## DRF View Patterns

### Standard REST endpoint (no SSE)

```python
# apps/analysis/views.py
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

class AnalysisRunListView(APIView):
    """GET /api/history — paginated list of analysis runs."""

    def get(self, request):
        runs = AnalysisRun.objects.order_by("-run_at")[:50]
        serializer = AnalysisRunSerializer(runs, many=True)
        return Response(serializer.data)
```

### SSE Streaming endpoint (async)

Replace `sse-starlette` `EventSourceResponse` with Django async `StreamingHttpResponse`:

```python
# apps/analysis/views.py
from django.http import StreamingHttpResponse
from rest_framework.views import APIView

class AnalysisStreamView(APIView):
    """GET /api/analysis/stream — SSE analysis stream."""

    async def get(self, request):
        ticker = request.query_params.get("ticker", "").upper()
        min_dom = float(request.query_params.get("min_dom", 15.0))

        async def event_generator():
            # whale_main_service.run_analysis_stream() is UNCHANGED
            async for event in whale_main_service.run_analysis_stream(ticker, min_dom):
                yield f"event: {event['event']}\ndata: {event['data']}\n\n"

        response = StreamingHttpResponse(
            event_generator(),
            content_type="text/event-stream",
        )
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"   # disable nginx buffering
        return response
```

**Key SSE headers (must be set on every SSE response):**
```python
response["Cache-Control"] = "no-cache"
response["X-Accel-Buffering"] = "no"
response["Access-Control-Allow-Origin"] = "*"   # or specific origin
```

**ASGI required for async views.**
`ASGI_APPLICATION = "flowradar.asgi.application"` is already set in `base.py`.

---

## URL Conventions

All existing `/api/*` URLs are preserved — Vue frontend requires **zero URL changes**.

```python
# flowradar/urls.py — root URL conf
urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/health", health),                         # built-in, no app
    path("api/", include("apps.analysis.urls")),
    path("api/", include("apps.lake.urls")),
    path("api/", include("apps.market.urls")),
    path("api/", include("apps.ai.urls")),
    path("api/v1/", include("apps.oi_swing.urls")),
    path("api/auth/", include("apps.accounts.urls")),  # Phase 2
]
```

Each app's `urls.py` uses the tail of the URL:
```python
# apps/analysis/urls.py
from django.urls import path
from . import views

urlpatterns = [
    path("analysis/stream", views.AnalysisStreamView.as_view()),
    path("analysis/beta/stream", views.BetaAnalysisStreamView.as_view()),
    path("history", views.HistoryListView.as_view()),
    path("history/<int:pk>", views.HistoryDetailView.as_view()),
]
```

---

## Error Response Format

DRF default error format — keep consistent across all endpoints:

```json
{ "detail": "Not found." }
{ "detail": "Authentication credentials were not provided." }
{ "field_name": ["This field is required."] }
```

For custom errors:
```python
from rest_framework.exceptions import ValidationError
raise ValidationError({"ticker": "Ticker not found in lake."})
```

For plan gating (Phase 4):
```python
return Response(
    {"code": "plan_required", "detail": "Upgrade to Pro to access this feature."},
    status=status.HTTP_403_FORBIDDEN,
)
```

---

## DRF Serializer Pattern

```python
# apps/analysis/serializers.py
from rest_framework import serializers
from .models import AnalysisRun

class AnalysisRunSerializer(serializers.ModelSerializer):
    class Meta:
        model = AnalysisRun
        fields = ["id", "run_at", "ticker", "mode", "min_dom",
                  "chart_path", "status", "summary_json", "ai_interpretation"]
        read_only_fields = ["id", "run_at"]
```

---

## Authentication (Phase 2)

> TODO — fill in after Phase 2 is implemented.

JWT tokens issued by `djangorestframework-simplejwt`.

**Token lifetime (planned):**
- Access token: 60 minutes
- Refresh token: 7 days

**Endpoints:**
- `POST /api/auth/register` — registration
- `POST /api/auth/login` → `{ access, refresh }`
- `POST /api/auth/token/refresh` → `{ access }`
- `GET /api/auth/me` → current user profile

**Adding auth to a view:**
```python
from rest_framework.permissions import IsAuthenticated

class ProtectedView(APIView):
    permission_classes = [IsAuthenticated]
    ...
```

**SSE auth note:**
Browser `EventSource` does not support custom headers. Strategy TBD — see
`vue-fe-reference.md`. Options: short-lived URL token or `httpOnly` cookie.

---

## Django Admin

Admin is registered at `/admin/`. Superuser created during setup:
```bash
python manage.py createsuperuser
# or: make django-admin-superuser
```

Each app registers its models in `apps/<name>/admin.py` using `@admin.register(Model)`.

---

## Makefile Commands

| Command | Description |
|---|---|
| `make django` | Start Django dev server on port 8000 |
| `make django-check` | Run `manage.py check` (system checks) |
| `make django-migrate` | `makemigrations` + `migrate` |
| `make migrate` | `manage.py migrate` only |
| `make migrate-data` | Dry-run SQLite → PostgreSQL migration |
| `make migrate-data-apply` | Apply SQLite → PostgreSQL migration |
| `make django-admin-superuser` | Create admin superuser interactively |

---

## Parquet Lake Paths

Lake paths are in `settings/base.py` and accessible anywhere in Django:

```python
from django.conf import settings
import polars as pl

df = pl.read_parquet(settings.LAKE_MAIN)
```

**Settings:**
```python
BASE_DIR = Path(__file__).resolve().parent.parent.parent  # repo root
LAKE_MAIN   = BASE_DIR / "whale_pool_lake.parquet"
LAKE_LEGACY = BASE_DIR / "whale_pool_lake_legacy.parquet"
LAKE_BETA   = BASE_DIR / "whale_pool_lake_beta.parquet"
DARK_POOL_FEED_DIR = BASE_DIR / "dark_pool_feed"
CHARTS_DIR = {
    "main":   BASE_DIR / "charts_whale",
    "legacy": BASE_DIR / "charts_whale_legacy",
    "beta":   BASE_DIR / "charts_whale_beta",
}
```

---

## Running Django Alongside FastAPI (Phase 1–2)

During migration, both servers can run independently:

```bash
# FastAPI (port 8000 — current production)
uvicorn backend.main:app --port 8000 --reload

# Django (port 8001 — migration target)
python manage.py runserver 8001
# or: uvicorn flowradar.asgi:application --port 8001 --reload
```

Django takes over port 8000 in Phase 3 when `start.sh` is updated.

---

## Testing

`pytest.ini` already has:
```ini
DJANGO_SETTINGS_MODULE = flowradar.settings.development
```

For Django-specific tests, use `pytest-django`:
```python
import pytest
from django.test import Client

@pytest.mark.django_db
def test_health():
    client = Client()
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
```

Existing Polars/unit tests in `tests/` run unchanged — they don't touch Django.
