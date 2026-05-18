# FlowRadar — Product Requirements Document

**Version:** 1.0
**Date:** 2026-05-18
**Status:** Active
**Owner:** Łukasz

---

## 1. Vision & Problem Statement

Institutional investors execute large trades through dark pools — off-exchange venues that hide
their footprint until after the fact. By the time a position shows up in public filings, retail
traders have already missed the move.

**FlowRadar** detects these institutional footprints in real time by analysing dark pool EOD
reports. It identifies when large institutions are quietly building or exiting positions over
days and weeks — before the move becomes obvious. The platform adds an options layer (OI swing
scanner) to confirm or contradict dark pool signals, and an AI interpretation layer (Claude) to
synthesise both into actionable regime calls.

**Core problem solved:** Retail traders with access to dark pool data have no good tool to
extract structural signals from raw CSV reports. FlowRadar turns thousands of lines of raw
trade data into three regime calls: ACCUMULATION, DISTRIBUTION, or NEUTRAL.

---

## 2. Target User Persona

**Primary: The retail swing trader**
- Has a brokerage account and trades US equities/options, typically on weekly or multi-week
  time horizons
- Has a subscription to a dark pool EOD data provider (daily CSV reports)
- Wants to know when institutions are quietly building a position before the breakout
- Does NOT need intraday scalping tools — they are position traders
- Technical enough to upload a CSV and interpret a chart; not a quant

**Secondary: The options-focused trader**
- Watches OI changes in options chains for unusual positioning
- Uses the OI Swing Scanner to identify strikes where institutions are actively adding or
  removing positions
- Combines dark pool CVD signals with options OI changes for confluence

---

## 3. Core Value Proposition

1. **Regime detection before the move** — CVD accumulation signals 2–5 days before institutional
   positioning becomes visible in price action
2. **Confluence confirmation** — dark pool CVD + OI swing scanner agreement dramatically reduces
   false positives vs. using either signal alone
3. **AI synthesis** — Claude converts raw metrics (CVD slope, tier dominance, OI changes,
   proximity to technicals) into plain-language regime assessments

---

## 4. Feature Inventory

### 4.1 Core Analytics

| Feature | Description | Status |
|---|---|---|
| **Whale Pool (Main)** | Tiered CVD engine — 8 value buckets, dynamic noise floor, block CVD | ✅ Live |
| **Whale Pool (Legacy)** | Weighted CVD (older algorithm kept for comparison) | ✅ Live |
| **Whale Pool (Beta)** | Experimental CVD variant under active research | ✅ Live |
| **OI Swing Scanner** | Daily options chain OI-change analysis — detects unusual positioning | ✅ Live |
| **AI Interpretation** | Claude dark pool regime analysis (SSE streaming) | ✅ Live |
| **OI AI Analysis** | Claude OI swing analysis with DP confluence (SSE streaming) | ✅ Live |
| **Analysis History** | Persisted per-user analysis runs with chart snapshots | ✅ Live |
| **Data Readiness** | NYSE-calendar-aware indicator — tells user if today's data is available | ✅ Live |

### 4.2 Portfolio & Risk Tools

| Feature | Description | Status |
|---|---|---|
| **Portfolio Assistant** | Claude AI chat with full lake context + VAP + AnalysisRun history | ✅ Live |
| **Portfolio Manager** | CRUD for positions (equity + option legs) | ✅ Live |
| **Chat History** | Persisted chat sessions with assistant | ✅ Live |
| **Message Rating** | Thumbs up/down feedback on AI responses (trains future models) | ✅ Live |
| **Margin Risk Calculator** | Stress-test portfolio margin requirements under price shock scenarios | ✅ Live |

### 4.3 Research Tools

| Feature | Description | Status |
|---|---|---|
| **Earnings Analyzer** | PDF/text earnings report ingestion + Claude analysis + follow-up chat | ✅ Live |
| **Market Quotes** | Live quotes + volume profile for tickers | ✅ Live |
| **Watchlist** | Per-user persisted ticker list | ✅ Live |
| **Crypto / RWA Assistant** | Claude chat for tokenized asset research + document upload | ✅ Live |

### 4.4 Platform

| Feature | Description | Status |
|---|---|---|
| **Authentication** | JWT auth (register, login, token refresh) | ✅ Live |
| **CSV Upload** | Dark pool EOD CSV ingest → 3 lakes simultaneously | ✅ Live |
| **Django Admin** | Staff admin panel at `/admin/` | ✅ Live |
| **Billing / Subscriptions** | dj-stripe, subscription plans, webhook | ⏸ Phase 4 |
| **Signal Feedback Loop** | AnalysisFeedback model + yfinance forward-return cron | ⏸ Phase 4 |

---

## 5. Subscription Tiers

> **Note:** Billing (dj-stripe) is Phase 4 — not yet implemented. This section defines the
> tier boundaries that the `HasActivePlan` permission class will enforce.

### 5.1 Tier Table

| Feature | free | pro | analyst |
|---|:---:|:---:|:---:|
| Whale Pool analysis | 5/day | Unlimited | Unlimited |
| Analysis history | 30 days | Full | Full |
| AI interpretation (Claude) | ❌ | ✅ | ✅ |
| OI Swing Scanner | ❌ | ✅ | ✅ |
| OI AI Analysis (Claude) | ❌ | ✅ | ✅ |
| Portfolio Assistant (AI chat) | ❌ | ✅ | ✅ |
| Portfolio Manager (positions) | ❌ | ✅ | ✅ |
| Margin Risk Calculator | ❌ | ✅ | ✅ |
| Earnings Analyzer | ❌ | ✅ | ✅ |
| Market Quotes | ✅ | ✅ | ✅ |
| Watchlist | ✅ (10 tickers) | ✅ | ✅ |
| Crypto / RWA Assistant | ❌ | ❌ | ✅ |
| Beta lake (experimental) | ❌ | ❌ | ✅ |
| CSV Upload | ✅ | ✅ | ✅ |

### 5.2 Tier Definitions

**`free`** — Default on signup. No Stripe customer record required.
- Use case: evaluating the platform, checking data readiness, basic CVD browsing
- Rate limit on analysis runs prevents abuse without blocking evaluation

**`pro`** — Primary paid tier. Stripe subscription required.
- Use case: active swing trader using CVD + OI confluence + AI analysis daily
- All core trading features unlocked; no beta/experimental access

**`analyst`** — Power user tier. Stripe subscription required.
- Use case: researcher or multi-asset trader needing experimental tools and RWA/crypto research
- All features including beta lake, crypto assistant

### 5.3 Permission Class Mapping (Phase 4 implementation reference)

```python
# apps/accounts/permissions.py
class HasActivePlan:
    """DRF permission class — require minimum plan tier."""
    # usage: permission_classes = [IsAuthenticated, HasActivePlan("pro")]
```

Endpoints that will require `"pro"`:
- `POST /api/ai/interpret` (AI interpretation)
- `GET /api/analysis/run/<mode>` (analysis SSE)
- `GET /api/v1/swing/analyze/*` (OI AI analysis SSE)
- `POST /api/assistant/chat` (portfolio assistant SSE)
- `GET /api/assistant/portfolio` and all portfolio CRUD
- `POST /api/margin/stress-test/`
- `POST /api/earnings/reports/<pk>/analyze/`
- `POST /api/earnings/reports/<pk>/stream/`

Endpoints that will require `"analyst"`:
- `GET /api/analysis/beta/run` (beta CVD)
- `POST /api/crypto/sessions/<pk>/chat/`

Endpoints that remain `free` (always accessible to authenticated users):
- `GET /api/health`
- `GET /api/readiness`
- `GET /api/lake/status`
- `POST /api/lake/upload/<mode>` (CSV upload — free users can contribute data)
- `GET /api/market-quotes`
- `GET /api/watchlist/` (capped at 10 tickers on free)
- `GET /api/history` (capped at 30 days on free)
- All auth endpoints (`/api/auth/*`)

---

## 6. Non-Goals

The following are explicitly **out of scope** and should not be built:

| Out of scope | Reason |
|---|---|
| Intraday scalping / tick-by-tick data | EOD data only; intraday requires exchange feed (cost + complexity) |
| Automated trade execution | Regulatory risk; not a brokerage |
| Realtime dark pool streaming | Source data is EOD (daily CSV) — no realtime feed exists |
| Coverage outside US equities / options | Current data provider covers US markets only |
| Mobile app (iOS / Android) | Web-first; no mobile demand identified |
| Multi-user teams / org accounts | Single-user subscriptions only in initial billing phase |
| Historical data purchase (UW API) | Rejected: expensive and incomplete (see AI roadmap) |
| Synthetic / mocked trade data | Rejected: real money decisions require real data |
| Local LLM routing (Ollama) | Rejected permanently: 7B–9B models hallucinate strikes (see ADR note) |

---

## 7. Architecture & Technical References

| Topic | Document |
|---|---|
| Why PostgreSQL? | [ADR-001](../adr/ADR-001-migrate-to-postgresql.md) |
| Why Django + DRF? | [ADR-002](../adr/ADR-002-migrate-to-django-drf.md) |
| System architecture diagram | [architecture/system-overview.md](../architecture/system-overview.md) |
| API endpoint reference | [api/api-reference.md](../api/api-reference.md) |
| AI / ML roadmap | [ai/ai-ml-roadmap.md](../ai/ai-ml-roadmap.md) |
| Phase 4 (billing) implementation plan | [migration/django-migration-plan.md](../migration/django-migration-plan.md) |

---

## 8. Roadmap

| Phase | What | Status |
|---|---|---|
| 0–3 | Django 5 + DRF + PostgreSQL migration | ✅ Complete |
| 4 | Billing — dj-stripe, subscription plans, webhook, endpoint gating | ⏸ Next |
| 5 | Production hardening — Sentry, Docker, CI/CD | ⏸ Backlog |
| ML-1 | AnalysisFeedback model + yfinance cron (data collection foundation) | ⏸ Backlog |
| ML-2 | Signal Confidence Scorer (XGBoost) — needs 6 months of data | ⏸ Future |
| ML-3 | Full ML-augmented pipeline with regime memory | ⏸ Future |
