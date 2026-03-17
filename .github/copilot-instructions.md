# FlowRadar — Agent Quick-Start

> **New session?** Read this file top-to-bottom (< 2 min), then open the relevant detail file below.

---

## Who I'm Working With

- **Owner:** Łukasz
- **Language:** chat in **Polish**, all code & comments in **English**
- **IDE:** PyCharm / JetBrains (macOS), shell: zsh
- **Python:** 3.10.7 (venv at `env/`)

---

## What Is FlowRadar

Dark pool institutional flow tracker built on dark pool EOD data (daily CSV reports).
Detects when large institutions start building or exiting positions over days/weeks.

**Core stack:**

| Layer | Tech |
|---|---|
| Backend | Python 3.10, FastAPI, SSE streaming |
| Data | Polars (lake ops), Pandas (yfinance compat only) |
| Storage | Parquet lakes + SQLite (`whale_history.db`) |
| Frontend | Vue 3 + TypeScript + Tailwind (Vite) |
| Tests | pytest (unit + integration) |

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

| Date | Decision | Rationale |
|---|---|---|
| 2026-03-17 | Universal lake ingestion — 1 upload → 3 lakes | Prevents phantom dates & desync |
| 2026-03-17 | `_persist_csv_to_feed_dir()` on every upload | Source CSV must always exist in `dark_pool_feed/` |

---

## Project Map

```
flowradar/
├── whale_pool_feed.py              # Main CVD engine (tiered schema)
├── whale_pool_feed_legacy.py       # Legacy CVD engine
├── whale_pool_feed_beta.py         # Beta/experimental engine
├── lake_integrity.py               # Integrity checker (runs after every upload)
├── dark_pool_feed/                 # Source CSVs — dp-eod-report-YYYY-MM-DD.csv
│
├── backend/
│   ├── main.py                     # FastAPI app entry point
│   ├── routers/
│   │   ├── lake.py                 # POST /api/lake/upload/* — universal ingestion
│   │   ├── lake_beta.py            # POST /api/lake/beta/upload
│   │   ├── analysis.py             # GET /api/analysis/stream
│   │   ├── analysis_beta.py
│   │   ├── history.py
│   │   ├── market_quotes.py
│   │   └── ai_analysis.py
│   └── services/
│       ├── lake_ingestion.py       # ★ stream_all_lakes() — the upload invariant
│       ├── whale_main_service.py
│       ├── whale_legacy_service.py
│       ├── whale_beta_service.py
│       ├── gemini_service.py
│       └── market_quotes_service.py
│
├── frontend/src/
│   ├── views/                      # MainView, LegacyView, BetaView, HistoryView, GuideView
│   ├── components/                 # CsvUpload, IntegrityPanel, LiveTerminal, AiPanel, ...
│   ├── stores/                     # analysisStore, betaStore, marketQuotesStore, watchlistStore
│   ├── composables/                # useSSE.ts, useMoodColor.ts
│   └── i18n/                       # en.ts + pl.ts
│
├── tests/
│   ├── main/                       # Unit tests — whale_pool_feed
│   ├── legacy/                     # Unit tests — whale_pool_feed_legacy
│   └── integration/                # Lake completeness & calendar integrity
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
