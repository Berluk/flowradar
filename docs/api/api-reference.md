# FlowRadar — API Reference

**Last updated:** 2026-05-18
**Base URL:** `http://localhost:8000` (dev) / `https://api.flowradar.app` (prod)
**Auth:** All endpoints except `/api/health` and `/api/auth/*` require `Authorization: Bearer <JWT>`.

> **Tier column** — free/pro/analyst tier required (see [PRD §5](../product/prd.md#5-subscription-tiers)).
> Tier gating is not yet enforced (billing Phase 4). Column shows the intended post-Phase-4 access level.

---

## System

| Method | Path | Auth | Tier | Description |
|---|---|---|---|---|
| `GET` | `/api/health` | No | free | Liveness probe — returns `{"status": "ok"}` |

---

## Auth (`/api/auth/*`)

| Method | Path | Auth | Tier | Description |
|---|---|---|---|---|
| `POST` | `/api/auth/register` | No | free | Register new user — body: `{email, password}` |
| `POST` | `/api/auth/login` | No | free | Login — body: `{email, password}` → returns `{access, refresh}` |
| `POST` | `/api/auth/token/refresh` | No | free | Refresh JWT — body: `{refresh}` → returns `{access}` |
| `GET` | `/api/auth/me` | JWT | free | Current user info |

---

## Lake (`/api/lake/*`, `/api/readiness`)

| Method | Path | Auth | Tier | Description |
|---|---|---|---|---|
| `GET` | `/api/readiness` | JWT | free | NYSE-calendar-aware data readiness check |
| `GET` | `/api/lake/status` | JWT | free | Main lake status — last date, row count |
| `POST` | `/api/lake/upload/<mode>` | JWT | free | Upload dark pool EOD CSV → all 3 lakes. `mode`: `main`, `legacy`, `beta`. SSE stream. |
| `GET` | `/api/lake/beta/status` | JWT | analyst | Beta lake status |
| `POST` | `/api/lake/beta/upload` | JWT | analyst | Upload CSV to beta lake only. SSE stream. |

**SSE events (upload):** `log`, `integrity`, `done`, `error`

---

## Analysis (`/api/analysis/*`, `/api/history`)

| Method | Path | Auth | Tier | Description |
|---|---|---|---|---|
| `GET` | `/api/history` | JWT | free | List analysis run history (free: 30 days, pro/analyst: full) |
| `GET` | `/api/history/<id>` | JWT | free | Single analysis run detail |
| `DELETE` | `/api/history/<id>` | JWT | free | Delete analysis run |
| `GET` | `/api/analysis/run/<mode>` | JWT | pro | Run analysis SSE stream. `mode`: `main`, `legacy`. Query: `?ticker=AAPL` |
| `GET` | `/api/analysis/beta/run` | JWT | analyst | Beta CVD analysis SSE stream. Query: `?ticker=AAPL` |
| `GET` | `/api/analysis/beta/validate` | JWT | analyst | Beta lake validation SSE stream |
| `GET` | `/api/analysis/beta/compare` | JWT | analyst | Compare main vs beta CVD |

**SSE events (analysis):** `log`, `done`, `error`, `integrity`

---

## AI Interpretation (`/api/ai/*`)

| Method | Path | Auth | Tier | Description |
|---|---|---|---|---|
| `POST` | `/api/ai/interpret` | JWT | pro | Claude dark pool interpretation SSE. Body: `{ticker, run_id?, mode?}` |
| `POST` | `/api/ai/save/<run_id>` | JWT | pro | Save AI interpretation to AnalysisRun record |

**SSE events:** `log`, `done`, `error`

---

## Market (`/api/market*`)

| Method | Path | Auth | Tier | Description |
|---|---|---|---|---|
| `GET` | `/api/market-quotes` | JWT | free | Live market quotes. Query: `?tickers=AAPL,NVDA` |
| `GET` | `/api/market/volume-profile/<ticker>` | JWT | pro | Volume-at-price profile for ticker |

---

## OI Swing Scanner (`/api/v1/swing/*`)

| Method | Path | Auth | Tier | Description |
|---|---|---|---|---|
| `GET` | `/api/v1/swing/files` | JWT | pro | List available chain-oi CSV files |
| `POST` | `/api/v1/swing/scan` | JWT | pro | Scan uploaded OI CSV for anomalies |
| `POST` | `/api/v1/swing/scan-from-disk` | JWT | pro | Scan latest OI file from `chain_oi_feed/` |
| `POST` | `/api/v1/swing/analyze/batch` | JWT | pro | Claude batch OI analysis (SSE). Body: `{tickers: [...]}` |
| `POST` | `/api/v1/swing/analyze/ticker` | JWT | pro | Claude single-ticker OI analysis (SSE). Body: `{ticker}` |
| `GET` | `/api/v1/swing/search` | JWT | pro | Search OI data. Query: `?ticker=AAPL` |
| `POST` | `/api/v1/swing/search/analyze` | JWT | pro | Search + Claude analysis in one call (SSE) |

**SSE events:** `log`, `done`, `error`

---

## Portfolio Assistant (`/api/assistant/*`)

| Method | Path | Auth | Tier | Description |
|---|---|---|---|---|
| `POST` | `/api/assistant/chat` | JWT | pro | Claude portfolio assistant SSE chat. Body: `{session_id?, message}` |
| `GET` | `/api/assistant/sessions` | JWT | pro | List chat sessions |
| `GET` | `/api/assistant/sessions/<id>` | JWT | pro | Chat session detail with messages |
| `DELETE` | `/api/assistant/sessions/<id>` | JWT | pro | Delete chat session |
| `PATCH` | `/api/assistant/messages/<id>/rate` | JWT | pro | Rate AI message. Body: `{rating: "up"\|"down"\|null}` |
| `GET` | `/api/assistant/portfolio` | JWT | pro | List portfolio positions |
| `POST` | `/api/assistant/portfolio` | JWT | pro | Create position. Body: `{ticker, quantity, avg_cost, ...}` |
| `GET` | `/api/assistant/portfolio/<id>` | JWT | pro | Position detail |
| `PATCH` | `/api/assistant/portfolio/<id>` | JWT | pro | Update position |
| `DELETE` | `/api/assistant/portfolio/<id>` | JWT | pro | Delete position |
| `GET` | `/api/assistant/portfolio/<id>/legs` | JWT | pro | List option legs for position |
| `POST` | `/api/assistant/portfolio/<id>/legs` | JWT | pro | Add option leg |
| `PATCH` | `/api/assistant/portfolio/legs/<id>` | JWT | pro | Update option leg |
| `DELETE` | `/api/assistant/portfolio/legs/<id>` | JWT | pro | Delete option leg |

**SSE events (chat):** `log`, `done`, `error`

---

## Watchlist (`/api/watchlist/*`)

| Method | Path | Auth | Tier | Description |
|---|---|---|---|---|
| `GET` | `/api/watchlist/` | JWT | free | List watchlist tickers (free: max 10) |
| `POST` | `/api/watchlist/` | JWT | free | Add ticker. Body: `{symbol}` |
| `DELETE` | `/api/watchlist/<sym>/` | JWT | free | Remove ticker |

---

## Margin Risk Calculator (`/api/margin/*`)

| Method | Path | Auth | Tier | Description |
|---|---|---|---|---|
| `GET` | `/api/margin/account/` | JWT | pro | Get margin account settings |
| `PATCH` | `/api/margin/account/` | JWT | pro | Update margin account settings |
| `GET` | `/api/margin/positions/` | JWT | pro | List margin positions |
| `POST` | `/api/margin/positions/` | JWT | pro | Add margin position |
| `PATCH` | `/api/margin/positions/<id>/` | JWT | pro | Update margin position |
| `DELETE` | `/api/margin/positions/<id>/` | JWT | pro | Delete margin position |
| `POST` | `/api/margin/stress-test/` | JWT | pro | Run margin stress test. Body: `{shock_pct}` |

---

## Earnings Analyzer (`/api/earnings/*`)

| Method | Path | Auth | Tier | Description |
|---|---|---|---|---|
| `GET` | `/api/earnings/reports/` | JWT | pro | List earnings reports |
| `POST` | `/api/earnings/reports/` | JWT | pro | Upload earnings report (PDF/text) |
| `GET` | `/api/earnings/reports/<id>/` | JWT | pro | Report detail |
| `DELETE` | `/api/earnings/reports/<id>/` | JWT | pro | Delete report |
| `POST` | `/api/earnings/reports/<id>/analyze/` | JWT | pro | Trigger Claude analysis of report |
| `GET` | `/api/earnings/reports/<id>/stream/` | JWT | pro | Claude earnings analysis SSE stream |
| `GET` | `/api/earnings/reports/<id>/analysis/` | JWT | pro | Saved analysis result |
| `POST` | `/api/earnings/reports/<id>/chat/` | JWT | pro | Start earnings follow-up chat (SSE) |
| `GET` | `/api/earnings/reports/<id>/sessions/` | JWT | pro | List chat sessions for report |
| `GET` | `/api/earnings/sessions/<session_id>/` | JWT | pro | Chat session detail |

**SSE events:** `log`, `done`, `error`

---

## Crypto / RWA Assistant (`/api/crypto/*`)

| Method | Path | Auth | Tier | Description |
|---|---|---|---|---|
| `GET` | `/api/crypto/market-context/` | JWT | analyst | Live RWA token prices + Fear & Greed + DeFi TVL |
| `GET` | `/api/crypto/sessions/` | JWT | analyst | List crypto chat sessions |
| `POST` | `/api/crypto/sessions/` | JWT | analyst | Create new crypto session |
| `GET` | `/api/crypto/sessions/<id>/` | JWT | analyst | Session detail |
| `DELETE` | `/api/crypto/sessions/<id>/` | JWT | analyst | Delete session |
| `POST` | `/api/crypto/sessions/<id>/chat/` | JWT | analyst | Claude RWA assistant SSE chat. Body: `{message}` |
| `POST` | `/api/crypto/sessions/<id>/upload/` | JWT | analyst | Upload document to session (PDF/txt) |

**SSE events (chat):** `log`, `done`, `error`

---

## Static Charts

| Method | Path | Auth | Tier | Description |
|---|---|---|---|---|
| `GET` | `/api/charts/main/<path>` | No | — | Serve chart image from `charts_whale/` |
| `GET` | `/api/charts/beta/<path>` | No | — | Serve chart image from `charts_whale_beta/` |

---

## Error Responses

All endpoints return standard DRF error shapes:

```json
{ "detail": "Authentication credentials were not provided." }   // 401
{ "detail": "You do not have permission to perform this action." }  // 403
{ "field_name": ["This field is required."] }  // 400 (validation)
```

Phase 4 billing will add:
```json
{ "code": "plan_required", "required_tier": "pro" }  // 403
```
