# FlowRadar — Institutional Dark Pool Flow Scanner

Institutional flow scanner built on raw dark pool EOD reports (daily CSV files). The system detects the moment large institutions **begin building or closing positions** — not intraday scalping, but swing and positional signals.

The platform now includes two complementary analytical pipelines:

| Pipeline | Input | Signal |
|---|---|---|
| **Whale Pool** | Dark pool EOD CSV | CVD regime + block flow accumulation |
| **OI Swing Scanner** | Options chain OI-change CSV | Institutional options positioning + DP confluence |

---

## Requirements

```bash
# Install uv (package manager) — one time
brew install uv

# Install all dependencies + dev tools
uv sync --dev

# Activate venv
source .venv/bin/activate
```

---

## Architecture

The system is built on a **Data Lake** architecture (`whale_pool_lake.parquet`).
Raw CSV files are compressed into a lightweight Parquet database — millions of trades become a handful of aggregated columns per ticker/day.

### Two CVD Streams

| Stream | What it measures | Direction |
|---|---|---|
| **CVD Intraday** | Aggressive executions ≥ ADV-floor within the session | Hybrid Lee-Ready (NBBO edge + midpoint) |
| **CVD Block ★** | VWAP block crossings — the key swing signal | `price > daily VWAP → buy`, `price < VWAP → sell` |

`DP_Weighted_Net_CVD` = CVD Intraday (after tier filter) + CVD Block

**Why two streams?**
`average_price_trade` (4–14% of daily volume) are VWAP transactions — an institution executes a 400k-share block at the day's average price. That is precisely the moment a position is being built, not noise. Direction is calculated relative to the daily VWAP, not the momentary NBBO.

### Tiered CVD Storage (lake architecture)

CVD Intraday is stored in **8 separate value buckets** instead of a single sum:

| Lake column | Range | Meaning |
|---|---|---|
| `DP_CVD_Intraday_t10k_50k` | $10k–$50k | fragmentation / algo |
| `DP_CVD_Intraday_t50k_150k` | $50k–$150k | potential iceberg fragments |
| `DP_CVD_Intraday_t150k_500k` | $150k–$500k | standard institutional |
| `DP_CVD_Intraday_t500k_2m` | $500k–$2M | block trade |
| `DP_CVD_Intraday_t2m_5m` | $2M–$5M | large block |
| `DP_CVD_Intraday_t5m_10m` | $5M–$10M | large whale |
| `DP_CVD_Intraday_t10m_25m` | $10M–$25M | mega whale |
| `DP_CVD_Intraday_t25m_plus` | $25M+ | ultra whale |

**Why tiers instead of a single sum?** A fixed $150k threshold is too high for small-caps and too low for NVDA. Tiers allow the analysis to dynamically select the appropriate noise level per ticker per day — without rebuilding the lake when the threshold changes.

Trades < $10k (retail PFOF) are excluded entirely at ingestion.

### Dynamic Noise Floor (ADV-based, vectorized)

During analysis, the noise floor is calculated **separately for each session**:

```
Dynamic_Noise_Floor_USD[i] = clip(ADV_20D[i] × 0.05%, min=$25k, max=$500k)
```

For each day, only the tiers whose lower bound ≥ that day's floor are summed (pure Pandas `.where()` vectorization — no row-level loops).

Example: NVDA in 2024 (ADV $8B, floor ~$400k) → only $500k+ blocks included. NVDA in 2026 (ADV $20B, floor $500k) → only $500k+. Small-cap (ADV $50M, floor $25k) → all 6 tiers.

### Dynamic OB/OS Thresholds (ATR-based)

The overbought/oversold threshold from EMA200 is scaled to the ticker's own volatility:

```
Dynamic_OB_Threshold = clip(ATR_20D% × 15, min=8%, max=35%)
```

This prevents false `TOP PROXIMITY` signals on high-vol stocks where ±30% from EMA200 is the norm.

### Corrected DP Dominance

```
DP_Dominance_Pct = DP_Vol / Yahoo_Vol × 100
```

Yahoo Finance Volume = consolidated volume (lit + dark + TRF). Adding DP to the denominator would be double-counting.

### Auto-Backup and Garbage Collector
A pre-merge backup is created in `backups/` before every ingest. Backups older than 30 days are automatically removed.

---

## OI Swing Scanner

The OI Swing Scanner is a second analytical layer that processes the daily **options chain OI-change report** (`chain-oi-changes-YYYY-MM-DD.csv`) from Unusual Whales. It detects abnormal Open Interest spikes on near-term contracts (2–14 DTE) and fuses the signal with the Dark Pool lake for full confluence analysis.

### Pipeline

```
chain-oi-changes-YYYY-MM-DD.csv
        ↓  oi_swing_scanner.py
  Base filters: DTE 2–14 · stock_price > $10 · multi-leg < 30%
        ↓
  Two-tier qualification:
    NEW_POSITION (last_oi < 100): oi_diff ≥ 2000 AND curr_oi ≥ 5000
    EXISTING     (last_oi ≥ 100): oi_change ≥ 200% AND oi_diff ≥ 1000 AND curr_oi ≥ 5000
        ↓
  Derived signals: option_type · spike_tier · directional_bias · ask_ratio
  Flags: near_earnings · is_etf
        ↓
  oi_confluence_service.py  (LEFT JOIN with whale_pool_lake.parquet)
  Lookback: last 10 sessions · institutional CVD tiers ≥ $150k
        ↓
  Confluence status per setup:
    CONVERGENT   — OI direction == DP direction
    DIVERGENT    — opposite directions (still tradeable — hedge / CSP signals)
    NEUTRAL_OI   — no ask/bid dominance in options
    NEUTRAL_DP   — DP net CVD flat across lookback window
    NO_DATA      — ticker absent from DP lake
        ↓
  POST /api/swing/analyze/batch   → Claude: Top 3-5 setups + macro read
  POST /api/swing/analyze/ticker  → Claude: single-setup deep-dive
```

### Qualification thresholds

| Parameter | Value | Rationale |
|---|---|---|
| DTE window | 2–14 days | Swing trade horizon only |
| Min stock price | $10 | Exclude penny stocks |
| Max multi-leg ratio | 30% | Filter spread/hedge noise |
| NEW_POSITION min OI diff | 2 000 contracts | Fresh positioning signal |
| EXISTING min OI change | 200% (×2.0) | Confirmed institutional spike |
| Min curr_oi | 5 000 contracts | Minimum market impact threshold |

### Directional bias logic

| Option type | Volume condition | Bias |
|---|---|---|
| CALL | prev_ask_volume > prev_bid_volume | BULLISH — paying up for calls |
| CALL | prev_bid_volume > prev_ask_volume | BEARISH — selling calls |
| PUT | prev_ask_volume > prev_bid_volume | BEARISH — paying up for puts |
| PUT | prev_bid_volume > prev_ask_volume | BULLISH — selling puts (bullish exposure) |
| Any | equal volumes | NEUTRAL |

### Dark Pool confluence

Before the AI analysis, each setup is enriched with a `dark_pool_context` node. This queries the last 10 sessions of institutional DP flow from `whale_pool_lake.parquet` (tiers ≥ $150k) for that ticker and computes:

```
dp_computed_net_cvd = sum(institutional_intraday_tiers) + sum(dp_cvd_block)
```

Tickers absent from the lake receive `"confluence_status": "NO_DATA"` — they are **never dropped** (LEFT JOIN semantics).

### AI analysis (Claude)

The AI analyst role is **Senior Quantitative Options Strategist** with hard-coded rules:

- **DIVERGENT ≠ rejected trade** — model must evaluate hedge / Cash-Secured-Put interpretations
- **No naked options** — all strategies must be risk-defined (spreads, defined-risk plays only)
- **Execution plan required** — Option A (stock with DP-derived stop-loss) or Option B (debit/credit spread with R/R)
- **Conviction score 1–10** — calibrated to confluence, premium size, DP footprint, flags

---

## 🤖 AI Layer (Claude / Anthropic)

All AI pipelines use the **Anthropic Claude API** via the official `anthropic` SDK.

**Prompt caching** is enabled across all five services (`dark_pool_ai_service`, `oi_swing_ai_service`, `earnings_analysis_service`, `crypto_assistant_service`, `portfolio_assistant_service`). Static system prompt blocks are marked with `cache_control: {type: ephemeral}` (TTL 5 min, min 1 024 tokens). Dynamic cross-context (crossing between assistants) is always injected as a separate, uncached trailing block so it is never served stale.

### Setup

1. Get an API key at **https://console.anthropic.com**
2. Add it to `.env` (repo root):

```env
ANTHROPIC_API_KEY=sk-ant-...
# Optional — override default model
# CLAUDE_MODEL=claude-sonnet-4-6
```

3. Restart the backend: `./start.sh` or `make backend`

### Models

| Key | Model ID | Use case |
|---|---|---|
| `sonnet` | `claude-sonnet-4-6` | Default — fast, high quality |
| `opus` | `claude-opus-4-6` | Deep analysis, complex reads |

### Whale Pool interpretation

```
whale_pool_feed.py stdout + summary_json
        ↓  (server-side signal filter)
  Only signal-rich lines kept:
  BLOCK TRADE · REGIME · VWAP · ANOMALY · WHALE
  ACCUMULATION · DISTRIBUTION · DARK POOL · PREMIUM
        ↓
  POST /api/ai/interpret  (Django/DRF)
        ↓
  Claude (system prompt: Senior Dark Pool Analyst)
        ↓
  SSE stream → AiPanel.vue  (rendered Markdown)
        ↓
  Optional: PATCH /api/ai/save/{run_id} → PostgreSQL
```

### OI Swing interpretation

```
chain-oi-changes CSV
        ↓
  POST /api/swing/scan → JSON (setups + scan_summary)
        ↓
  POST /api/swing/analyze/batch
  → Claude: Top 3-5 setups · macro sentiment read · red flags
  SSE stream → batch AI panel (Markdown)
        ↓
  Click row → POST /api/swing/analyze/ticker
  → Claude: deep-dive for single setup
  SSE stream → slide-over drawer (Markdown)
```

**Why two separate services?**
`dark_pool_ai_service.py` and `oi_swing_ai_service.py` are fully isolated — separate system prompts, analyst roles, prompt builders, and API clients. Zero cross-imports. Each service can be upgraded or temperature-tuned independently.

### Language toggle (EN / PL)

The request is **always sent in English** (the system prompt is in English for optimal model performance). A `locale` parameter controls the *response* language:

- `🇬🇧 English` — model responds in English (default)
- `🇵🇱 Polish` — a translation instruction is appended to the prompt; the model responds in Polish

The toggle is available in all AI panel headers and defaults to the current app language.

### Manual trigger

AI analysis buttons are **never triggered automatically** — you decide when to call the API.

---

## Project Structure

```
flowradar/
├── whale_pool_feed.py              ← main script (dual-stream, tiered CVD)
├── whale_pool_feed_legacy.py       ← legacy v1 (weighted CVD, archive only)
├── whale_pool_feed_beta.py         ← beta engine (stricter ADV floor)
├── whale_pool_lake.parquet         ← main DP lake (tiered schema)
├── whale_pool_lake_legacy.parquet
├── whale_pool_lake_beta.parquet
├── oi_swing_scanner.py             ← OI anomaly scanner (2–14 DTE, two-tier)
├── oi_confluence_service.py        ← LEFT JOIN enrichment with DP lake
├── lake_integrity.py               ← integrity checker (runs after every upload)
├── manage.py                       ← Django entry point
├── Makefile                        ← command shortcuts
├── pytest.ini                      ← test configuration
├── pyproject.toml                  ← all deps (uv) · runtime + dev groups
│
├── dark_pool_feed/                 ← raw DP CSVs (dp-eod-report-YYYY-MM-DD.csv)
├── chain_oi_feed/                  ← OI chain CSVs (chain-oi-changes-YYYY-MM-DD.csv)
├── charts_whale/                   ← main charts
├── charts_whale_beta/
├── backups/                        ← automatic lake backups
│
├── apps/                           ← Django apps — all backend logic
│   ├── accounts/                   ← user model · allauth · simplejwt
│   ├── analysis/                   ← AnalysisRun · AnalysisFeedback · SSE analysis
│   ├── lake/                       ← CSV upload · lake status (3-lake invariant)
│   ├── market/                     ← market quotes
│   ├── ai/                         ← Claude dark pool interpretation (SSE)
│   ├── oi_swing/                   ← OI scanner endpoints
│   ├── assistant/                  ← PortfolioPosition · ChatSession · SSE chat
│   ├── earnings/                   ← earnings analyzer + document parsing
│   ├── margin/                     ← margin risk calculator
│   ├── watchlist/                  ← user watchlist (persisted)
│   ├── crypto/                     ← RWA/tokenization assistant (SSE chat + file upload)
│   └── billing/                    ← dj-stripe · SubscriptionPlan (Phase 4)
│
├── services/                       ← framework-agnostic service layer
│   ├── lake_ingestion.py           ← stream_all_lakes() — upload invariant
│   ├── whale_main_service.py
│   ├── whale_legacy_service.py
│   ├── whale_beta_service.py
│   ├── dark_pool_ai_service.py     ← Claude · Whale Pool dark pool analyst
│   ├── oi_swing_ai_service.py      ← Claude · Options Strategist
│   ├── portfolio_assistant_service.py ← Claude · portfolio context + multi-turn
│   ├── crypto_data_service.py      ← CoinGecko · DefiLlama · Fear&Greed index
│   ├── crypto_assistant_service.py ← Claude · RWA/tokenization thematic chat
│   └── market_quotes_service.py
│
├── flowradar/                      ← Django project config
│   ├── settings/
│   │   ├── base.py
│   │   ├── development.py
│   │   └── production.py
│   ├── urls.py                     ← root URL conf (/api/* prefixes)
│   └── asgi.py                     ← ASGI entry point (uvicorn)
│
├── frontend/src/
│   ├── views/
│   │   ├── MainView.vue            ← Whale Pool main
│   │   ├── BetaView.vue
│   │   ├── LegacyView.vue
│   │   ├── HistoryView.vue
│   │   ├── GuideView.vue
│   │   ├── SwingView.vue           ← OI Swing Scanner (upload · table · drawer)
│   │   ├── LoginView.vue
│   │   ├── RegisterView.vue
│   │   ├── AssistantView.vue       ← Portfolio Assistant (chat + portfolio manager)
│   │   ├── EarningsView.vue        ← Earnings Analyzer
│   │   ├── MarginView.vue          ← Margin Risk Calculator
│   │   └── CryptoView.vue          ← RWA/Tokenization Assistant
│   ├── stores/
│   │   ├── analysisStore.ts
│   │   ├── betaStore.ts
│   │   ├── marketQuotesStore.ts
│   │   ├── watchlistStore.ts
│   │   ├── swingStore.ts
│   │   ├── authStore.ts
│   │   ├── assistantStore.ts
│   │   ├── earningsStore.ts
│   │   ├── marginStore.ts
│   │   └── cryptoStore.ts          ← sessions · messages · market context · SSE
│   ├── components/
│   │   ├── AiPanel.vue             ← Whale Pool AI panel
│   │   ├── CsvUpload.vue
│   │   ├── LiveTerminal.vue
│   │   ├── ChatPanel.vue           ← Portfolio Assistant chat
│   │   ├── CryptoChatPanel.vue     ← RWA Tokenization chat + file upload
│   │   └── …
│   ├── composables/
│   │   ├── useSSE.ts
│   │   ├── useAuth.ts
│   │   └── useMoodColor.ts
│   └── i18n/
│       ├── en.ts
│       └── pl.ts
│
├── tests/
│   ├── conftest.py                 ← shared DP CSV fixtures
│   ├── main/
│   │   └── test_whale_pool_feed.py      ← 65 tests · main engine
│   ├── legacy/
│   │   └── test_whale_pool_feed_legacy.py ← 29 tests · legacy engine
│   ├── integration/
│   │   ├── test_lake_calendar_integrity.py
│   │   ├── test_lake_completeness.py
│   │   └── test_lake_data_quality.py
│   └── swing/
│       ├── conftest.py             ← OI CSV fixtures · minimal lake fixture
│       ├── test_oi_swing_scanner.py
│       ├── test_oi_confluence_service.py
        ├── test_oi_swing_ai_service.py
│       └── test_oi_swing_router.py
│
└── scripts/
    ├── fix_phantom_date.py         ← remove phantom dates (dry-run / --apply)
    ├── sync_legacy_lake.py         ← sync legacy lake from dark_pool_feed/
    └── migrate_sqlite_to_pg.py     ← one-time SQLite → PostgreSQL migration
```

---

## Workflow

### Step 1 — Load a new dark pool CSV

```bash
make feed FILE=dark_pool_feed/dp-eod-report-2026-03-14.csv
```

or directly:

```bash
python whale_pool_feed.py --update_file dark_pool_feed/dp-eod-report-2026-03-14.csv
```

### Step 2 — Analyse a ticker (Whale Pool)

```bash
make scan TICKER=NOW
make scan TICKER=NVDA MIN_DOM=10
```

### Step 3 — OI Swing Scan (via UI)

1. Download the daily `chain-oi-changes-YYYY-MM-DD.csv` from Unusual Whales
2. Open the **Swing** tab in the FlowRadar UI
3. Upload the CSV → scanner qualifies setups and enriches with DP confluence
4. Click **Analyze Top Setups** for a Gemini macro overview
5. Click any row to open the deep-dive drawer for a single setup

Or directly via API:

```bash
# Scan and get JSON
curl -X POST http://localhost:8000/api/swing/scan \
  -F "file=@chain_oi_feed/chain-oi-changes-2026-03-16.csv"

# Batch AI overview (SSE)
curl -X POST http://localhost:8000/api/swing/analyze/batch \
  -H "Content-Type: application/json" \
  -d '{"setups": [...], "locale": "en"}'
```

### Bulk import of full history

```bash
make build        # all CSVs → whale_pool_lake.parquet (main)
make buildall     # all CSVs → all three lakes (main + legacy + beta)
```

### Tests

```bash
python -m pytest tests/              # all tests (153 swing + 118 existing)
python -m pytest tests/main/         # main engine only
python -m pytest tests/legacy/       # legacy only
python -m pytest tests/swing/        # OI scanner + confluence + AI + router
python -m pytest -m "not integration" # skip lake file tests
```

---

## 🤖 Portfolio Assistant (Claude AI)

The Portfolio Assistant is a conversational AI analyst embedded in the platform. It automatically pulls dark pool context for your tracked positions and streams a structured analysis via Claude.

### How it works

Every message you send triggers an automatic context fetch — no manual steps:

```
User sends message
        ↓
  Load portfolio positions from PortfolioManager
        ↓
  Polars scan_parquet — last 20 sessions of CVD for each position ticker
        ↓
  Volume Profile (VAP/POC) — computed from dark_pool_feed/ CSVs (last 30 days)
        ↓
  Recent AnalysisRun records — last 3 Gemini/AI analyses for those tickers
        ↓
  All data injected into system prompt → Claude API (claude-sonnet-4-6 or claude-opus-4-6)
        ↓
  SSE stream → ChatPanel.vue (token-by-token Markdown rendering)
```

### Setup

1. Get an Anthropic API key at **https://console.anthropic.com**
2. Add it to `.env`:

```env
ANTHROPIC_API_KEY=sk-ant-...
```

3. Restart the backend: `make backend`

### Usage

1. Open the **Assistant** tab (robot icon in the navbar)
2. Click **Portfel / Portfolio** (top right) → add your positions (ticker, quantity, avg cost)
3. Start chatting — the AI already has your latest dark pool data in context
4. **Quick (Sonnet)** — fast responses, same model quality for most queries
5. **Deep (Opus)** — slower, more thorough — use for complex multi-ticker reads
6. **EN / PL toggle** — Claude responds in the selected language

### Important constraints

- Context is scoped to **portfolio tickers only** — asking about TSLA without it in the portfolio returns no dark pool data for TSLA
- Rate limit: **20 requests per hour** per user
- Message limit: **4000 characters** per message
- The assistant **builds on conversation history** — follow-up questions are understood in context of prior analysis

### Models

| Key | Model ID | Use case |
|---|---|---|
| `sonnet` | `claude-sonnet-4-6` | Default — fast, high quality |
| `opus` | `claude-opus-4-6` | Deep analysis, complex multi-ticker reads |

---

## 🪙 RWA / Tokenization Assistant

A thematic AI analyst focused on Real-World Asset tokenization — BUIDL, Ondo, Centrifuge, Maple, MANTRA, Superstate, and the broader institutional DeFi infrastructure.

### Market context (live, injected at session start)

| Source | Data |
|---|---|
| **CoinGecko** | Prices, market cap, 24h volume for 7 tracked RWA tokens |
| **DefiLlama** | TVL for 7 RWA protocols (Ondo, Centrifuge, Superstate, Maple, BUIDL, Franklin OnChain, Securitize) |
| **Alternative.me** | Crypto Fear & Greed index |

All three sources are fetched concurrently at session creation and stored in `market_snapshot` (JSONField). The AI receives this data as a formatted block in its system prompt.

### Pipeline

```
User creates session → fetch CoinGecko + DefiLlama + F&G (concurrent)
        ↓
  market_snapshot saved to CryptoSession
        ↓
  User message → POST /api/crypto/sessions/<pk>/chat/
        ↓
  Build message history (last 50 turns)
  Inject market context block into system prompt
        ↓
  Claude SSE stream → CryptoChatPanel.vue (Markdown)
        ↓
  assistant message persisted → CryptoMessage
  session auto-titled from first user message
```

### File upload

Documents can be uploaded as conversation context (`POST /api/crypto/sessions/<pk>/upload/`):
- Supported: `.pdf`, `.txt`, `.docx`, `.md` (max 20 MB)
- Text extracted and injected as a `=== DOCUMENT: filename ===` message in the conversation
- Paperclip icon in `CryptoChatPanel.vue`

### Knowledge scope (system prompt)

- Infrastructure: CCIP, LayerZero, ERC-3643, Chainlink PoR
- Protocols: Ondo, Centrifuge, Maple, MANTRA, Superstate, Realio
- Institutional: BlackRock BUIDL, Franklin OnChain, JPMorgan Onyx, Fidelity
- Regulation: MiCA, SAB 121, Basel III crypto rules, IOSCO principles
- Hard constraints: **no price targets, no TA, no allocation %**

---

## All commands (Makefile)

```bash
make help                                    # full command list

# Main script (dual-stream, tiered CVD)
make feed FILE=dark_pool_feed/dp-eod-report-YYYY-MM-DD.csv
make scan TICKER=XYZ
make scan TICKER=XYZ MIN_DOM=10
make build
make buildall

# Legacy v1 (archive)
make legacy_feed FILE=...
make legacy_scan TICKER=XYZ

# Chart cleanup (keeps last 2 per ticker)
make clean
```

---

## How to read the terminal report

### 🎯 WHALE FLOW SUMMARY (last 20 sessions)

| Field | Meaning |
|---|---|
| **Current regime** | Dominant regime + number of sessions in that regime |
| **Price change (20D)** | Price change over the analysis window |
| **Combined CVD (20D)** | Total CVD from both streams |
| **CVD Intraday** | Aggressive institutional orders (after ADV tier filter) |
| **CVD Block ★** | VWAP blocks — **the most important swing signal** |
| **Block flow** | BUY_VOL vs SELL_VOL in shares — net shows direction |
| **Structural CVD (20D)** | Rolling 20-session CVD — structural bias signal |
| **Passive vol** | Volume at the midpoint — silent absorption |
| **Whale trades** | Number of ≥ $5M blocks in the 20D window |
| **Avg DP dominance** | % of dark pool volume vs the public market |
| **Dynamic calibration** | Current ADV noise floor and OB/OS thresholds from EMA200 for this ticker |

### Divergence alerts

| Alert | Interpretation |
|---|---|
| ⚠️ BULLISH DIVERGENCE | Price falling but CVD rising — institutions buying the dip. Look for entry. |
| ⚠️ BEARISH DIVERGENCE | Price rising but CVD falling — distribution into strength. Tighten stop-losses. |
| ✅ CONFIRMED BUY/SELL | Price and CVD aligned — signal confirmed. |
| ➖ NO STRONG SIGNAL | No clear confirmation. |

### Swing regimes

| Regime | Condition |
|---|---|
| `🕵️ STEALTH ACCUMULATION` | CVD 5D & 20D positive + extreme dominance + price deep below EMA200 (ATR-based threshold) |
| `🌋 TOP PROXIMITY` | CVD 5D & 20D negative + extreme dominance + price well above EMA200 (ATR-based threshold) |
| `SWING ACCUMULATION 🟢` | CVD 5D & 20D positive + dominance above threshold |
| `SWING DISTRIBUTION 🔴` | CVD 5D & 20D negative + dominance above threshold |
| `NEUTRAL / NOISE ⚖️` | CVD 5D & 20D conflicting or dominance below threshold |

> OB/OS thresholds (for STEALTH and TOP PROXIMITY) are **dynamic** — scaled to the ticker's ATR, not fixed ±15%/±20%.

### Session table (last 10 days)

* **CVD Intraday** — intraday aggression per session (after ADV-floor filter)
* **CVD Block ★** — VWAP blocks per session. Several consecutive negative days = systematic distribution
* **CVD 20D** — structural bias (reliable only after ~25 sessions of history)
* **Dom 5D** — signal reliability. Below threshold → `NEUTRAL / NOISE`

---

## Operational notes

- **Minimum history for a reliable Rolling 20D CVD: 60 sessions (~3 months)**. With less history the structural signal is unstable — Dynamic_Dom_Threshold and Rolling 20D need time to stabilise.
- **After changing the lake architecture (tiered schema) a full rebuild is required**: `make build` with all CSVs. The old lake (`whale_pool_lake_legacy.parquet`) has a different schema and is not compatible.
- CSV upload order does not matter — Polars deduplicates by `ticker/date`.
- `MIN_DOM` (default 15%) — Dark Pool dominance threshold below which the signal is treated as noise. For small-cap stocks lower to 10%.
- `CVD Block` with limited history can be distorted by one-off blocks — look for a **multi-day trend**, not a single session.
- **Dynamic calibration** shown in the tear sheet displays the currently active thresholds for the analysed ticker — worth checking before interpreting signals.
- **OI Swing Scanner lookback** (default 10 sessions) — the DP confluence window. Increase to 15–20 for thinly traded names to accumulate enough signal.
- **DIVERGENT setups** — do not dismiss them. A BEARISH DP + CALL OI spike often indicates covered-call writing (bearish hedge, not directional bet). The Gemini analyst is instructed to evaluate this before drawing conclusions.
- **`chain_oi_feed/` is gitignored** — Unusual Whales OI chain data is paid/personal. Never commit it.
