# FlowRadar — Agent Quick-Start

> **New session?** Read this file top-to-bottom (< 2 min), then open the relevant detail file below.

---

> ✅ **Phases 0–3 COMPLETE** — Backend migrated to **Django 5 + DRF + PostgreSQL**.
> `backend/` (FastAPI) has been deleted. All API endpoints live in `apps/`.
> **Next: Phase 4 — Billing (dj-stripe)**. Full plan: [`docs/migration/django-migration-plan.md`](../docs/migration/django-migration-plan.md)
>
> Frontend auth (Phase 2–3) is also complete — authStore, LoginView, RegisterView,
> router guards, and JWT token lifecycle are all implemented.

---

## Who I'm Working With

- **Owner:** Łukasz
- **Language:** chat in **Polish**, all code & comments in **English**
- **IDE:** VS Code (macOS), shell: zsh
- **Python:** 3.12.13 arm64 (venv at `.venv/`, managed by `uv`)

---

## What Is FlowRadar

Dark pool institutional flow tracker built on dark pool EOD data (daily CSV reports).
Detects when large institutions start building or exiting positions over days/weeks.

**Core stack:**

| Layer          | Current                                                                                 |
| -------------- | --------------------------------------------------------------------------------------- |
| Backend        | Python 3.12.13 arm64, **Django 5 + DRF**, SSE streaming (async `StreamingHttpResponse`) |
| Dep management | `uv` + `pyproject.toml` + `uv.lock`                                                     |
| API auth       | `django-allauth` + `djangorestframework-simplejwt` (JWT)                                |
| Billing        | `dj-stripe` — Phase 4 (not yet active)                                                  |
| Admin          | Django Admin (`/admin/`)                                                                |
| Data           | Polars (lake ops), Pandas (yfinance compat only)                                        |
| Storage        | Parquet lakes + **PostgreSQL** (`flowradar_dev`)                                        |
| Migrations     | `manage.py makemigrations`                                                              |
| Frontend       | Vue 3 + TypeScript + Tailwind (Vite) + auth layer (authStore, LoginView, RegisterView)  |
| Tests          | pytest (unit + integration) — ~340 tests                                                |

---

## Three Lake Variants — Same CSV, Different Algorithms

| File                        | Lake                             | Schema              |
| --------------------------- | -------------------------------- | ------------------- |
| `whale_pool_feed.py`        | `whale_pool_lake.parquet`        | Main — tiered CVD   |
| `whale_pool_feed_legacy.py` | `whale_pool_lake_legacy.parquet` | Legacy weighted CVD |
| `whale_pool_feed_beta.py`   | `whale_pool_lake_beta.parquet`   | Experimental        |

**Upload invariant:** Any CSV upload (from any FE tab) always ingests into **all three lakes**
via `services/lake_ingestion.py → stream_all_lakes()`. Never bypass the upload invariant described above.

**Upload failure handling:** If a CSV upload fails (invalid format, missing columns, parsing error), log the exception with the filename and raise a descriptive error back to the caller — never silently swallow it. The lake must remain in a consistent state: do not partially write to one lake while skipping another. Roll back or skip all three lakes atomically.

---

## Architecture Decisions Log

| Date       | Decision                                      | Rationale                                                                | ADR                                                     |
| ---------- | --------------------------------------------- | ------------------------------------------------------------------------ | ------------------------------------------------------- |
| 2026-03-17 | Universal lake ingestion — 1 upload → 3 lakes | Prevents phantom dates & desync                                          | —                                                       |
| 2026-03-17 | `_persist_csv_to_feed_dir()` on every upload  | Source CSV must always exist in `dark_pool_feed/`                        | —                                                       |
| 2026-03-20 | Migrate database SQLite → PostgreSQL          | Multi-user writes, dj-stripe requirement, proper migrations              | [ADR-001](../docs/adr/ADR-001-migrate-to-postgresql.md) |
| 2026-03-20 | Migrate backend FastAPI → Django 5 + DRF      | Stripe billing, social auth, Django Admin, subscription plans on roadmap | [ADR-002](../docs/adr/ADR-002-migrate-to-django-drf.md) |

---

## Project Map

```
flowradar/
├── pyproject.toml                  # All dependencies (uv) — runtime + dev groups
├── uv.lock                         # Pinned lockfile — always commit
├── .python-version                 # 3.12.13 — read by pyenv + uv
├── manage.py                       # Django entry point
├── whale_pool_feed.py              # Main CVD engine (tiered schema)
├── whale_pool_feed_legacy.py       # Legacy CVD engine
├── whale_pool_feed_beta.py         # Beta/experimental engine
├── lake_integrity.py               # Integrity checker (runs after every upload)
├── dark_pool_feed/                 # Source CSVs — dp-eod-report-YYYY-MM-DD.csv
│
├── apps/                           # ★ Django apps — add all new backend code here
│   ├── accounts/                   # User model, allauth, JWT auth
│   ├── billing/                    # dj-stripe, SubscriptionPlan (Phase 4)
│   ├── analysis/                   # AnalysisRun model + SSE analysis endpoints
│   ├── lake/                       # CSV upload + lake status
│   ├── market/                     # Market quotes
│   ├── ai/                         # Claude AI endpoints (Anthropic)
│   ├── assistant/                  # PortfolioPosition, ChatSession, ChatMessage + SSE chat
│   ├── earnings/                   # Earnings analyzer
│   ├── margin/                     # Margin risk calculator
│   ├── watchlist/                  # User watchlist (persisted)
│   └── oi_swing/                   # OI scanner endpoints
│
├── flowradar/                      # Django project config
│   ├── settings/                   # base.py / development.py / production.py
│   ├── urls.py                     # Root URL conf — all /api/* prefixes
│   └── asgi.py                     # ASGI entry point (uvicorn target)
│
├── services/                       # Framework-agnostic service layer
│   ├── lake_ingestion.py           # ★ stream_all_lakes() — the upload invariant
│   ├── whale_main_service.py
│   ├── whale_legacy_service.py
│   ├── whale_beta_service.py
│   ├── dark_pool_ai_service.py
│   ├── oi_swing_ai_service.py
│   └── market_quotes_service.py
│
├── frontend/src/
│   ├── views/                      # MainView, LegacyView, BetaView, HistoryView, GuideView
│   │                               # + LoginView, RegisterView, AssistantView
│   │                               # + MarginView, EarningsView, ChatHistoryView
│   ├── components/                 # CsvUpload, IntegrityPanel, LiveTerminal, AiPanel, ...
│   │                               # + ChatPanel, PortfolioManager, EarningsChatPanel
│   ├── stores/                     # analysisStore, betaStore, marketQuotesStore, watchlistStore
│   │                               # + authStore, assistantStore, earningsStore, marginStore, dataReadinessStore
│   ├── composables/                # useSSE.ts, useMoodColor.ts, useAuth.ts
│   └── i18n/                       # en.ts + pl.ts
│
├── docs/                           # Architecture docs
│   ├── README.md                   # Docs index
│   ├── adr/                        # Architecture Decision Records
│   │   ├── ADR-001-migrate-to-postgresql.md
│   │   └── ADR-002-migrate-to-django-drf.md
│   ├── architecture/
│   │   └── system-overview.md      # As-Is + To-Be ASCII diagrams
│   └── migration/
│       ├── django-migration-plan.md          # ★ Full 6-phase execution plan
│       ├── django-be-reference.md            # DRF patterns, SSE guide, auth conventions
│       └── vue-fe-reference.md               # Auth store, protected routes, token handling
│
├── tests/
│   ├── main/                       # Unit tests — whale_pool_feed
│   ├── legacy/                     # Unit tests — whale_pool_feed_legacy
│   ├── integration/                # Lake completeness & calendar integrity
│   └── swing/                      # OI swing scanner tests
│
└── scripts/
    ├── fix_phantom_date.py         # Remove phantom dates from lake (dry-run / --apply)
    ├── sync_legacy_lake.py         # Sync legacy lake from dark_pool_feed/
    └── migrate_sqlite_to_pg.py     # One-time SQLite → PostgreSQL data migration
```

---

## Non-Negotiable Rules (Summary)

**Data integrity:**

1. **Polars only** for lake ops — never Pandas for DataFrame work
2. **No `for` loops over DataFrames** — vectorized Polars expressions only
3. **Every upload → all 3 lakes** — never ingest to a single lake in isolation

**Code quality:** 4. **Type hints + Google docstrings** on every function

**Safety:** 5. **Dry-run before destructive ops** (lake writes, file deletes) 6. **No heredoc in terminal** — write files via IDE tools only

**File lifecycle:** 7. New file fully replaces old one (content migrated, no unique logic) → **delete** the old file 8. Old file had unique business logic / algorithm / history worth keeping → **move to `.github/archive/`** and add a row to `.github/archive/README.md` 9. Never leave superseded files in their original location without one of the above actions

**Documentation:** 10. After completing any feature (new Django app, new service, new Vue view/store/component) → **update `README.md`**: Project Structure tree, the relevant AI/Architecture section, and any affected workflow/command examples. Do this as the final step of every feature implementation, without being asked.

---

## Detail Files

| Topic                                                     | File                                            |
| --------------------------------------------------------- | ----------------------------------------------- |
| Backend rules, dark pool domain, Polars patterns, testing | `.github/instructions/backend.instructions.md`  |
| Frontend rules, Vue 3, SSE, i18n, Pinia                   | `.github/instructions/frontend.instructions.md` |
| Terminal rules, JetBrains gotchas, recovery commands      | `.github/instructions/terminal.instructions.md` |
| Architecture decisions (ADRs)                             | `docs/adr/README.md`                            |
| Migration execution plan (6 phases)                       | `docs/migration/django-migration-plan.md`       |
| System architecture diagrams                              | `docs/architecture/system-overview.md`          |
