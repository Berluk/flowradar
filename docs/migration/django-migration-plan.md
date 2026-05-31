# FlowRadar — Django Migration Plan

> ⚠️ **TODO — Before execution begins:**
> This document covers the backend migration strategy and phased execution plan.
> Two companion documents must be written before Phase 3 starts:
>
> - **`docs/migration/django-be-reference.md`** — ✅ Created in Phase 1. Fill in
>   DRF patterns, SSE implementation guide, and auth conventions during Phase 2 & 3.
>
> - **`docs/migration/vue-fe-reference.md`** — ✅ Written in Phase 2.
>   Documents: auth store, protected routes, token handling, login/register views,
>   SSE auth decision (open — resolve before Phase 3).

---

## Decision Summary

Migrate FlowRadar's backend from **FastAPI + SQLAlchemy + SQLite** to
**Django 5.x + Django REST Framework + PostgreSQL**.

| | Before | After |
|---|---|---|
| Web framework | FastAPI 0.115 | Django 5.x |
| API layer | FastAPI routers + Pydantic | Django REST Framework |
| Database | SQLite (`whale_history.db`) | PostgreSQL 16+ |
| Schema migrations | Hand-rolled `ALTER TABLE` in `init_db()` | `manage.py makemigrations` |
| Auth | None (no user accounts) | `django-allauth` + `djangorestframework-simplejwt` |
| Billing | None | `dj-stripe` |
| Admin panel | None | Django Admin |
| ASGI server | Uvicorn (FastAPI) | Uvicorn (Django ASGI) |
| Frontend | Vue 3 (unchanged) | Vue 3 (auth layer added) |
| Core algorithms | Polars + Parquet (unchanged) | Polars + Parquet (unchanged) |

Rationale: see [ADR-002](../adr/ADR-002-migrate-to-django-drf.md)
PostgreSQL rationale: see [ADR-001](../adr/ADR-001-migrate-to-postgresql.md)

---

## Architecture: As-Is → To-Be

### Current (FastAPI)

```
┌─────────────────────────────────────────────────────────┐
│  Vue 3 SPA  (localhost:5173)                            │
│  Pinia stores → EventSource / fetch → /api/*            │
└────────────────────────┬────────────────────────────────┘
                         │ HTTP / SSE
┌────────────────────────▼────────────────────────────────┐
│  FastAPI  (uvicorn, localhost:8000)                      │
│  ├── routers/ (8 routers, sse-starlette)                 │
│  ├── services/ (whale_*_service.py — stdout capture)     │
│  ├── db/ (SQLAlchemy + SQLite)                           │
│  └── models/ (AnalysisRun)                              │
└────────────────────────┬────────────────────────────────┘
                         │ direct Python import
┌────────────────────────▼────────────────────────────────┐
│  Core Logic  (repo root — framework-agnostic)            │
│  ├── whale_pool_feed.py        (906 lines)               │
│  ├── whale_pool_feed_beta.py   (1123 lines)              │
│  ├── whale_pool_feed_legacy.py (340 lines)               │
│  ├── oi_swing_scanner.py       (843 lines)               │
│  ├── oi_confluence_service.py  (739 lines)               │
│  └── Parquet lakes (3×)                                  │
└─────────────────────────────────────────────────────────┘
```

### Target (Django + DRF)

```
┌─────────────────────────────────────────────────────────┐
│  Vue 3 SPA  (localhost:5173)                            │
│  + authStore (new) + protected routes + JWT header      │
└────────────────────────┬────────────────────────────────┘
                         │ HTTP / SSE
┌────────────────────────▼────────────────────────────────┐
│  Django 5 + DRF  (uvicorn ASGI, localhost:8000)          │
│                                                          │
│  /admin/*     → Django Admin                             │
│  /api/auth/*  → allauth + simplejwt                      │
│  /api/*       → DRF APIViews + async StreamingResponse   │
│                                                          │
│  apps/                                                   │
│  ├── accounts/   (User, allauth, JWT)                    │
│  ├── billing/    (dj-stripe, SubscriptionPlan)           │
│  ├── analysis/   (AnalysisRun, SSE stream endpoints)     │
│  ├── lake/       (CSV upload, lake status)               │
│  ├── market/     (market quotes)                         │
│  ├── ai/         (Gemini SSE endpoints)                  │
│  └── oi_swing/   (OI scanner endpoints)                  │
│                                                          │
│  settings/                                               │
│  ├── base.py / development.py / production.py            │
│                                                          │
│  PostgreSQL  ←── django migrations                       │
└────────────────────────┬────────────────────────────────┘
                         │ direct Python import (unchanged)
┌────────────────────────▼────────────────────────────────┐
│  Core Logic  (repo root — UNCHANGED)                     │
│  ├── whale_pool_feed.py                                  │
│  ├── whale_pool_feed_beta.py                             │
│  ├── whale_pool_feed_legacy.py                           │
│  ├── oi_swing_scanner.py                                 │
│  ├── oi_confluence_service.py                            │
│  └── Parquet lakes (3×)                                  │
└─────────────────────────────────────────────────────────┘
```

---

## Target Directory Structure

```
flowradar/
│
├── apps/                              ← Django apps (new)
│   ├── accounts/                      ← User model, allauth, JWT
│   │   ├── models.py                  ← Custom User extending AbstractUser
│   │   ├── serializers.py
│   │   ├── views.py
│   │   └── migrations/
│   ├── billing/                       ← dj-stripe, plans, subscriptions
│   │   ├── models.py                  ← SubscriptionPlan
│   │   ├── views.py                   ← Stripe webhook handler
│   │   └── migrations/
│   ├── analysis/                      ← AnalysisRun + SSE analysis endpoints
│   │   ├── models.py                  ← AnalysisRun (migrated from SQLAlchemy)
│   │   ├── serializers.py             ← RunSerializer (replaces RunSchema Pydantic)
│   │   ├── views.py                   ← SSE stream views (async StreamingHttpResponse)
│   │   └── migrations/
│   ├── lake/                          ← CSV upload + lake status
│   │   ├── views.py
│   │   └── migrations/
│   ├── market/                        ← Market quotes
│   │   └── views.py
│   ├── ai/                            ← Gemini SSE endpoints
│   │   └── views.py
│   └── oi_swing/                      ← OI scanner endpoints
│       └── views.py
│
├── flowradar/                         ← Django project config (new)
│   ├── settings/
│   │   ├── base.py                    ← Shared settings
│   │   ├── development.py             ← DEBUG=True, SQLite fallback (optional)
│   │   └── production.py             ← PostgreSQL, HTTPS, email backend
│   ├── urls.py                        ← Root URL conf
│   ├── asgi.py                        ← ASGI entry point (replaces backend/main.py)
│   └── wsgi.py
│
├── services/                          ← Moved from backend/services/ (unchanged logic)
│   ├── whale_main_service.py
│   ├── whale_legacy_service.py
│   ├── whale_beta_service.py
│   ├── lake_ingestion.py
│   ├── dark_pool_ai_service.py
│   ├── oi_swing_ai_service.py
│   └── market_quotes_service.py
│
│   ── UNCHANGED (core algorithms) ─────────────────────────
├── whale_pool_feed.py
├── whale_pool_feed_beta.py
├── whale_pool_feed_legacy.py
├── oi_swing_scanner.py
├── oi_confluence_service.py
├── lake_integrity.py
├── bulk_udpate_db_data.py
├── opex_calendar.py
├── cleanup_charts.py
├── config.py
├── dark_pool_feed/
├── whale_pool_lake.parquet
├── whale_pool_lake_legacy.parquet
├── whale_pool_lake_beta.parquet
│   ────────────────────────────────────────────────────────
│
├── frontend/                          ← UNCHANGED except auth additions
│   └── src/
│       ├── stores/
│       │   └── authStore.ts           ← NEW: user state, token, login/logout
│       ├── views/
│       │   ├── LoginView.vue          ← NEW
│       │   └── RegisterView.vue       ← NEW
│       ├── composables/
│       │   └── useAuth.ts             ← NEW: JWT token lifecycle
│       └── router/
│           └── index.ts               ← UPDATE: add auth guards on protected routes
│
├── docs/
│   ├── adr/                           ← Architecture Decision Records
│   ├── migration/                     ← This file + BE/FE reference docs (TODO)
│   └── architecture/                  ← System diagrams
│
├── tests/                             ← UPDATE imports after migration
│   ├── main/
│   ├── legacy/
│   ├── integration/
│   └── swing/
│
├── manage.py                          ← NEW (Django entry point)
├── pyproject.toml                     ← dependencies (uv — replaces backend/requirements.txt)
├── uv.lock                            ← pinned dependency lockfile
├── start.sh                           ← UPDATE: uvicorn flowradar.asgi:application
├── stop.sh                            ← unchanged logic
└── Makefile                           ← UPDATE: add manage.py commands
```

---

## Current Endpoint Map → DRF Target

All URL prefixes are preserved — Vue frontend requires zero URL changes.

| Current (FastAPI) | Method | Description | Django app | SSE? |
|---|---|---|---|---|
| `/api/analysis/stream` | GET | Main + Legacy analysis stream | `apps/analysis` | ✅ |
| `/api/analysis/beta/stream` | GET | Beta analysis stream | `apps/analysis` | ✅ |
| `/api/lake/upload/main` | POST | Upload CSV → all 3 lakes | `apps/lake` | ✅ |
| `/api/lake/upload/legacy` | POST | Upload CSV → all 3 lakes (alias) | `apps/lake` | ✅ |
| `/api/lake/beta/upload` | POST | Upload CSV → all 3 lakes (alias) | `apps/lake` | ✅ |
| `/api/lake/status` | GET | Lake session counts (3 lakes) | `apps/lake` | ❌ |
| `/api/history` | GET | Paginated analysis run history | `apps/analysis` | ❌ |
| `/api/history/{id}` | GET | Single run detail | `apps/analysis` | ❌ |
| `/api/history/{id}` | DELETE | Delete run record | `apps/analysis` | ❌ |
| `/api/market-quotes` | GET | Cached Yahoo Finance index quotes | `apps/market` | ❌ |
| `/api/ai/interpret` | POST | Gemini AI SSE stream | `apps/ai` | ✅ |
| `/api/ai/save/{run_id}` | PATCH | Persist AI interpretation to DB | `apps/ai` | ❌ |
| `/api/v1/swing/files` | GET | List OI CSV files on disk | `apps/oi_swing` | ❌ |
| `/api/v1/swing/scan` | POST | Upload + scan OI chain CSV | `apps/oi_swing` | ❌ |
| `/api/v1/swing/scan-from-disk` | POST | Scan existing OI file | `apps/oi_swing` | ❌ |
| `/api/v1/swing/analyze/batch` | POST | Gemini batch OI summary | `apps/oi_swing` | ✅ |
| `/api/v1/swing/analyze/ticker` | POST | Gemini single OI deep-dive | `apps/oi_swing` | ✅ |
| `/api/health` | GET | Health check | `flowradar/urls.py` | ❌ |
| `/api/charts/main/*` | STATIC | Chart images — main | Django `MEDIA_ROOT` | — |
| `/api/charts/legacy/*` | STATIC | Chart images — legacy | Django `MEDIA_ROOT` | — |
| `/api/charts/beta/*` | STATIC | Chart images — beta | Django `MEDIA_ROOT` | — |

**New endpoints (not in FastAPI):**

| Endpoint | Method | Description | Django app |
|---|---|---|---|
| `/api/auth/register` | POST | User registration | `apps/accounts` |
| `/api/auth/login` | POST | Email + password → JWT pair | `apps/accounts` |
| `/api/auth/token/refresh` | POST | Refresh JWT access token | `apps/accounts` |
| `/api/auth/me` | GET | Current user profile | `apps/accounts` |
| `/admin/*` | — | Django Admin panel | Built-in |

---

## Frontend Changes Required

> ⚠️ Detailed FE reference: `docs/migration/vue-fe-reference.md` (TODO — write before Phase 3)

### New files

| File | Purpose |
|---|---|
| `frontend/src/stores/authStore.ts` | Pinia store: `user`, `token`, `isAuthenticated`, `login()`, `logout()` |
| `frontend/src/composables/useAuth.ts` | JWT lifecycle: store token in `localStorage`, attach to all API calls, auto-refresh |
| `frontend/src/views/LoginView.vue` | Login form (email + password) |
| `frontend/src/views/RegisterView.vue` | Registration form |

### Files to update

| File | Change |
|---|---|
| `frontend/src/router/index.ts` | Add `meta: { requiresAuth: true }` + navigation guard to protected routes |
| `frontend/src/stores/analysisStore.ts` | Add `Authorization: Bearer <token>` header to all `fetch` / `EventSource` calls |
| `frontend/src/stores/betaStore.ts` | Same as above |
| `frontend/src/stores/swingStore.ts` | Same as above |
| `frontend/src/stores/marketQuotesStore.ts` | Same as above |
| `frontend/src/composables/useSSE.ts` | Pass JWT token in URL query param or custom header (EventSource limitation) |
| `frontend/src/i18n/en.ts` | Add auth-related strings (login, logout, register, session expired…) |
| `frontend/src/i18n/pl.ts` | Same in Polish |

### SSE auth note

Browser `EventSource` API does not support custom headers. Two options:
1. **Short-lived URL token** — generate a one-time token for each SSE stream URL
2. **Cookie-based auth** — simpler: use `httpOnly` cookie alongside JWT (recommended)

Decision should be recorded in `vue-fe-reference.md` before Phase 3.

---

## Phase 0: Pre-Migration Preparation

**Duration:** 1-2 days | **Risk:** Low

### Goals
- Protect current working state
- Validate all tests pass before any code changes
- Set up local PostgreSQL

### Checklist

- ✅ Run full test suite — confirm 0 failures: `pytest tests/` (293 passed, 2026-03-20)
- ✅ Git tag current state: `git tag v-pre-django-migration`
- ✅ Backup all Parquet lakes to `backups/` with manual timestamp prefix (`pre_migration_*_20260320_*.parquet`)
- ✅ Backup `whale_history.db` → `backups/whale_history_pre_migration.db`
- ✅ Install PostgreSQL locally (ARM Homebrew: `brew install postgresql@16`)
- ✅ Create local dev database: `createdb flowradar_dev` (UTF8, owner: lukasz)
- ✅ Migrate to `uv`: `pyproject.toml` + `uv.lock` replace `backend/requirements.txt`
- ✅ `psycopg2-binary` added to `pyproject.toml` — already installed via `uv sync`
- ✅ Python upgraded: 3.10.7 x86_64 → 3.12.13 arm64 (native Apple Silicon)
- ✅ Confirm `start.sh` / `stop.sh` work as expected (baseline — `/api/health` → 200 OK)

---

## Phase 1: Django Foundation + PostgreSQL

**Duration:** Week 1 | **Risk:** Low — FastAPI still running in parallel

### Goals
- Working Django project alongside FastAPI (both importable)
- PostgreSQL running with migrated `AnalysisRun` table
- Django Admin accessible at `/admin`
- Parquet lake paths working from Django's working directory

### New dependencies

```
Django>=5.0
djangorestframework>=3.15
django-cors-headers>=4.3
psycopg2-binary>=2.9
django-environ>=0.11          # settings from .env
whitenoise>=6.7               # static file serving (charts)
```

### Checklist

- ✅ `django-admin startproject flowradar .` (repo root as project root)
- ✅ Create `flowradar/settings/base.py`, `development.py`, `production.py`
- ✅ Configure `DATABASES` pointing to `flowradar_dev` PostgreSQL
- ✅ Configure `django-cors-headers` — same origins as current `CORSMiddleware`:
      `CORS_ALLOWED_ORIGINS = ["http://localhost:5173", "http://localhost:3000"]`
- ✅ Configure `ASGI_APPLICATION = "flowradar.asgi.application"` for async view support
- ✅ Configure `whitenoise` for chart static file serving:
      `WHITENOISE_ROOT` or custom `MEDIA_ROOT` for `charts_whale/`, `charts_whale_legacy/`, `charts_whale_beta/`
- ✅ Create `apps/analysis/` app — migrate `AnalysisRun` model from SQLAlchemy to Django ORM
- ✅ Write data migration script: `scripts/migrate_sqlite_to_pg.py`
      reads `whale_history.db` → inserts rows into PostgreSQL `analysis_runs`
- ✅ Run `manage.py makemigrations && manage.py migrate` — verify schema in PostgreSQL
- ✅ Register `AnalysisRun` in Django Admin — verify `/admin` works
- ✅ Verify Parquet lake absolute paths work: `LAKE_ROOT = Path(settings.BASE_DIR)` pattern
- ✅ Verify `manage.py runserver` starts without errors
- ✅ FastAPI still starts independently via `uvicorn backend.main:app` (no regression)

### Key setting pattern for Parquet paths

```python
# flowradar/settings/base.py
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

## Phase 2: Authentication + User Model

**Duration:** Week 2 | **Risk:** Medium — new auth endpoints, FE changes required

### Goals
- Working login / register / logout cycle
- JWT tokens issued and validated by DRF
- Vue auth store connected
- Protected routes in Vue Router

### New dependencies

```
django-allauth>=65.0
djangorestframework-simplejwt>=5.3
dj-rest-auth>=7.0              # DRF-friendly auth endpoints (wraps allauth)
```

### Checklist

**Backend:**
- [x] Create `apps/accounts/` app
- [x] Custom `User` model extending `AbstractUser`:
      add `plan_tier = CharField(default="free")`, `is_beta_tester = BooleanField(default=False)`
- [x] `AUTH_USER_MODEL = "accounts.User"` in `settings/base.py`
      ⚠️ Must be set before first migration — cannot change later without resetting DB
- [x] Configure `django-allauth` + `djangorestframework-simplejwt`:
      endpoints: `/api/auth/register`, `/api/auth/login`, `/api/auth/token/refresh`
      Note: custom DRF views used instead of dj-rest-auth (simpler, no version compat issues)
- [x] Configure `djangorestframework-simplejwt`:
      `ACCESS_TOKEN_LIFETIME = timedelta(minutes=60)`, `REFRESH_TOKEN_LIFETIME = timedelta(days=7)`
- [x] Add `GET /api/auth/me` endpoint returning current user profile
- [x] Register `User` model in Django Admin
- [x] `manage.py makemigrations accounts && manage.py migrate`
- [x] Manual test: register → login → get `/api/auth/me` → token refresh cycle ✅ 2026-03-20

**Frontend (see `vue-fe-reference.md` when written):**
- [x] `stores/authStore.ts` — `user`, `accessToken`, `isAuthenticated`, `login()`, `logout()`, `fetchMe()`
- [x] `composables/useAuth.ts` — store token in `localStorage`, attach `Authorization: Bearer` to all requests,
      intercept 401 → refresh → retry → redirect to login if refresh fails
- [x] `views/LoginView.vue` — email/password form, calls `authStore.login()`
- [x] `views/RegisterView.vue` — registration form
- [x] `router/index.ts` — `beforeEach` guard: if `meta.requiresAuth` and not `isAuthenticated` → redirect `/login`
- [x] Add route `/login` and `/register` without auth guard
- [x] Mark all existing routes as `meta: { requiresAuth: true }`
- [x] i18n: add auth strings to `en.ts` and `pl.ts`

---

## Phase 3: API Migration (FastAPI → DRF) ✅ DONE 2026-03-20

**Duration:** Weeks 3-4 | **Risk:** High — core application functionality

### Goals
- [x] All 17 API endpoints re-implemented in DRF
- [x] SSE streaming working via Django async views
- [x] All existing tests passing against new implementation (293 passed)
- [x] FastAPI removed (`backend/` directory deleted)

### New dependencies

```
anyio>=4.0           # keep — used in services/ for thread offloading
django-anyio          # if needed for anyio integration in Django context
```

### SSE Implementation Pattern (Django)

The critical technical change. Replace `sse-starlette` `EventSourceResponse` with
Django async `StreamingHttpResponse`:

```python
# apps/analysis/views.py — SSE pattern for Django
from django.http import StreamingHttpResponse
from asgiref.sync import sync_to_async

class AnalysisStreamView(APIView):
    permission_classes = [IsAuthenticated]

    async def get(self, request):
        ticker = request.query_params.get("ticker", "").upper()
        min_dom = float(request.query_params.get("min_dom", 15.0))

        async def event_generator():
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

`whale_main_service.run_analysis_stream()` is **unchanged** — only the wrapper changes.

### Migration order (lowest risk first)

1. **`/api/health`** — trivial, no service dependency, validates Django URLs work
2. **`/api/lake/status`** — read-only, Parquet stat, no SSE
3. **`/api/history`** (GET, DELETE) — simple CRUD, AnalysisRun already in Django ORM
4. **`/api/market-quotes`** — stateless, no DB, validates async view pattern
5. **`/api/lake/upload/*`** — SSE, file upload, validates SSE pattern end-to-end
6. **`/api/analysis/stream`** — SSE, main whale analysis (most critical, do after SSE validated)
7. **`/api/analysis/beta/stream`** — SSE, beta variant
8. **`/api/ai/interpret`** and **`/api/ai/save`** — SSE + DB write
9. **`/api/v1/swing/*`** — OI scanner (5 endpoints, most complex, do last)

### Per-endpoint checklist (repeat for each endpoint above)

- [x] Write DRF view in appropriate `apps/<app>/views.py`
- [x] Write DRF serializer if needed
- [x] Register URL in `apps/<app>/urls.py` and include in `flowradar/urls.py`
- [x] Manual test against Vue frontend (confirm UI works)
- [x] Update pytest tests to use Django test client
- [x] Mark FastAPI router as deprecated with `# DEPRECATED — replaced in Phase 3`

### After all endpoints migrated

- [x] Full test suite passes: `pytest tests/` — 293 passed ✅ 2026-03-20
- [x] Vue frontend works end-to-end (all views, SSE streams, chart loading) ✅ 2026-03-20
- [x] Remove `backend/` directory entirely ✅ 2026-03-20
- [x] Remove `sse-starlette`, `fastapi`, `sqlalchemy` from `pyproject.toml` ✅ 2026-03-20
- [x] Update `start.sh`: `uvicorn flowradar.asgi:application --port 8000 --reload` ✅ 2026-03-20
- [x] Update `Makefile`: replace `uvicorn backend.main:app` with Django commands ✅ 2026-03-20
- [x] Update `copilot-instructions.md`: new project map, new stack table ✅ 2026-03-20

---

> ## ⏸️ PAUSED HERE — 2026-04-09
>
> **Phases 0–3 are fully complete.**
> The app is running on Django 5 + DRF + PostgreSQL. FastAPI has been deleted.
> 293 tests pass. All endpoints live. Auth (JWT) live. Vue frontend fully connected.
>
> **Why paused:** The branch has accumulated a lot of side work beyond its original scope.
> Before proceeding with Phase 4 (Billing), the current state will be committed, pushed,
> and merged to `main`. Phase 4 starts on a clean new branch.
>
> **Next branch:** `feature/portfolio-assistant` — AI portfolio assistant (Claude Sonnet 4.6).
> Plan: [`docs/portfolio-assistant-plan.md`](../portfolio-assistant-plan.md)
>
> Phase 4 (dj-stripe) and Phase 5 (production hardening) remain in backlog.

---

## Phase 4: Billing + Subscriptions

**Duration:** Week 5 | **Risk:** Medium — external Stripe API integration

### Goals
- Stripe products and plans synced to Django
- Basic subscription lifecycle: free → paid → cancel
- Stripe webhooks processed reliably
- Django Admin shows customer and subscription state

### New dependencies

```
dj-stripe>=2.9
celery>=5.3          # background task processing for webhooks
redis>=5.0           # Celery broker + result backend
```

### Checklist

**Infrastructure:**
- [ ] Set up Redis locally (`brew install redis` or Docker)
- [ ] Configure Celery in `flowradar/celery.py`
- [ ] `CELERY_BROKER_URL = "redis://localhost:6379/0"` in settings

**dj-stripe setup:**
- [ ] `STRIPE_LIVE_SECRET_KEY`, `STRIPE_TEST_SECRET_KEY`, `DJSTRIPE_WEBHOOK_SECRET` in `.env`
- [ ] `python manage.py djstripe_sync_plans_from_stripe` — import existing Stripe products
- [ ] Create `apps/billing/` app
- [ ] `SubscriptionPlan` model: `name`, `stripe_price_id`, `tier` (`free|pro|analyst`)
- [ ] Stripe webhook endpoint: `POST /api/billing/webhook` (handles `customer.subscription.*`, `invoice.*`)
- [ ] Register `djstripe` models in Django Admin

**Feature gating:**
- [ ] DRF permission class: `HasActivePlan(plan_tier="pro")` — blocks free users from pro endpoints
- [ ] Apply to analysis endpoints with a documented list of which endpoints require which tier
- [ ] Frontend: show upgrade prompt when 403 is returned with `{"code": "plan_required"}`

---

## Phase 5: Production Hardening

**Duration:** Week 6 | **Risk:** Low — no new features, only infrastructure

### Goals
- Application runs reliably in production
- Secrets managed correctly
- Errors are visible
- Deployments are repeatable

### Checklist

**Security:**
- [ ] `DEBUG = False` in `production.py`
- [ ] `SECRET_KEY` rotated, stored in env var (not in code)
- [ ] `ALLOWED_HOSTS` locked to production domain
- [ ] `SECURE_SSL_REDIRECT = True`, `HSTS` headers configured
- [ ] `CSRF_COOKIE_SECURE = True`, `SESSION_COOKIE_SECURE = True`
- [ ] Rate limiting on auth endpoints: `django-ratelimit` or nginx `limit_req`

**Observability:**
- [ ] Sentry: `uv add sentry-sdk[django]`, `sentry_sdk.init()` in `settings/production.py`
- [ ] Structured logging: `LOGGING` config in `base.py` with JSON formatter
- [ ] Health check endpoint at `/api/health` returns PostgreSQL + Redis connectivity status

**Deployment:**
- [ ] `docker-compose.yml` with services: `web` (Django), `postgres`, `redis`, `celery`
- [ ] `Dockerfile` for Django app (non-root user, no dev dependencies)
- [ ] `gunicorn` + `uvicorn` workers for ASGI: `gunicorn flowradar.asgi:application -k uvicorn.workers.UvicornWorker`
- [ ] Environment-specific `.env` files documented in `docs/migration/django-be-reference.md`
- [ ] `manage.py collectstatic` step in deploy pipeline
- [ ] Database backup strategy for PostgreSQL (daily `pg_dump` to S3 or equivalent)

**CI/CD:**
- [ ] GitHub Actions workflow: `pytest` + `manage.py check` on every PR
- [ ] Separate workflow for production deploy on merge to `main`

---

## Risk Register

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| SSE streaming broken after migration | Medium | High | Validate end-to-end after `/api/lake/upload` before touching analysis endpoints |
| Parquet lake paths wrong in Django context | Medium | High | Add `assert lake_path.exists()` to Django `AppConfig.ready()` startup check |
| `AnalysisRun` data loss during SQLite→PostgreSQL migration | Low | High | Script migrates to separate table first, verify count before dropping SQLite |
| `AUTH_USER_MODEL` set too late (after first migration) | High if missed | High | Phase 2 starts with this — it is step 1, blocked on nothing |
| dj-stripe webhook signature failure in production | Low | Medium | Use Stripe CLI for local webhook testing before deploying |
| EventSource JWT auth not working (browser limitation) | Medium | Medium | Decide cookie vs URL-token strategy in `vue-fe-reference.md` before Phase 3 |
| Celery worker not processing webhooks in production | Low | Medium | Test full Stripe webhook cycle in staging before going live |
| `whale_pool_feed.py` stdout-capture pattern breaks with Django | Low | Low | Pattern is in `services/` layer, untouched — Django only wraps it |

---

## Rollback Strategy

Each phase is independently reversible until Phase 3 completes:

- **Phase 0-2:** FastAPI still running. Roll back = `git checkout v-pre-django-migration`
- **Phase 3 in progress:** Both implementations exist side-by-side. Roll back per-endpoint
  by reverting that endpoint's DRF view and re-routing to FastAPI router.
- **Phase 3 complete (FastAPI removed):** Roll back = `git revert` the commit that
  deleted `backend/` + `git checkout v-pre-django-migration` for `pyproject.toml` / `uv.lock`.
  Full rollback is possible but expensive (~1 day). After Phase 3, forward is faster.
- **Phase 4-5:** Stripe and production changes are additive — rollback is feature-flag
  the billing gates, not framework-level.

**Database rollback:**
- PostgreSQL → SQLite rollback: export `analysis_runs` via `manage.py dumpdata`,
  re-point `DB_URL` to SQLite. Feasible in Phase 1-2. After Phase 3, new Django-only
  tables (`User`, `SubscriptionPlan`) have no SQLite equivalent — full rollback
  requires dropping those tables.

---

## Open Questions

These must be answered before the relevant phase begins:

1. **SSE auth method** (before Phase 3) — URL token or cookie for `EventSource`?
   Document decision in `vue-fe-reference.md`.

2. **Django project root** (Phase 1) — `startproject flowradar .` (flat) or
   `startproject flowradar flowradar/` (nested)? Flat recommended for this repo structure.

3. **`services/` location** (Phase 1) — Move `backend/services/` to repo-root `services/`
   or to `apps/<app>/services/`? Recommend `services/` at repo root (framework-agnostic layer).

4. **Chart static file serving** (Phase 1) — `whitenoise` (simplest) or nginx direct serve
   (better for production)? Decide based on deployment target.

5. **Free tier limits** (Phase 4) — What can free users access? Which endpoints are gated?
   Must be decided before implementing `HasActivePlan` permission class.

6. **Email provider** (Phase 2) — `django-allauth` needs an email backend for
   verification emails. SendGrid? SES? Must be configured before registration goes live.

---

## Files to Update After Migration Completes

- [ ] `.github/copilot-instructions.md` — stack table, project map, architecture decisions log
- [ ] `README.md` — setup instructions (PostgreSQL, `manage.py migrate`, `manage.py runserver`)
- [ ] `Makefile` — replace `uvicorn` targets with `manage.py` equivalents
- [ ] `start.sh` — update backend start command
- [ ] `pyproject.toml` — update package metadata if relevant
- [ ] `pytest.ini` — configure `DJANGO_SETTINGS_MODULE` for test runner
- [ ] `tests/conftest.py` — replace FastAPI `TestClient` with Django test client fixtures
