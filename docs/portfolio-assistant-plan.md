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

**Model:** Claude Sonnet 4.6 via Anthropic API (`anthropic` Python SDK)

**Why Sonnet 4.6 (not Gemini):**
Gemini is already used for dark pool and OI analysis. For a conversational portfolio
assistant — multi-turn dialogue, portfolio context tracking, risk reasoning —
Claude Sonnet 4.6 outperforms at a fraction of Opus cost. Full rationale: session decision 2026-04-09.

---

## Architecture

### Pattern: RAG-lite (no vector DB)

Before every Claude API call, the backend assembles a context block from live data:
1. User's portfolio positions (from PostgreSQL)
2. Dark pool lake rows for those tickers (Polars query on Parquet lake)
3. Latest `AnalysisRun` records for those tickers (PostgreSQL query)
4. Conversation history for the current session (in-memory or DB)

This context is injected into the system prompt. No embedding, no Pinecone, no FAISS needed.
The data volume per call is small enough for direct injection (~2-5k tokens of context).

### Request flow

```
Vue ChatPanel
  │
  │  POST /api/assistant/chat  { message, session_id }
  ▼
apps/assistant/views.py
  │
  ├── PortfolioPosition.objects.filter(user=request.user)   → current positions
  ├── lake_context_service.get_ticker_summary(tickers)       → Polars query on lake
  ├── AnalysisRun.objects.filter(ticker__in=tickers)[:5]    → recent analysis runs
  ├── ChatSession.messages (last N turns)                    → conversation history
  │
  ├── Build system prompt with all context
  │
  ├── anthropic_client.messages.stream(...)
  │   model="claude-sonnet-4-5"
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

SYSTEM_PROMPT_TEMPLATE = """
You are an expert investment analyst assistant for a dark pool flow tracking platform.
You have access to the user's current portfolio positions and real-time dark pool
institutional flow data. Your role is to help the user make informed portfolio
management decisions based on CVD signals, institutional accumulation/distribution
patterns, and market structure analysis.

Always:
- Be specific — reference actual CVD numbers, tiers, and dates from the data
- Flag distribution signals clearly — never downplay risk
- Include stop-loss or invalidation levels when discussing entries/holds
- Distinguish between dark pool signal strength and price action

Current portfolio context:
{portfolio_context}

Dark pool lake context (last 10 sessions):
{lake_context}

Recent AI analysis runs:
{analysis_context}
"""
```

---

## New API Endpoints

| Endpoint | Method | Auth | Description |
|---|---|---|---|
| `/api/assistant/chat` | POST | JWT | Send message → SSE stream of assistant response |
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

### Phase A: Backend foundation (Day 1)

- [ ] Add `anthropic` to `pyproject.toml`, run `uv sync`
- [ ] Add `ANTHROPIC_API_KEY` to `.env` and `settings/base.py`
- [ ] Create `apps/assistant/` Django app, register in `INSTALLED_APPS`
- [ ] Write `PortfolioPosition`, `ChatSession`, `ChatMessage` models
- [ ] `manage.py makemigrations assistant && manage.py migrate`
- [ ] Register all three models in Django Admin

### Phase B: Service layer (Day 1-2)

- [ ] Write `services/portfolio_assistant_service.py`:
  - [ ] `build_system_prompt(user, session_id) -> str` — assembles context from DB + lake
  - [ ] `get_lake_context(tickers: list[str]) -> str` — Polars query, last 10 sessions, key CVD columns
  - [ ] `stream_response(system_prompt, messages) -> AsyncGenerator` — wraps Anthropic SDK stream
- [ ] Unit test: `tests/assistant/test_portfolio_assistant_service.py` — mock Anthropic client

### Phase C: API endpoints (Day 2)

- [ ] `ChatStreamView` — POST, JWT-protected, SSE response
- [ ] `PortfolioViewSet` — CRUD for `PortfolioPosition`
- [ ] `ChatSessionViewSet` — list/retrieve/delete sessions
- [ ] Wire URLs: `apps/assistant/urls.py` + `flowradar/urls.py`
- [ ] Manual test: curl → confirm SSE stream works

### Phase D: Frontend (Day 3)

- [ ] `stores/assistantStore.ts` — Pinia store
- [ ] `components/ChatPanel.vue` — chat UI with SSE streaming display
- [ ] `components/PortfolioManager.vue` — add/edit/remove positions
- [ ] Add route `/assistant` to `router/index.ts` with `meta: { requiresAuth: true }`
- [ ] Add navigation link in main layout
- [ ] i18n: add strings to `en.ts` and `pl.ts`

### Phase E: Polish + tests (Day 4)

- [ ] Integration test: full chat round-trip with mocked Anthropic response
- [ ] Handle Anthropic API errors gracefully (rate limit, timeout, API key invalid)
- [ ] Session auto-title: extract ticker name from first message for session title
- [ ] Context window safety: if conversation > 50 messages, summarize older turns

---

## Security Considerations

- `ANTHROPIC_API_KEY` — env var only, never in code or git
- All assistant endpoints require JWT authentication — no anonymous access
- Portfolio positions are user-scoped — ORM queries always filter by `user=request.user`
- Chat sessions are user-scoped — same pattern
- Claude receives no PII beyond portfolio tickers and dark pool signals
- Rate limit `ChatStreamView` — max 20 requests/hour per user (prevents API cost abuse)

---

## Cost Estimate (Claude Sonnet 4.6)

| Scenario | Tokens/call | Cost/call | Monthly (30 calls) |
|---|---|---|---|
| Short question, small portfolio (5 positions) | ~3k in / ~500 out | ~$0.017 | ~$0.50 |
| Deep analysis, large portfolio (20 positions) | ~8k in / ~1.5k out | ~$0.046 | ~$1.40 |
| Heavy user (daily use) | ~5k in / ~1k out | ~$0.030 | ~$0.90/day |

For personal use: **< $30/month** even with heavy daily use. Negligible.

---

## Open Questions

1. **Conversation persistence** — store in PostgreSQL (`ChatMessage`) or in-memory per session?
   Recommend PostgreSQL — gives history view and future feedback loop with `AnalysisFeedback`.

2. **Context window strategy** — how many lake sessions to include? Recommend last 10 trading
   sessions for owned tickers, last 5 for all others mentioned in conversation.

3. **Lake context format** — tabular (CSV-like) or narrative? Tabular is more token-efficient.
   Claude handles tabular data well.

4. **Multi-user future** — portfolio is currently user-scoped. If app ever gets subscribers,
   each user has isolated positions and chat history. Model already supports this.

5. **Portfolio route placement** — standalone `/assistant` view or panel docked to existing views?
   Recommend standalone route for now, can embed later.
