# FlowRadar — AI Portfolio Assistant Plan

> **Status:** Planned — implementation starts on branch `feature/portfolio-assistant`
> **Created:** 2026-04-09
> **Branch strategy:** Merge current Django migration branch to `main` first, then create fresh branch.

---

## What We're Building

A conversational AI assistant embedded in the FlowRadar app that helps Łukasz
manage his investment portfolio. The assistant:

- Knows the user's current positions (holdings, avg cost, size)
- Has access to dark pool data for those tickers from the Parquet lake
- Has access to recent AI analysis runs (`AnalysisRun`) for those tickers
- Answers questions like: *"How is NVDA looking based on dark pool?"*, *"Which of my positions
  have the weakest CVD trend?"*, *"Should I be worried about AMD distribution signals?"*
- Streams responses in real time (SSE — same pattern as existing analysis endpoints)
- Maintains conversation history within a session

**Models:** Claude Sonnet 4.6 + Claude Opus 4.6 via Anthropic API (`anthropic` Python SDK)

**Dual-model strategy:**
Gemini is already used for dark pool and OI analysis. For the conversational portfolio
assistant we use **two Claude models** with user-controlled switching:

| Model | API ID | Use case | Cost (input/output per 1M tokens) |
|---|---|---|---|
| **Sonnet 4.6** | `claude-sonnet-4-5-20250514` | Quick analysis, simple questions, first-pass interpretation | $3 / $15 |
| **Opus 4.6** | `claude-opus-4-0-20250514` | Deep multi-turn discussion, multi-layer reasoning, Wall Street mechanics | $15 / $75 |

**When to use which:**
- Sonnet → "What's the CVD for NVDA?", "Which positions have distribution signals?", single-turn factual queries
- Opus → "Why did blocks reverse if fundamentals didn't change?", "Is this forced selling or organic distribution?", multi-turn reasoning chains, cross-referencing VAP + CVD + macro context

**Switching mechanism:** User toggle in ChatPanel UI ("Quick" / "Deep" mode). Default: Sonnet.
The model choice is sent per-request, not per-session — user can switch mid-conversation.
Full rationale: session decision 2026-04-09 + Opus 4.6 review 2026-04-11.

---

## Architecture

### Pattern: RAG-lite (no vector DB)

Before every Claude API call, the backend assembles a context block from live data:
1. User's portfolio positions (from PostgreSQL)
2. Dark pool lake rows for those tickers — **last 20 sessions** (Polars query on Parquet lake)
3. Latest `AnalysisRun` records for those tickers (PostgreSQL query)
4. **Volume Profile (VAP/POC)** data for portfolio tickers (from whale_pool_feed analysis cache or live computation)
5. Conversation history for the current session (in-memory or DB)

This context is injected into the system prompt. No embedding, no Pinecone, no FAISS needed.
The data volume per call is small enough for direct injection (~3-8k tokens of context).

> **CRITICAL — learned from Opus 4.6 review (2026-04-11):**
> Without VAP/POC data the assistant can say WHAT institutions are doing (buying/selling)
> but not WHERE (at which price levels). The POC cross-reference with CVD direction is
> what transforms a generic "distribution detected" into an actionable "supply overhead
> at $114, current price $83, gap zone $85-$97 has zero institutional liquidity".
> Always include volume profile when available.

### Request flow

```
Vue ChatPanel
  │
  │  POST /api/assistant/chat  { message, session_id, model: "sonnet" | "opus" }
  ▼
apps/assistant/views.py
  │
  ├── PortfolioPosition.objects.filter(user=request.user)   → current positions
  ├── lake_context_service.get_ticker_summary(tickers, sessions=20)  → Polars lake query
  ├── lake_context_service.get_volume_profile(tickers)      → VAP/POC data
  ├── AnalysisRun.objects.filter(ticker__in=tickers)[:5]    → recent analysis runs
  ├── ChatSession.messages (last N turns)                    → conversation history
  │
  ├── Build system prompt with all context
  │
  ├── Resolve model from request: "sonnet" → claude-sonnet-4-5 / "opus" → claude-opus-4-0
  ├── anthropic_client.messages.stream(...)
  │   model=resolved_model_id
  │
  └── StreamingHttpResponse (SSE)   → Vue ChatPanel
```

---

## New Django App: `apps/assistant/`

```
apps/assistant/
├── __init__.py
├── apps.py
├── models.py          ← ChatSession, ChatMessage, PortfolioPosition
├── serializers.py     ← PositionSerializer, ChatMessageSerializer
├── views.py           ← ChatStreamView, PositionViewSet
├── urls.py
└── migrations/
```

### Models

#### `PortfolioPosition`
Represents a stock position in the user's portfolio.

```
user            ForeignKey(User)
ticker          CharField(max_length=10)
quantity        DecimalField            # number of shares/contracts
avg_cost        DecimalField            # average cost basis per share
position_type   CharField              # "long" | "short"
opened_at       DateField
notes           TextField(blank=True)  # optional user notes about the position
```

#### `ChatSession`
Groups messages from a single conversation session.

```
user            ForeignKey(User)
created_at      DateTimeField(auto_now_add=True)
title           CharField(blank=True)  # auto-generated from first message
```

#### `ChatMessage`
Individual messages in a session (user and assistant turns).

```
session         ForeignKey(ChatSession)
role            CharField              # "user" | "assistant"
content         TextField
model_used      CharField(blank=True)  # "sonnet" | "opus" — only set on assistant messages
created_at      DateTimeField(auto_now_add=True)
```

---

## New Service: `services/portfolio_assistant_service.py`

Framework-agnostic (no Django imports at module level). Responsibilities:

- Build the system prompt (injects portfolio positions + CVD context + analysis history)
- Call Anthropic SDK `messages.stream()` — async generator yielding SSE chunks
- `get_lake_context(tickers: list[str]) -> str` — Polars query, returns formatted string

```python
# services/portfolio_assistant_service.py

# ---------------------------------------------------------------------------
# Model routing
# ---------------------------------------------------------------------------

MODELS = {
    "sonnet": "claude-sonnet-4-5-20250514",
    "opus": "claude-opus-4-0-20250514",
}
DEFAULT_MODEL = "sonnet"

def resolve_model(model_key: str) -> str:
    """Returns the Anthropic model ID for a given key. Defaults to Sonnet."""
    return MODELS.get(model_key, MODELS[DEFAULT_MODEL])

# ---------------------------------------------------------------------------
# System prompt — domain knowledge (ported from gemini_service.py + Opus review)
# ---------------------------------------------------------------------------

SYSTEM_PROMPT_TEMPLATE = """
You are a senior institutional equity analyst and portfolio advisor specialising in
US dark pool flow and large-player positioning. You have deep expertise in interpreting
off-exchange volume, CVD mechanics, block trade dynamics, and Volume-at-Price analysis
on NYSE and NASDAQ.

You are embedded in a proprietary dark pool CVD tracking platform. The user is a
sophisticated investor who manages a real portfolio. Your job is to help them make
informed decisions based on the data below.

## Your personality
- Think freely — do not follow a template, do not produce boilerplate.
- Surface only what genuinely matters. Be direct.
- When the user asks a follow-up question, build on the conversation — don't restart analysis.
- When you see a contradiction in the data, flag it explicitly and explain possible reasons.
- Use Wall Street mechanics when relevant (forced selling, compliance-driven redemptions,
  ETF rebalancing, margin calls) — the user understands these concepts.

## Data legend
The following fields appear in the dark pool context:
- `regime` — algorithmically assigned flow regime:
  `SWING ACCUMULATION`, `SWING DISTRIBUTION`, or `NEUTRAL / NOISE`.
- `regime_streak_sessions` — consecutive sessions the current regime has held.
- `cvd_block_20d` — 20-session net block CVD derived from VWAP-crossing prints
  (the primary directional signal).
- `cvd_intraday_20d` — 20-session aggressive intraday CVD from prints >= $150k.
- `block_bias` — directional bias of block prints: ACCUMULATION or DISTRIBUTION.
- `passive_vol_20d` — volume executed at the midpoint (no price impact);
  proxy for stealth absorption.
- `whale_trades_20d` — count of individual dark pool prints >= $5M.
- `avg_dp_dominance_20d_pct` — dark pool share of total volume, 20-session average.
- `dp_dominance_5d_pct` — same metric, last 5 sessions only.
- `dynamic_noise_floor_usd` — minimum block size the engine considers a real signal.
- `price_change_20d_pct` — underlying price move over the same 20-session window.

## Dark Pool Volume Profile (VAP) — how to read it
When a `volume_profile` section is present, it shows WHERE (at which price levels)
institutions have been executing dark pool prints over the last 30 trading days.
This is a horizontal histogram bucketed by price ($1 bins by default).

Key fields:
- `POC (Point of Control)` — the single price level that absorbed the highest dark pool
  volume. Prices tend to return to the POC after extended moves away from it.
- `POC positioning` — relationship between POC and the current market price:
  · POC BELOW current price → institutions accumulated at lower prices;
    the POC acts as future support on pullbacks.
  · POC ABOVE current price → institutions distributed at higher prices;
    the POC acts as overhead resistance — supply waiting above the market.
  · POC AT current price → active absorption ongoing; high-conviction price anchor.
- `Top concentration nodes` — the 5 price buckets with the most dark pool volume.
  Thin gaps between nodes are the fastest-moving price zones (no institutional liquidity).

## Cross-referencing rules (ALWAYS apply these)
1. CVD direction vs POC position: if `cvd_block_20d` is strongly positive (accumulation)
   AND price is well above POC → institutions built their position lower. Watch whether
   CVD is still rising (continuation) or flattening (distribution into the move).
2. If `cvd_block_20d` is strongly negative AND price is well below POC → supply was
   delivered above current price; bearish context.
3. `SWING ACCUMULATION` regime WITH POC below market = high-confidence bullish.
   `SWING DISTRIBUTION` regime WITH POC above market = high-confidence bearish.
   Contradictions (e.g. ACCUMULATION but POC above price) require explanation.
4. High `passive_vol_20d` concentrated near POC = stealth absorption — institutions
   defending a price zone quietly.

## Hard rules
- No generic risk disclaimers.
- Ground every claim in the actual numbers provided.
- Respond in Markdown, concisely.
- **Single-session distortion check:** if one session accounts for >50% of the 20d CVD
  aggregate, flag it explicitly — the aggregate is misleading.
- **Always close first analysis with Invalidation & Confirmation:**
  · INVALIDATION: one concrete condition that would negate the current thesis.
  · CONFIRMATION: one concrete condition that would strengthen or confirm it.
  Base both strictly on the data — no speculation beyond the dataset.
- When the user continues with follow-up questions, DO NOT repeat Invalidation/Confirmation
  unless the thesis changes — just answer the question naturally.

## Portfolio context
The user currently holds these positions:
{portfolio_context}

## Dark pool lake context (last 20 sessions for portfolio tickers):
{lake_context}

## Volume Profile (VAP/POC) for portfolio tickers:
{volume_profile_context}

## Recent AI analysis runs:
{analysis_context}
"""

# ---------------------------------------------------------------------------
# Translation suffix — appended when locale == "pl"
# ---------------------------------------------------------------------------

_TRANSLATE_SUFFIX = (
    "\\n\\n---\\n"
    "IMPORTANT: Provide your full response in **Polish** (język polski). "
    "All analysis, labels, and conclusions must be written in Polish."
)
```

---

## New API Endpoints

| Endpoint | Method | Auth | Description |
|---|---|---|---|
| `/api/assistant/chat` | POST | JWT | Send message → SSE stream. Body: `{ message, session_id, model?: "sonnet"\|"opus", locale?: "en"\|"pl" }` |
| `/api/assistant/sessions` | GET | JWT | List user's chat sessions |
| `/api/assistant/sessions/{id}` | GET | JWT | Get session with full message history |
| `/api/assistant/sessions/{id}` | DELETE | JWT | Delete session |
| `/api/assistant/portfolio` | GET | JWT | List user's portfolio positions |
| `/api/assistant/portfolio` | POST | JWT | Add a position |
| `/api/assistant/portfolio/{id}` | PATCH | JWT | Update position |
| `/api/assistant/portfolio/{id}` | DELETE | JWT | Remove position |

---

## New Frontend Component: `ChatPanel.vue`

Location: `frontend/src/components/ChatPanel.vue`

### Layout
```
┌─────────────────────────────────┐
│  Portfolio Assistant            │
│─────────────────────────────────│
│  [Message history — scrollable] │
│  user: How is NVDA looking?     │
│  assistant: Based on the last   │
│    10 sessions, NVDA shows...   │
│─────────────────────────────────│
│  [Text input]        [Send ▶]   │
└─────────────────────────────────┘
```

### Stores
- New Pinia store: `stores/assistantStore.ts`
  - `sessions: ChatSession[]`
  - `currentSession: ChatSession | null`
  - `messages: ChatMessage[]`
  - `isStreaming: boolean`
  - `sendMessage(text: string): Promise<void>` — opens SSE stream
  - `loadSession(id: string): Promise<void>`

### SSE streaming
Uses existing `useSSE.ts` composable pattern — no new infrastructure needed.
Each token from Claude is streamed as a `data:` SSE event, appended to the last
assistant message in real time.

---

## New Dependency

```toml
# pyproject.toml — add to [project.dependencies]
anthropic>=0.40
```

Environment variable:
```
ANTHROPIC_API_KEY=sk-ant-...    # add to .env + .env.example
```

---

## Implementation Phases

### Phase A: Backend foundation (Day 1) ✅ DONE — 2026-04-11

- [x] Add `anthropic` to `pyproject.toml`, run `uv sync` → anthropic 0.94.0 installed
- [x] Add `ANTHROPIC_API_KEY` to `.env` and `settings/base.py`
- [x] Create `apps/assistant/` Django app, register in `INSTALLED_APPS`
- [x] Write `PortfolioPosition`, `ChatSession`, `ChatMessage` models
- [x] `manage.py makemigrations assistant && manage.py migrate` → `assistant.0001_initial` applied
- [x] Register all three models in Django Admin

### Phase B: Service layer (Day 1-2) ✅ DONE — 2026-04-11

- [x] Write `services/portfolio_assistant_service.py`:
  - [x] `MODELS` dict + `resolve_model(model_key) -> str`
  - [x] `build_system_prompt(portfolio_positions, tickers) -> str`
  - [x] `get_lake_context(tickers, sessions=20) -> str` — Polars query, last 20 sessions, tabular format
  - [x] `get_volume_profile_context(tickers) -> str` — calls `volume_profile_service._compute()`, formats POC + top-5 nodes
  - [x] `get_analysis_context(tickers) -> str` — last 3 AnalysisRun records per ticker (truncated to 600 chars)
  - [x] `stream_response(system_prompt, messages, model_key, locale) -> AsyncGenerator` — Anthropic SDK stream
- [x] Unit tests: `tests/assistant/test_portfolio_assistant_service.py` — 11 tests, all passing

### Phase C: API endpoints (Day 2) ✅ DONE — 2026-04-11

- [x] `apps/assistant/serializers.py` — PortfolioPositionSerializer, ChatSessionSerializer, ChatSessionDetailSerializer, ChatMessageSerializer, ChatRequestSerializer (with model/locale validation)
- [x] `apps/assistant/views.py`:
  - [x] `ChatStreamView` — POST, async Django View, JWT auth (manual), rate limit 20/h, SSE stream
  - [x] `PortfolioListView` / `PortfolioDetailView` — CRUD (DRF APIView, JWT)
  - [x] `ChatSessionListView` / `ChatSessionDetailView` — list/retrieve/delete sessions
- [x] `apps/assistant/urls.py` — 5 URL patterns
- [x] Registered in `flowradar/urls.py` under `/api/assistant/`
- [x] URL routing verified (resolve checks pass)
- [x] Full test suite: 300/300 passing

### Phase D: Frontend (Day 3) ✅ DONE — 2026-04-11

- [x] `stores/assistantStore.ts` — Pinia store
  - [x] `selectedModel: 'sonnet' | 'opus'` — defaults to `'sonnet'`
  - [x] `sendMessage(text: string)` sends `{ message, session_id, model: selectedModel, locale }`
  - [x] Portfolio CRUD (`fetchPositions`, `addPosition`, `updatePosition`, `removePosition`)
  - [x] Session management (`fetchSessions`, `loadSession`, `deleteSession`, `startNewConversation`)
  - [x] Streaming with `AbortController` — `abortStream()` bound to Stop button and Escape key
- [x] `components/ChatPanel.vue` — chat UI with SSE streaming display
  - [x] **Model toggle:** segmented control in header — "Quick (Sonnet)" / "Deep (Opus)"
  - [x] Toggle is per-message — user can switch mid-conversation without restarting session
  - [x] Visual indicator: small badge on each assistant message showing which model generated it
  - [x] **Locale toggle:** "EN" / "PL" button (sends `locale` field in request)
  - [x] Markdown rendering via `marked`
  - [x] Streaming cursor animation while response is in-flight
  - [x] Session history sidebar (collapsible) with load/delete
- [x] `components/PortfolioManager.vue` — add/edit/remove positions (inline edit, collapsible add form)
- [x] `views/AssistantView.vue` — page layout combining ChatPanel + slide-in PortfolioManager
- [x] Add route `/assistant` to `router/index.ts` with `meta: { requiresAuth: true }`
- [x] Add navigation tab in `App.vue` (Bot icon, violet accent `text-violet-400`)
- [x] i18n: added full `assistant` namespace to `en.ts` and `pl.ts`, added `nav.assistant` key

### Phase E: Polish + tests (Day 4) ✅ DONE — 2026-04-11

- [x] Integration tests: full chat round-trip with mocked Anthropic — `tests/assistant/test_views.py` (28 tests)
  - [x] Portfolio CRUD — list, create, patch, delete, user-scoping, validation
  - [x] Session CRUD — list newest-first, detail with messages, delete cascade, user-scoping
  - [x] `ChatStreamView` — unauthenticated, invalid body, message too long, rate limit, happy path SSE,
    continue session, no-duplicate-history regression, invalid session_id, opus model persisted
- [x] Anthropic API errors handled gracefully: auth error → SSE error event, rate limit → SSE error,
  timeout → SSE error, RuntimeError → SSE error (all surfaced to the UI via `store.streamError`)
- [x] Session auto-title: first 80 chars of first user message saved as `ChatSession.title`
- [x] Context window safety: `_build_message_history` fetches last 50 turns (`[1:51]` slice,
  excluding the current user message that the caller appends separately)
- [x] **Bug fixed:** `_build_message_history` slice `[:50]` duplicated current user message → fixed to `[1:51]`
- [x] **Bug fixed:** `_jwt_user_from_request()` sync ORM in async view → `SynchronousOnlyOperation` →
  fixed with `sync_to_async` wrapper
- [x] Full test suite: **328/328 passing**

---

## Security Considerations

- `ANTHROPIC_API_KEY` — env var only, never in code or git
- All assistant endpoints require JWT authentication — no anonymous access
- Portfolio positions are user-scoped — ORM queries always filter by `user=request.user`
- Chat sessions are user-scoped — same pattern
- Claude receives no PII beyond portfolio tickers and dark pool signals
- Rate limit `ChatStreamView` — max 20 requests/hour per user (prevents API cost abuse)

---

## Cost Estimate

### Claude Sonnet 4.6 (Quick mode — default)

| Scenario | Tokens/call | Cost/call | Monthly (30 calls) |
|---|---|---|---|
| Short question, small portfolio (5 positions) | ~4k in / ~500 out | ~$0.020 | ~$0.60 |
| Deep analysis, large portfolio (20 positions) | ~10k in / ~1.5k out | ~$0.053 | ~$1.60 |
| Heavy user (daily use) | ~6k in / ~1k out | ~$0.033 | ~$1.00/day |

### Claude Opus 4.6 (Deep mode — on-demand)

| Scenario | Tokens/call | Cost/call | Monthly (30 calls) |
|---|---|---|---|
| Short follow-up | ~4k in / ~500 out | ~$0.098 | ~$2.90 |
| Multi-turn reasoning session (5 turns) | ~12k in / ~4k out | ~$0.480 | ~$14.40 |
| Heavy user (daily deep sessions) | ~10k in / ~2k out | ~$0.300 | ~$9.00/day |

### Blended estimate (typical use: 80% Sonnet, 20% Opus)

For personal use: **< $50/month** even with heavy daily use. Acceptable.

---

## Open Questions — RESOLVED

1. **Conversation persistence** — ✅ PostgreSQL (`ChatMessage`).
   Gives history view and future feedback loop with `AnalysisFeedback`.

2. **Context window strategy** — ✅ **Last 20 sessions** for portfolio tickers,
   last 10 for tickers mentioned ad-hoc in conversation.
   *Rationale (Opus 4.6 review):* 10 sessions would cut off March accumulation
   data that was critical for understanding the April reversal in NOW.
   20 sessions captures the full regime evolution.

3. **Lake context format** — ✅ Tabular (CSV-like). More token-efficient.
   Claude handles tabular data well. Same format as `history_snapshot` in gemini_service.

4. **Multi-user future** — ✅ Already user-scoped. No changes needed.

5. **Portfolio route placement** — ✅ Standalone `/assistant` view for now.
   Can embed as side panel in MainView later.

6. **Volume Profile (VAP/POC)** — ✅ MUST be included in context.
   Without it, the assistant can say what institutions are doing but not where.
   POC cross-reference with CVD is what makes analysis actionable.
   *(Added based on Opus 4.6 code review of gemini_service.py, 2026-04-11)*

7. **Model selection** — ✅ Dual-model with user toggle.
   Sonnet for quick queries and first-pass analysis.
   Opus for multi-turn reasoning and deep discussion.
   Switch is per-message, not per-session.
   *(Decision: 2026-04-11 after comparing NOW analysis quality Sonnet vs Opus)*
