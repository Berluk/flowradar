# FlowRadar — Agent Quick-Start

> **New session?** Read this file top-to-bottom (< 2 min), then open the relevant detail file below.

---

> ⚠️ **MIGRATION IN PROGRESS — Read before writing any backend code**
>
> The backend is being migrated from **FastAPI → Django 5 + DRF**.
> PostgreSQL replaces SQLite. Full plan: [`docs/migration/django-migration-plan.md`](../docs/migration/django-migration-plan.md)
>
> **Rules during migration:**
> - ❌ Do NOT add new features or endpoints to `backend/` (FastAPI)
> - ❌ Do NOT add new SQLAlchemy models to `backend/models/`
> - ❌ Do NOT add new tables to SQLite / `init_db()`
> - ✅ Bug fixes to existing FastAPI endpoints are allowed
> - ✅ All new backend code goes into `apps/<app>/` (Django)
> - ✅ Core algorithms (`whale_pool_feed.py`, Polars, lake ops) — change freely, framework-agnostic

---

## Who I'm Working With

- **Owner:** Łukasz
- **Language:** chat in **Polish**, all code & comments in **English**
- **IDE:** PyCharm / JetBrains (macOS), shell: zsh
- **Python:** 3.12.13 arm64 (venv at `.venv/`, managed by `uv`)

---

## What Is FlowRadar

Dark pool institutional flow tracker built on dark pool EOD data (daily CSV reports).
Detects when large institutions start building or exiting positions over days/weeks.

**Core stack:**

| Layer | Current (pre-migration) | Target (post-migration) |
|---|---|---|
| Backend | Python 3.12.13 arm64, **FastAPI**, SSE streaming | Python 3.12.13 arm64, **Django 5 + DRF**, SSE streaming |
| Dep management | `uv` + `pyproject.toml` + `uv.lock` | **unchanged** |
| API auth | None | `django-allauth` + `djangorestframework-simplejwt` |
| Billing | None | `dj-stripe` (Stripe subscriptions) |
| Admin | None | Django Admin |
| Data | Polars (lake ops), Pandas (yfinance compat only) | **unchanged** |
| Storage | Parquet lakes + **SQLite** (`whale_history.db`) | Parquet lakes + **PostgreSQL** |
| Migrations | Hand-rolled `ALTER TABLE` in `init_db()` | `manage.py makemigrations` |
| Frontend | Vue 3 + TypeScript + Tailwind (Vite) | **unchanged** + auth layer |
| Tests | pytest (unit + integration) | **unchanged** |

---

## Three Lake Variants — Same CSV, Different Algorithms

| File | Lake | Schema |
|---|---|---|
| `whale_pool_feed.py` | `whale_pool_lake.parquet` | Main — tiered CVD |
| `whale_pool_feed_legacy.py` | `whale_pool_lake_legacy.parquet` | Legacy weighted CVD |
| `whale_pool_feed_beta.py` | `whale_pool_lake_beta.parquet` | Experimental |

**Upload invariant:** Any CSV upload (from any FE tab) always ingests into **all three lakes**
via `backend/services/lake_ingestion.py → stream_all_lakes()`. Never bypass this.

---

## Architecture Decisions Log

| Date | Decision | Rationale | ADR |
|---|---|---|---|
| 2026-03-17 | Universal lake ingestion — 1 upload → 3 lakes | Prevents phantom dates & desync | — |
| 2026-03-17 | `_persist_csv_to_feed_dir()` on every upload | Source CSV must always exist in `dark_pool_feed/` | — |
| 2026-03-20 | Migrate database SQLite → PostgreSQL | Multi-user writes, dj-stripe requirement, proper migrations | [ADR-001](../docs/adr/ADR-001-migrate-to-postgresql.md) |
| 2026-03-20 | Migrate backend FastAPI → Django 5 + DRF | Stripe billing, social auth, Django Admin, subscription plans on roadmap | [ADR-002](../docs/adr/ADR-002-migrate-to-django-drf.md) |

---

## Project Map

```
flowradar/
├── pyproject.toml                  # All dependencies (uv) — runtime + dev groups
├── uv.lock                         # Pinned lockfile — always commit
├── .python-version                 # 3.12.13 — read by pyenv + uv
├── whale_pool_feed.py              # Main CVD engine (tiered schema)
├── whale_pool_feed_legacy.py       # Legacy CVD engine
├── whale_pool_feed_beta.py         # Beta/experimental engine
├── lake_integrity.py               # Integrity checker (runs after every upload)
├── dark_pool_feed/                 # Source CSVs — dp-eod-report-YYYY-MM-DD.csv
│
├── apps/                           # ★ Django apps (migration target — add all new BE here)
│   ├── accounts/                   # User model, allauth, JWT auth
│   ├── billing/                    # dj-stripe, SubscriptionPlan
│   ├── analysis/                   # AnalysisRun model + SSE analysis endpoints
│   ├── lake/                       # CSV upload + lake status
│   ├── market/                     # Market quotes
│   ├── ai/                         # Gemini AI endpoints
│   └── oi_swing/                   # OI scanner endpoints
│
├── flowradar/                      # Django project config (migration target)
│   ├── settings/                   # base.py / development.py / production.py
│   ├── urls.py
│   └── asgi.py                     # replaces backend/main.py
│
├── services/                       # Moved from backend/services/ during migration
│   ├── lake_ingestion.py           # ★ stream_all_lakes() — the upload invariant
│   ├── whale_main_service.py
│   ├── whale_legacy_service.py
│   ├── whale_beta_service.py
│   ├── gemini_service.py
│   └── market_quotes_service.py
│
├── backend/                        # ⚠️ DEPRECATED — FastAPI (read-only during migration)
│   ├── main.py                     # FastAPI app entry point — DO NOT add new features
│   ├── routers/
│   │   ├── lake.py                 # POST /api/lake/upload/* — universal ingestion
│   │   ├── lake_beta.py            # POST /api/lake/beta/upload
│   │   ├── analysis.py             # GET /api/analysis/stream
│   │   ├── analysis_beta.py
│   │   ├── history.py
│   │   ├── market_quotes.py
│   │   ├── ai_analysis.py
│   │   └── oi_swing.py
│   └── services/                   # Will move to /services/ during Phase 3
│       ├── lake_ingestion.py       # ★ stream_all_lakes() — the upload invariant
│       ├── whale_main_service.py
│       ├── whale_legacy_service.py
│       ├── whale_beta_service.py
│       ├── gemini_service.py
│       └── market_quotes_service.py
│
├── frontend/src/
│   ├── views/                      # MainView, LegacyView, BetaView, HistoryView, GuideView
│   │                               # + LoginView, RegisterView (added in Phase 2)
│   ├── components/                 # CsvUpload, IntegrityPanel, LiveTerminal, AiPanel, ...
│   ├── stores/                     # analysisStore, betaStore, marketQuotesStore, watchlistStore
│   │                               # + authStore (added in Phase 2)
│   ├── composables/                # useSSE.ts, useMoodColor.ts, useAuth.ts (Phase 2)
│   └── i18n/                       # en.ts + pl.ts
│
├── docs/                           # ★ Architecture docs (new)
│   ├── README.md                   # Docs index
│   ├── adr/                        # Architecture Decision Records
│   │   ├── ADR-001-migrate-to-postgresql.md
│   │   └── ADR-002-migrate-to-django-drf.md
│   ├── architecture/
│   │   └── system-overview.md      # As-Is + To-Be ASCII diagrams
│   └── migration/
│       ├── django-migration-plan.md          # ★ Full 6-phase execution plan
│       ├── django-be-reference.md            # TODO: write in Phase 1
│       └── vue-fe-reference.md               # TODO: write in Phase 2
│
├── tests/
│   ├── main/                       # Unit tests — whale_pool_feed
│   ├── legacy/                     # Unit tests — whale_pool_feed_legacy
│   ├── integration/                # Lake completeness & calendar integrity
│   └── swing/                      # OI swing scanner tests
│
└── scripts/
    ├── fix_phantom_date.py         # Remove phantom dates from lake (dry-run / --apply)
    └── sync_legacy_lake.py         # Sync legacy lake from dark_pool_feed/
```

---

## Non-Negotiable Rules (Summary)

1. **Polars only** for lake ops — never Pandas for DataFrame work
2. **Type hints + Google docstrings** on every function
3. **No `for` loops over DataFrames** — vectorized Polars expressions only
4. **Dry-run before destructive ops** (lake writes, file deletes)
5. **No heredoc in terminal** — write files via IDE tools only
6. **Every upload → all 3 lakes** — never ingest to a single lake in isolation
7. **File lifecycle — always clean up after yourself:**
   - New file fully replaces old one (content migrated, no unique logic) → **delete** the old file
   - Old file had unique business logic / algorithm / history worth keeping → **move to `.github/archive/`** and add a row to `.github/archive/README.md`
   - Never leave superseded files in their original location without one of the above actions

---

## Detail Files

| Topic | File |
|---|---|
| Backend rules, dark pool domain, Polars patterns, testing | `.github/instructions/backend.md` |
| Frontend rules, Vue 3, SSE, i18n, Pinia | `.github/instructions/frontend.md` |
| Terminal rules, JetBrains gotchas, recovery commands | `.github/instructions/terminal.md` |
| Architecture decisions (ADRs) | `docs/adr/README.md` |
| Migration execution plan (6 phases) | `docs/migration/django-migration-plan.md` |
| System architecture diagrams | `docs/architecture/system-overview.md` |
