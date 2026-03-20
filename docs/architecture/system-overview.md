# FlowRadar — System Architecture Overview

Last updated: 2026-03-20
Migration status: **Pre-migration** (FastAPI stack active)

---

## Current Architecture (As-Is)

```
╔══════════════════════════════════════════════════════════════════════╗
║  FRONTEND  — Vue 3 + TypeScript + Tailwind  (Vite, port 5173)        ║
║                                                                      ║
║  Views: MainView, LegacyView, BetaView, HistoryView, SwingView       ║
║  Stores: analysisStore, betaStore, marketQuotesStore, swingStore,    ║
║          watchlistStore                                               ║
║  Composables: useSSE.ts (EventSource), useMoodColor.ts               ║
║  i18n: en.ts + pl.ts                                                 ║
╚══════════════════╦═══════════════════════════════════════════════════╝
                   ║  HTTP fetch + EventSource (SSE)
                   ║  prefix: /api/*
╔══════════════════╩═══════════════════════════════════════════════════╗
║  BACKEND  — FastAPI 0.115  (Uvicorn, port 8000)                      ║
║                                                                      ║
║  routers/                                                            ║
║  ├── analysis.py        GET /api/analysis/stream          [SSE]      ║
║  ├── analysis_beta.py   GET /api/analysis/beta/stream     [SSE]      ║
║  ├── lake.py            POST /api/lake/upload/*           [SSE]      ║
║  ├── lake_beta.py       POST /api/lake/beta/upload        [SSE]      ║
║  ├── history.py         GET|DELETE /api/history/*                    ║
║  ├── market_quotes.py   GET /api/market-quotes                       ║
║  ├── ai_analysis.py     POST /api/ai/interpret            [SSE]      ║
║  └── oi_swing.py        /api/v1/swing/*          [partial SSE]       ║
║                                                                      ║
║  services/                                                           ║
║  ├── whale_main_service.py    (stdout-capture wrapper)               ║
║  ├── whale_legacy_service.py  (stdout-capture wrapper)               ║
║  ├── whale_beta_service.py    (stdout-capture wrapper)               ║
║  ├── lake_ingestion.py        (stream_all_lakes)                     ║
║  ├── gemini_service.py                                               ║
║  ├── gemini_oi_service.py                                            ║
║  └── market_quotes_service.py                                        ║
║                                                                      ║
║  db/ → SQLite (whale_history.db)  ←── SQLAlchemy 2.0                 ║
║  models/ → AnalysisRun                                               ║
╚══════════════════╦═══════════════════════════════════════════════════╝
                   ║  Python import (direct)
╔══════════════════╩═══════════════════════════════════════════════════╗
║  CORE ALGORITHMS  — Framework-agnostic Python (repo root)            ║
║                                                                      ║
║  whale_pool_feed.py        (906 lines)  — main CVD engine            ║
║  whale_pool_feed_beta.py  (1123 lines)  — beta CVD + audit           ║
║  whale_pool_feed_legacy.py (340 lines)  — legacy weighted CVD        ║
║  oi_swing_scanner.py       (843 lines)  — OI anomaly scanner         ║
║  oi_confluence_service.py  (739 lines)  — DP context enrichment      ║
║  opex_calendar.py          (302 lines)  — OpEx date utilities        ║
║  lake_integrity.py         (168 lines)  — integrity checks           ║
╚══════════════════╦═══════════════════════════════════════════════════╝
                   ║  Polars read/write
╔══════════════════╩═══════════════════════════════════════════════════╗
║  DATA STORAGE                                                        ║
║                                                                      ║
║  Parquet Lakes (repo root):                                          ║
║  ├── whale_pool_lake.parquet          (main)                         ║
║  ├── whale_pool_lake_legacy.parquet   (legacy)                       ║
║  └── whale_pool_lake_beta.parquet     (beta)                         ║
║                                                                      ║
║  SQLite:  whale_history.db  (AnalysisRun metadata only)              ║
║                                                                      ║
║  CSV Source:  dark_pool_feed/dp-eod-report-YYYY-MM-DD.csv            ║
╚══════════════════════════════════════════════════════════════════════╝
```

---

## Target Architecture (To-Be, post-migration)

```
╔══════════════════════════════════════════════════════════════════════╗
║  FRONTEND  — Vue 3 + TypeScript + Tailwind  (Vite, port 5173)        ║
║                                                                      ║
║  NEW: authStore.ts  (JWT token, user state)                          ║
║  NEW: LoginView.vue, RegisterView.vue                                ║
║  NEW: useAuth.ts  (token lifecycle, 401 handling)                    ║
║  UPD: router/index.ts  (auth guards on protected routes)             ║
║  UPD: all stores  (Authorization: Bearer header on API calls)        ║
║  UPD: useSSE.ts  (cookie or URL-token auth for EventSource)          ║
╚══════════════════╦═══════════════════════════════════════════════════╝
                   ║  HTTP fetch + EventSource (SSE)
                   ║  prefix: /api/*  (UNCHANGED — zero URL changes in FE)
╔══════════════════╩═══════════════════════════════════════════════════╗
║  BACKEND  — Django 5 + DRF  (Uvicorn ASGI, port 8000)                ║
║                                                                      ║
║  /admin/*         Django Admin (users, plans, billing, run history)  ║
║  /api/auth/*      django-allauth + simplejwt                         ║
║  /api/billing/*   dj-stripe (webhook, subscription status)           ║
║  /api/*           DRF APIViews + async StreamingHttpResponse (SSE)   ║
║                                                                      ║
║  apps/                                                               ║
║  ├── accounts/    User model, allauth, JWT                           ║
║  ├── billing/     SubscriptionPlan, dj-stripe, Stripe webhooks       ║
║  ├── analysis/    AnalysisRun, SSE analysis + history endpoints      ║
║  ├── lake/        CSV upload + lake status                           ║
║  ├── market/      market quotes                                      ║
║  ├── ai/          Gemini SSE endpoints                               ║
║  └── oi_swing/    OI scanner endpoints                               ║
║                                                                      ║
║  services/  (moved from backend/services/ — logic unchanged)         ║
║  ├── whale_main_service.py    (stdout-capture wrapper — unchanged)   ║
║  ├── whale_legacy_service.py                                         ║
║  ├── whale_beta_service.py                                           ║
║  ├── lake_ingestion.py        (stream_all_lakes — unchanged)         ║
║  ├── gemini_service.py                                               ║
║  ├── gemini_oi_service.py                                            ║
║  └── market_quotes_service.py                                        ║
║                                                                      ║
║  Celery worker  (Redis broker — webhook + background tasks)          ║
╚══════════════════╦═══════════════════════════════════════════════════╝
                   ║  Python import (direct — unchanged)
╔══════════════════╩═══════════════════════════════════════════════════╗
║  CORE ALGORITHMS  — UNCHANGED                                        ║
║  whale_pool_feed.py / _beta.py / _legacy.py                          ║
║  oi_swing_scanner.py / oi_confluence_service.py                      ║
║  opex_calendar.py / lake_integrity.py                                ║
╚══════════════════╦═══════════════════════════════════════════════════╝
                   ║  Polars read/write (unchanged)
╔══════════════════╩═══════════════════════════════════════════════════╗
║  DATA STORAGE                                                        ║
║                                                                      ║
║  Parquet Lakes — UNCHANGED                                           ║
║  ├── whale_pool_lake.parquet                                         ║
║  ├── whale_pool_lake_legacy.parquet                                  ║
║  └── whale_pool_lake_beta.parquet                                    ║
║                                                                      ║
║  PostgreSQL 16+  (replaces SQLite)                                   ║
║  ├── accounts_user            (User + auth)                          ║
║  ├── analysis_analysisrun     (migrated from whale_history.db)       ║
║  ├── billing_subscriptionplan                                        ║
║  └── djstripe_*               (Stripe model sync)                    ║
║                                                                      ║
║  Redis  (Celery broker)                                              ║
║  CSV Source — UNCHANGED                                              ║
╚══════════════════════════════════════════════════════════════════════╝
```

---

## What Changes vs What Stays the Same

### ✅ Unchanged (zero migration risk)

- All Polars / Parquet lake logic
- `whale_pool_feed.py`, `_beta.py`, `_legacy.py` — not a single line changes
- `oi_swing_scanner.py`, `oi_confluence_service.py`
- `services/` layer (stdout-capture pattern stays as-is)
- All `/api/*` URL prefixes — Vue frontend sees identical URLs
- SSE event shapes (`event: log`, `event: done`, `event: error`, `event: integrity`)
- `useSSE.ts` composable logic (same events, same format)
- Parquet lake files and `dark_pool_feed/` CSVs

### 🔄 Migrated (same behaviour, different implementation)

- FastAPI routers → DRF views (same endpoints, same JSON/SSE output)
- SQLAlchemy `AnalysisRun` → Django ORM `AnalysisRun`
- `sse-starlette` `EventSourceResponse` → Django `StreamingHttpResponse`
- `backend/requirements.txt` → `pyproject.toml` + `uv.lock` (uv managed)
- `backend/main.py` → `flowradar/asgi.py` + `flowradar/urls.py`
- `start.sh` backend command

### 🆕 New (additive, no regressions)

- User authentication (login, register, JWT)
- Subscription plans and billing (dj-stripe)
- Django Admin at `/admin`
- Protected routes in Vue Router
- `authStore.ts` in Vue
- Celery + Redis for background tasks
- Production Docker setup

