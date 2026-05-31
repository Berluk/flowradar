# FlowRadar — System Architecture Overview

**Last updated:** 2026-05-18
**Migration status:** ✅ Complete — Django 5 + DRF + PostgreSQL (Phases 0–3 done)

---

## Current Architecture

```
╔══════════════════════════════════════════════════════════════════════════╗
║  FRONTEND  — Vue 3 + TypeScript + Tailwind  (Vite, port 5173)            ║
║                                                                          ║
║  Views:                                                                  ║
║  ├── MainView, LegacyView, BetaView, HistoryView, GuideView              ║
║  ├── SwingView, AssistantView, EarningsView, MarginView                  ║
║  ├── ChatHistoryView, CryptoView                                         ║
║  └── LoginView, RegisterView                                             ║
║                                                                          ║
║  Stores (Pinia):                                                         ║
║  ├── analysisStore, betaStore, marketQuotesStore, swingStore             ║
║  ├── watchlistStore, dataReadinessStore                                  ║
║  └── authStore, assistantStore, earningsStore, marginStore, cryptoStore  ║
║                                                                          ║
║  Composables: useSSE.ts, useMoodColor.ts, useAuth.ts                     ║
║  i18n: en.ts + pl.ts                                                     ║
╚══════════════════════╦═══════════════════════════════════════════════════╝
                       ║  HTTP fetch + EventSource (SSE)
                       ║  prefix: /api/*   Auth: Authorization: Bearer <JWT>
╔══════════════════════╩═══════════════════════════════════════════════════╗
║  BACKEND  — Django 5 + DRF  (Uvicorn ASGI, port 8000)                    ║
║                                                                          ║
║  /admin/         Django Admin                                            ║
║  /api/auth/*     django-allauth + djangorestframework-simplejwt (JWT)    ║
║  /api/*          DRF APIViews + async StreamingHttpResponse (SSE)        ║
║                                                                          ║
║  apps/                                                                   ║
║  ├── accounts/   User model, allauth, JWT register/login/refresh/me      ║
║  ├── analysis/   AnalysisRun, AnalysisFeedback, SSE streams, history     ║
║  ├── lake/       CSV upload (→ 3 lakes), lake status, data readiness     ║
║  ├── market/     market quotes, volume profile                           ║
║  ├── ai/         Claude dark pool interpretation (SSE)                   ║
║  ├── oi_swing/   OI anomaly scanner + Claude AI analysis (SSE)           ║
║  ├── assistant/  Portfolio Assistant — Claude chat (SSE), positions,     ║
║  │               option legs, chat sessions, message rating              ║
║  ├── earnings/   Earnings report ingest + Claude analysis (SSE) + chat   ║
║  ├── margin/     Margin account, positions, stress-test                  ║
║  ├── watchlist/  Per-user ticker list (DB-persisted)                     ║
║  ├── crypto/     RWA/tokenization assistant — Claude chat (SSE),         ║
║  │               file upload, session management                         ║
║  └── billing/    dj-stripe, SubscriptionPlan  ← PLANNED (Phase 4)       ║
║                                                                          ║
║  services/  (framework-agnostic service layer)                           ║
║  ├── lake_ingestion.py              stream_all_lakes() — upload invariant ║
║  ├── whale_main_service.py          stdout-capture wrapper               ║
║  ├── whale_legacy_service.py                                             ║
║  ├── whale_beta_service.py                                               ║
║  ├── dark_pool_ai_service.py        Claude dark pool analysis            ║
║  ├── oi_swing_ai_service.py         Claude OI swing analysis             ║
║  ├── portfolio_assistant_service.py Claude portfolio assistant           ║
║  ├── crypto_assistant_service.py    Claude RWA/crypto assistant          ║
║  └── market_quotes_service.py       yfinance + volume profile            ║
║                                                                          ║
║  Celery + Redis  ← PLANNED (Phase 4, for Stripe webhooks)               ║
╚══════════════════════╦═══════════════════════════════════════════════════╝
                       ║  Python import (direct)
╔══════════════════════╩═══════════════════════════════════════════════════╗
║  CORE ALGORITHMS  — Framework-agnostic Python (repo root)                ║
║                                                                          ║
║  whale_pool_feed.py        — main CVD engine (tiered schema)             ║
║  whale_pool_feed_beta.py   — beta CVD + audit                            ║
║  whale_pool_feed_legacy.py — legacy weighted CVD                         ║
║  oi_swing_scanner.py       — OI anomaly scanner                          ║
║  oi_confluence_service.py  — dark pool context enrichment for OI         ║
║  opex_calendar.py          — OpEx date utilities                         ║
║  lake_integrity.py         — integrity checks (runs after every upload)  ║
╚══════════════════════╦═══════════════════════════════════════════════════╝
                       ║  Polars read/write
╔══════════════════════╩═══════════════════════════════════════════════════╗
║  DATA STORAGE                                                            ║
║                                                                          ║
║  Parquet Lakes (repo root):                                              ║
║  ├── whale_pool_lake.parquet          (main — tiered CVD)                ║
║  ├── whale_pool_lake_legacy.parquet   (legacy weighted CVD)              ║
║  └── whale_pool_lake_beta.parquet     (beta / experimental)              ║
║                                                                          ║
║  PostgreSQL 16+  (flowradar_dev)                                         ║
║  ├── accounts_customuser              User + auth                        ║
║  ├── analysis_analysisrun             per-user analysis run history      ║
║  ├── analysis_analysisfeedback        regime feedback + forward returns  ║
║  ├── assistant_portfolioposition      user positions + option legs       ║
║  ├── assistant_chatsession/message    portfolio assistant chat history   ║
║  ├── earnings_earningsreport          uploaded earnings PDFs/text        ║
║  ├── earnings_chatsession/message     earnings follow-up chat history    ║
║  ├── margin_marginaccount/position    margin risk data                   ║
║  ├── watchlist_watchlistitem          per-user ticker list               ║
║  ├── crypto_cryptosession/message     RWA assistant chat history         ║
║  └── billing_subscriptionplan        PLANNED (Phase 4)                  ║
║                                                                          ║
║  CSV Source: dark_pool_feed/dp-eod-report-YYYY-MM-DD.csv                ║
║  OI Source:  chain_oi_feed/chain-oi-changes-YYYY-MM-DD.csv              ║
╚══════════════════════════════════════════════════════════════════════════╝
```

---

## Data Flow — CSV Upload

```
User uploads CSV (browser)
    │
    ▼
POST /api/lake/upload/<mode>   (apps/lake/views.py)
    │
    ▼
services/lake_ingestion.py → stream_all_lakes()
    │
    ├── _persist_csv_to_feed_dir()       dark_pool_feed/*.csv
    │
    ├── whale_pool_feed.py               whale_pool_lake.parquet
    ├── whale_pool_feed_legacy.py        whale_pool_lake_legacy.parquet
    └── whale_pool_feed_beta.py          whale_pool_lake_beta.parquet

All three lakes updated atomically — never partially.
SSE events streamed back to browser via StreamingHttpResponse.
```

---

## Data Flow — Analysis + AI

```
User requests analysis (browser, ticker=AAPL)
    │
    ▼
GET /api/analysis/run/<mode>?ticker=AAPL   (apps/analysis/views.py)
    │
    ▼
services/whale_main_service.py
    ├── reads whale_pool_lake.parquet (Polars)
    ├── computes CVD metrics, regime, dominance, noise floor
    └── streams log lines → SSE events (event: log)
    │
    ▼
GET /api/ai/interpret?ticker=AAPL   (apps/ai/views.py)
    │
    ▼
services/dark_pool_ai_service.py
    ├── builds structured prompt (CVD metrics + regime + technicals)
    ├── calls Anthropic Claude API (claude-sonnet-4-6)
    └── streams response tokens → SSE events (event: log / event: done)
```

---

## SSE Event Protocol

All SSE streaming endpoints use four event types (contract between backend and `useSSE.ts`):

| Event | Meaning | Data |
|---|---|---|
| `log` | Progress line or AI token chunk | plain text string |
| `done` | Stream complete | JSON payload or empty string |
| `error` | Stream aborted | error message string |
| `integrity` | Lake integrity check result | plain text string |

---

## Phase Roadmap

| Phase | Scope | Status |
|---|---|---|
| 0–1 | Django project + PostgreSQL + User model | ✅ Complete |
| 2 | JWT auth (allauth + simplejwt), LoginView, RegisterView | ✅ Complete |
| 3 | All 11 API app modules migrated to DRF, FastAPI deleted | ✅ Complete |
| 4 | Billing — dj-stripe, SubscriptionPlan, webhook, plan gating | ⏸ Next |
| 5 | Production hardening — Sentry, Docker, CI/CD, PgBouncer | ⏸ Backlog |

---

## Key Invariants

1. **Three-lake invariant** — every CSV upload always writes to all three Parquet lakes
   via `stream_all_lakes()`. Never bypass.
2. **Feed directory invariant** — every uploaded CSV is persisted to `dark_pool_feed/`
   via `_persist_csv_to_feed_dir()` before the temp file is released.
3. **Polars only** — all Parquet lake reads/writes use Polars. Pandas only where forced
   by yfinance or matplotlib.
4. **SSE event contract** — backend emits only `log / done / error / integrity`.
   Frontend `useSSE.ts` handles exactly these four. No new event names without updating both.
