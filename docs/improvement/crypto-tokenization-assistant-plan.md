# Crypto Tokenization Assistant — Implementation Plan

> **Status:** Approved — ready to implement
> **Created:** 2026-05-17
> **Scope:** `services/`, `apps/crypto/`, `frontend/src/`

---

## What We're Building

An AI-powered assistant for analysing the **tokenization of real-world assets (RWA)** megatrend.
The assistant helps with strategic positioning — understanding where institutional capital is flowing,
which regulatory changes are unlocking new markets, and which infrastructure layers capture long-term value.

**This is NOT a trading tool.** No price targets, no buy/sell signals, no short-term technical analysis.

---

## Architecture Decision

| Question | Decision | Rationale |
|---|---|---|
| Pattern | **Portfolio Assistant** (persistent chat + context injection) | Ongoing thematic conversation, not one-time document analysis |
| Default model | **Claude Sonnet 4.6** | Cost-efficient for multi-turn thematic chat; context is rebuilt per turn |
| Opus opt-in | Yes — per-request toggle in UI | Reserve for deep-dive sessions when warranted |
| File upload | **Optional** — PDF, TXT, DOCX | User can paste text OR upload documents (articles, whitepapers, regulatory filings) |
| External data | CoinGecko + DefiLlama + Alternative.me | All free-tier, no API keys required |
| HTTP client | `httpx.AsyncClient` | Async-compatible; already in project via Anthropic SDK |

---

## Phase 1 — Backend: Data Service

**File:** `services/crypto_data_service.py` (new)

### 1.1 `fetch_rwa_market_context() -> dict`

Async function — 3 concurrent HTTP requests:

| Source | Endpoint | Data |
|---|---|---|
| **CoinGecko** | `/coins/markets` | Prices for: LINK, ONDO, MKR, MANTRA, RIO (Realio), CFG (Centrifuge), MPL (Maple), IOTA |
| **DefiLlama** | `/protocols` filtered by `category=RWA` | TVL per protocol: Ondo Finance, Superstate, Franklin OnChain, Securitize/BUIDL |
| **Alternative.me** | `/fng` | Fear & Greed Index (value + label) |

No API keys required for any of the above.

### 1.2 `build_market_context_block(context: dict) -> str`

Formats fetched data into a structured string block for system prompt injection.
Pattern identical to `_build_lake_context_block()` in `portfolio_assistant_service.py`.

---

## Phase 2 — Backend: AI Service

**File:** `services/crypto_assistant_service.py` (new)

### 2.1 Model routing

```python
MODELS: dict[str, str] = {
    "sonnet": "claude-sonnet-4-6",
    "opus": "claude-opus-4-6",
}
DEFAULT_MODEL = "sonnet"
```

### 2.2 System prompt

`_SYSTEM_PROMPT_TEMPLATE` — RWA-specialised, injected with `{market_context_block}` and `{today}`.

Key elements:
- **Domain knowledge:** Infrastructure layer (Chainlink CCIP, LayerZero, ERC-3643 standard),
  RWA protocols (Ondo Finance, Centrifuge, Maple Finance, MANTRA, Securitize),
  institutional players (BlackRock BUIDL, Franklin OnChain, JPMorgan Onyx, Fidelity)
- **Regulatory landscape:** MiCA (EU), SEC SAB 121/122, Basel endgame, IOSCO tokenisation framework
- **Framing lens:** "Where is institutional capital flowing? Which regulatory changes unlock new markets?
  Which infrastructure layer captures long-term value?"
- **Hard constraint in prompt:** Do not provide day-trading advice, short-term price targets,
  or technical analysis signals

### 2.3 `stream_crypto_chat()`

```python
async def stream_crypto_chat(
    user_message: str,
    message_history: list[dict],
    market_context_block: str,
    model: str = DEFAULT_MODEL,
    locale: str = "en",
) -> AsyncGenerator[str, None]:
```

SSE streaming — pattern identical to `stream_response()` in `portfolio_assistant_service.py`.
Context rebuilt every turn (eliminates thread-drift issue for Sonnet).
Polish locale support via `_TRANSLATE_SUFFIX` (same pattern as `earnings_analysis_service.py`).

---

## Phase 3 — Django App

**Directory:** `apps/crypto/` (new)

### 3.1 Models (`models.py`)

**`CryptoSession`**
```python
user             ForeignKey(AUTH_USER_MODEL)
title            CharField(max_length=255)   # auto-generated from first message
market_snapshot  JSONField(default=dict)     # market context at session creation
created_at       DateTimeField(auto_now_add=True)
updated_at       DateTimeField(auto_now=True)
```

**`CryptoSessionFile`** (optional upload — one row per file)
```python
session      ForeignKey(CryptoSession, related_name="files")
file_name    CharField(max_length=255)
file_path    CharField(max_length=512)
file_format  CharField(max_length=4)   # pdf | txt | docx | md
file_size_kb IntegerField
uploaded_at  DateTimeField(auto_now_add=True)
```

Extracted text is stored in `CryptoMessage` as a user turn prefixed with
`=== DOCUMENT: filename ===` — same convention as `earnings_parser_service.py`.
No dedicated `raw_text` field on the session — documents flow into the message
history naturally, keeping the context window consistent.

**`CryptoMessage`**
```python
session     ForeignKey(CryptoSession)
role        CharField  # "user" | "assistant"
content     TextField
model_used  CharField(max_length=30, blank=True)  # e.g. "claude-sonnet-4-6"
created_at  DateTimeField(auto_now_add=True)
```

No migration dependencies on other apps — clean standalone schema.

### 3.2 Serializers (`serializers.py`)

- `CryptoSessionSerializer` — id, title, market_snapshot, created_at, updated_at
- `CryptoMessageSerializer` — id, role, content, model_used, created_at
- `CryptoSessionDetailSerializer` — session + nested messages
- `CryptoChatRequestSerializer` — fields: `message` (str), `model` (str, default="sonnet")

### 3.3 Views (`views.py`)

All views are async Django `View` subclasses. JWT auth via `sync_to_async(_jwt_user_from_request)`.

| View | Method | URL | Description |
|---|---|---|---|
| `CryptoMarketContextView` | GET | `/api/crypto/market-context/` | Calls `fetch_rwa_market_context()` + `fetch_rwa_news()`, returns JSON |
| `CryptoSessionListCreateView` | GET, POST | `/api/crypto/sessions/` | List sessions / create new session |
| `CryptoSessionDetailView` | GET, DELETE | `/api/crypto/sessions/<pk>/` | Session detail / delete |
| `CryptoChatView` | POST | `/api/crypto/sessions/<pk>/chat/` | SSE stream — saves user msg, streams Claude reply, persists assistant msg |
| `CryptoFileUploadView` | POST | `/api/crypto/sessions/<pk>/upload/` | Accepts PDF/TXT/DOCX, extracts text via `earnings_parser_service.extract_text()`, saves file record, injects extracted text as user message into session |

`CryptoChatView` pattern mirrors `EarningsChatCreateView`:
1. JWT auth → fetch session → build message history
2. Fetch latest market context block (from DB snapshot or live fetch)
3. Stream via `crypto_assistant_service.stream_crypto_chat()`
4. Persist both user and assistant messages with `model_used` field

### 3.4 Registration

**`flowradar/urls.py`** — add:
```python
path("api/crypto/", include("apps.crypto.urls")),
```

**`flowradar/settings/base.py`** — add `"apps.crypto"` to `INSTALLED_APPS`.

```bash
python manage.py makemigrations crypto
python manage.py migrate
```

---

## Phase 4 — Frontend

### 4.1 Store (`frontend/src/stores/cryptoStore.ts`)

Pattern: `earningsStore.ts`. State:

```typescript
sessions: CryptoSession[]
activeSession: CryptoSession | null
messages: CryptoMessage[]
isStreaming: boolean
streamingContent: string
marketContext: CryptoMarketContext | null
selectedModel: 'sonnet' | 'opus'
```

Actions: `fetchSessions()`, `createSession()`, `sendMessage()` (SSE via `useSSE`),
`fetchMarketContext()`, `deleteSession()`, `selectSession()`

### 4.2 Component (`frontend/src/components/CryptoChatPanel.vue`)

Pattern: `EarningsChatPanel.vue`.

- Message history with Markdown rendering
- Input textarea + Send button
- **"Refresh market data"** button → calls `fetchMarketContext()`,
  displays a status line: "Market context updated at HH:MM"
- **File upload button** (paperclip icon) — accepts PDF, TXT, DOCX, MD;
  uploads to `POST /api/crypto/sessions/<pk>/upload/`;
  extracted text appears as a user message in the conversation immediately
- **Model toggle** (Sonnet / Opus) — visible dropdown so user consciously chooses cost

### 4.3 View (`frontend/src/views/CryptoView.vue`)

Two-panel layout (pattern: `EarningsView.vue`):
- **Left panel (1/3):** Session list + "New Session" button
- **Right panel (2/3):** `CryptoChatPanel`

### 4.4 Router (`frontend/src/router/index.ts`)

```typescript
{
  path: '/crypto',
  name: 'crypto',
  component: () => import('../views/CryptoView.vue'),
  meta: { requiresAuth: true },
},
```

### 4.5 Navigation (`frontend/src/App.vue`)

Add to `tabs` array:
```typescript
{ name: "crypto", labelKey: "nav.crypto", path: "/crypto", icon: Bitcoin, accent: "text-yellow-400" },
```

### 4.6 i18n (`en.ts` + `pl.ts`)

New keys:

| Key | EN | PL |
|---|---|---|
| `nav.crypto` | Tokenization | Tokenizacja |
| `crypto.newSession` | New session | Nowa sesja |
| `crypto.placeholder` | Ask about RWA, regulation, institutional flows... | Zapytaj o RWA, regulacje, przepływy kapitału... |
| `crypto.refreshMarket` | Refresh market data | Odśwież dane rynkowe |
| `crypto.modelToggle` | Model | Model |
| `crypto.sessionList` | Sessions | Sesje |
| `crypto.contextUpdated` | Market context updated at {time} | Kontekst rynkowy zaktualizowany o {time} |
| `crypto.uploadFile` | Upload document | Wgraj dokument |
| `crypto.uploadedAs` | Uploaded as context: {filename} | Wgrano jako kontekst: {filename} |
| `crypto.emptyState` | Start a new session to analyse the tokenization megatrend | Rozpocznij nową sesję, aby analizować megatrend tokenizacji |

---

## Files Changed

| File | Change |
|---|---|
| `services/crypto_data_service.py` | **New** — CoinGecko, DefiLlama, F&G fetchers |
| `services/crypto_assistant_service.py` | **New** — Sonnet default, Opus opt-in, RWA system prompt, SSE stream |
| `apps/crypto/__init__.py` | **New** |
| `apps/crypto/apps.py` | **New** |
| `apps/crypto/models.py` | **New** — CryptoSession, CryptoSessionFile, CryptoMessage |
| `apps/crypto/serializers.py` | **New** |
| `apps/crypto/views.py` | **New** — 5 async views (incl. file upload) |
| `apps/crypto/urls.py` | **New** |
| `apps/crypto/admin.py` | **New** |
| `apps/crypto/migrations/__init__.py` | **New** |
| `flowradar/urls.py` | Add `api/crypto/` prefix |
| `flowradar/settings/base.py` | Add `"apps.crypto"` to INSTALLED_APPS |
| `frontend/src/stores/cryptoStore.ts` | **New** |
| `frontend/src/views/CryptoView.vue` | **New** |
| `frontend/src/components/CryptoChatPanel.vue` | **New** |
| `frontend/src/router/index.ts` | Add `/crypto` route |
| `frontend/src/App.vue` | Add crypto tab |
| `frontend/src/i18n/en.ts` | Add `nav.crypto` + `crypto.*` keys |
| `frontend/src/i18n/pl.ts` | Add `nav.crypto` + `crypto.*` keys |

---

## Out of Scope (intentional)

| Item | Reason |
|---|---|
| Earnings-style one-shot analysis | Crypto assistant is chat-first; documents flow into conversation as context, not as a separate analysis step |
| On-chain data (Glassnode, Nansen) | Expensive; Phase 2 if needed |
| Push notifications / price alerts | Separate initiative |
| Billing gating / subscription tiers | Phase 4 billing not yet active |
| Day trading signals, TA indicators | Explicitly out of scope by design |

---

## Verification Checklist

- [ ] `python manage.py makemigrations crypto && python manage.py migrate` — no errors
- [ ] `GET /api/crypto/market-context/` — returns JSON with RWA token prices, DefiLlama TVL, F&G Index, news items
- [ ] Create session → send message → Sonnet streams response to UI
- [ ] Switch model to Opus → send message → `CryptoMessage.model_used = "claude-opus-4-6"` in DB
- [ ] Session history persists across page refresh
- [ ] Assistant does NOT provide price targets or buy/sell signals
- [ ] Polish locale: response in Polish when `locale=pl`
- [ ] "Refresh market data" button updates context and shows timestamp
- [ ] `pytest tests/crypto/` — unit tests for `crypto_data_service.py` (mock httpx) + `crypto_assistant_service.py`
