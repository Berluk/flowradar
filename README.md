# Quantamental Dark Pool — Institutional Flow Scanner

Institutional flow scanner built on raw tick-by-tick data from Unusual Whales (Dark Pool EOD reports). The system detects the moment large institutions **begin building or closing positions** — not intraday scalping, but swing and positional signals.

## Requirements

```bash
pip install polars pandas yfinance matplotlib pyarrow pytest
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

CVD Intraday is stored in **6 separate value buckets** instead of a single sum:

| Lake column | Range | Meaning |
|---|---|---|
| `DP_CVD_Intraday_t10k_50k` | $10k–$50k | fragmentation / algo |
| `DP_CVD_Intraday_t50k_150k` | $50k–$150k | potential iceberg fragments |
| `DP_CVD_Intraday_t150k_500k` | $150k–$500k | standard institutional |
| `DP_CVD_Intraday_t500k_2m` | $500k–$2M | block trade |
| `DP_CVD_Intraday_t2m_5m` | $2M–$5M | large block |
| `DP_CVD_Intraday_t5m_plus` | $5M+ | whale |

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

## 🤖 AI Interpretation (Gemini Flash)

After running a whale analysis you can request an AI-powered interpretation of the results directly from the dashboard. The feature uses **Google Gemini 2.0 Flash** via the official `google-genai` SDK.

### Setup

1. Get a free API key at **https://aistudio.google.com/app/apikey**
2. Add it to `backend/.env`:

```env
GEMINI_API_KEY=your_key_here
# Optional — override model (default: gemini-2.0-flash)
# GEMINI_MODEL=gemini-2.0-flash
```

3. Restart the backend: `uvicorn backend.main:app --reload --port 8000`

### How it works

```
whale_pool_feed.py stdout + summary_json
        ↓  (server-side signal filter)
  Only signal-rich lines kept:
  BLOCK TRADE · REGIME · VWAP · ANOMALY · WHALE
  ACCUMULATION · DISTRIBUTION · DARK POOL · PREMIUM
  Large-number lines (≥5 digits) · Emoji summary lines
        ↓
  POST /api/ai/interpret  (FastAPI)
        ↓
  Gemini Flash API  (system prompt in English)
        ↓
  SSE stream → AiPanel.vue  (rendered Markdown)
        ↓
  Optional: PATCH /api/ai/save/{run_id} → SQLite
```

**Why filter logs first?** Raw stdout from whale_pool_feed can be 100–300 lines. The filter strips tqdm progress bars, separator lines, and verbose library output, reducing the payload to ~10–30 signal-rich lines and cutting token cost by ~80%.

### Language toggle (EN / PL)

The request is **always sent in English** (the system prompt is in English for optimal model performance). A `locale` parameter controls the *response* language:

- `🇬🇧 English` — model responds in English (default)
- `🇵🇱 Polish` — a translation instruction is appended to the prompt; the model responds in Polish

The toggle is available directly in the AI panel header and defaults to the current app language.

### Manual trigger

The button **🤖 Analyze with AI** appears below the flow chart after a successful analysis. It is **never triggered automatically** — you decide when to call the API.

### Estimated token cost (Gemini 2.0 Flash)

| Scenario | Input tokens (est.) | Output tokens | Cost |
|---|---|---|---|
| Typical analysis (filtered logs) | ~1 500 | ~500 | **~$0.003** |
| Heavy analysis (many block trades) | ~3 000 | ~800 | **~$0.006** |
| 10 analyses / day | — | — | **~$0.03–0.06 / day** |

Prices based on Gemini 2.0 Flash public pricing (March 2026).

### Save to history

After the AI response is complete, a **Save** button appears (requires a valid `run_id`). This persists the full interpretation text to the `analysis_runs` table in SQLite under the `ai_interpretation` column.

---



```
flowradar/
├── whale_pool_feed.py          ← main script (dual-stream, tiered CVD)
├── whale_pool_lake.parquet     ← main database (tiered schema)
├── whale_pool_feed_legacy.py   ← legacy v1 (weighted CVD, archive only)
├── whale_pool_lake_legacy.parquet
├── bulk_udpate_db_data.py      ← bulk CSV import
├── cleanup_charts.py           ← old chart cleanup
├── Makefile                    ← command shortcuts
├── pytest.ini                  ← test configuration
├── dark_pool_feed/             ← raw CSV files from Unusual Whales
├── charts_whale/               ← main charts (whale_pool_feed.py)
├── charts_whale_legacy/        ← legacy v1 charts
├── backups/                    ← automatic lake backups
├── backend/
│   ├── main.py                 ← FastAPI app entry point
│   ├── .env                    ← secrets (GEMINI_API_KEY etc.) — never commit
│   ├── requirements.txt
│   ├── routers/
│   │   ├── analysis.py         ← SSE analysis endpoints
│   │   ├── ai_analysis.py      ← POST /api/ai/interpret · PATCH /api/ai/save
│   │   ├── history.py
│   │   └── lake.py
│   ├── services/
│   │   ├── whale_main_service.py
│   │   ├── gemini_service.py   ← Gemini Flash streaming client + log filter
│   │   └── …
│   └── models/
│       └── analysis_run.py     ← SQLAlchemy model (includes ai_interpretation col)
├── frontend/
│   └── src/
│       ├── components/
│       │   ├── AiPanel.vue     ← AI interpretation panel (EN/PL toggle)
│       │   └── …
│       ├── i18n/
│       │   ├── en.ts           ← English translations (includes ai.* keys)
│       │   └── pl.ts           ← Polish translations (includes ai.* keys)
│       └── stores/
│           └── analysisStore.ts ← includes aiInterpretation state
└── tests/
    ├── conftest.py             ← shared fixtures (CSV builders)
    ├── test_gemini_service.py  ← 24 unit tests for AI service
    ├── main/
    │   └── test_whale_pool_feed.py      ← 65 tests for the main script
    └── legacy/
        └── test_whale_pool_feed_legacy.py  ← 29 tests for legacy
```

---

## Workflow

### Step 1 — Load a new CSV file

```bash
make feed FILE=dark_pool_feed/dp-eod-report-2026-03-14.csv
```

or directly:

```bash
python whale_pool_feed.py --update_file dark_pool_feed/dp-eod-report-2026-03-14.csv
```

### Step 2 — Analyse a ticker

```bash
make scan TICKER=NOW
make scan TICKER=NVDA MIN_DOM=10
```

or directly:

```bash
python whale_pool_feed.py NOW
python whale_pool_feed.py TICKER=NOW        # both forms work
```

### Bulk import of full history

```bash
make build        # all CSVs → whale_pool_lake.parquet (main)
make buildall     # all CSVs → both lakes (main + legacy)
```

### Tests

```bash
python -m pytest tests/           # all tests
python -m pytest tests/main/      # main script only
python -m pytest tests/legacy/    # legacy only
```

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
