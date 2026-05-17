# BaseChatPanel — Shared Chat Component Refactor Plan

**Created:** 2026-05-17
**Status:** Approved — ready to implement

---

## Problem

FlowRadar has three independent chat panel implementations:

| Component | Feature |
|---|---|
| `ChatPanel.vue` | Portfolio Assistant |
| `CryptoChatPanel.vue` | RWA/Tokenization Assistant |
| `EarningsChatPanel.vue` | Earnings Report Discussion |

All three share the same core UI structure — message bubbles, streaming buffer, typing
indicator, auto-scroll, Markdown rendering, textarea + send button — but each was built
independently. As a result, bugs fixed in one panel never propagated to the others.

---

## Existing Bugs (fixed only in `ChatPanel`, absent elsewhere)

| Bug | ChatPanel | CryptoChatPanel | EarningsChatPanel |
|---|---|---|---|
| Stream abort (Stop button / Escape) | ✅ has `AbortController` | ❌ missing | ❌ missing |
| `marked` deprecated call signature | ❌ uses old `marked(c, opts)` | ✅ `marked.parse` | ✅ `marked.parse` |
| `{breaks: true, gfm: true}` options | ✅ has | ❌ missing | ❌ missing |
| Auto-resize textarea on input | ❌ missing | ✅ has | ❌ missing |
| Animated streaming cursor | ✅ on last msg | ❌ no cursor | ❌ no cursor |
| File upload support | ✅ full (paperclip + drag-drop + clipboard) | ✅ paperclip → `store.uploadFile` | ❌ **missing entirely** |

### File upload gap — `EarningsChatPanel` (added 2026-05-17)

`EarningsChatPanel` has no way to attach additional documents to a chat message.
Added in Phase 3, Step 7 below — using the same **base64 inline** approach as the
Portfolio Assistant (no new backend model required):

**Backend changes (Step 7b):**
- `apps/earnings/views.py` — `EarningsChatStreamView`: accept optional `files` list
  (`[{name, media_type, data}]`) in request body; pass to Claude alongside the message
- No new migration needed — files are not persisted, sent inline with each request

**Frontend changes (Step 7 / Phase 3):**
- `earningsStore.ts` — `sendChatMessage` signature extended: `files?: Attachment[]`
- `EarningsChatPanel.vue` wrapper — `Slot input-actions`: paperclip button (base64 encode,
  store in local `pendingAttachments` ref, cleared after send); `Slot input-prefix`:
  attachment chips
- Allowed types: same as Portfolio Assistant (`ALLOWED_ATTACHMENT_TYPES` from `assistantStore`)

---

## Solution

Extract the shared chat core into `BaseChatPanel.vue`. Each existing panel becomes a thin
wrapper that passes data and fills slots for feature-specific UI.

---

## Architecture

### `BaseChatPanel.vue` — shared core

```
┌─────────────────────────────────────────────┐
│  <slot name="toolbar" />                    │  model toggle · locale · market refresh
├─────────────────────────────────────────────┤
│  Message list (prop: messages)              │
│    · user bubble (accentColor-tinted)       │
│    · assistant bubble (markdown rendered)   │
│    · model badge (optional)                 │
│    · thumbs rating (optional, showRating)   │
│    · animated streaming cursor              │
│  Streaming bubble (streamingBuffer != '')   │
│  Typing indicator (isStreaming + no buffer) │
│  Empty state (emptyTitle + emptyHint)       │
│  Error banner                               │
├─────────────────────────────────────────────┤
│  <slot name="below-messages" />             │  extra tickers bar (portfolio assistant)
├─────────────────────────────────────────────┤
│  <slot name="input-prefix" />               │  attachment chips · file error
│  [slot: input-actions] [textarea] [send]    │  paperclip · grow-textarea · stop btn
└─────────────────────────────────────────────┘
```

### Streaming modes

`BaseChatPanel` supports two streaming modes without store changes:

| Mode | When | How |
|---|---|---|
| **Buffer mode** | `streamingBuffer !== ''` | Show a separate live bubble below committed messages |
| **Inline mode** | `streamingBuffer === ''` | Show animated cursor on the last message in the list |

`ChatPanel` uses **inline mode** (the store writes tokens directly into `messages[].content`).
`CryptoChatPanel` and `EarningsChatPanel` use **buffer mode** (`streamingContent` / `chatBuffer`).

---

## `BaseChatMessage` Interface

New file `frontend/src/types/chat.ts` — union of the three store message types:

```ts
export interface BaseChatMessage {
  id?: number | null
  role: 'user' | 'assistant'
  content: string
  modelUsed?: string           // shown as badge on assistant messages
  userRating?: -1 | 1 | null  // if defined, show thumbs rating
}
```

Each wrapper maps its store messages to `BaseChatMessage[]` in a `computed`.

---

## `BaseChatPanel.vue` Props & Emits

```ts
interface Props {
  // Data
  messages: BaseChatMessage[]
  streamingBuffer: string          // '' = inline mode, else = buffer mode
  isStreaming: boolean
  error: string | null

  // Config
  canSend: boolean
  placeholder: string
  accentColor: 'cyan' | 'yellow' | 'violet'  // default: 'cyan'
  showRating?: boolean                         // default: false
  emptyTitle: string
  emptyHint?: string

  // Disabled guard (e.g. earnings: analysis not yet run)
  disabled?: boolean
  disabledMessage?: string
}

interface Emits {
  (e: 'send', text: string): void
  (e: 'abort'): void
  (e: 'rate', messageId: number, rating: -1 | 1): void
}
```

### Accent color mapping

| `accentColor` | User bubble | Send button | Focus ring |
|---|---|---|---|
| `'cyan'` | `bg-accent-cyan/10 border-accent-cyan/15` | `bg-accent-cyan/10 text-accent-cyan` | `focus:border-accent-cyan` |
| `'yellow'` | `bg-yellow-500/10 border-yellow-500/20` | `bg-yellow-500/20 text-yellow-300` | `focus:border-yellow-500/50` |
| `'violet'` | `bg-violet-600/30` | `bg-violet-600 text-white` | `focus:border-violet-400` |

---

## Implementation Plan

### Phase 1 — Foundation (independent of wrappers)

**Step 1: `frontend/src/types/chat.ts`**
- Create `BaseChatMessage` interface

**Step 2: `frontend/src/components/BaseChatPanel.vue`**
- All shared logic: `marked.parse(content, { breaks: true, gfm: true })`, auto-scroll,
  auto-resize textarea (`scrollHeight` on `@input`), Enter/Shift+Enter/Escape keyboard
  handling, Send/Stop button, streaming cursor, typing indicator, error banner,
  empty state, disabled guard

---

### Phase 2 — Add abort to stores (parallel with Phase 1)

**Step 3: `frontend/src/stores/cryptoStore.ts`**
- Add `let _chatAbortController: AbortController | null = null`
- Wire it into `sendMessage` fetch call
- Expose `abortChatStream()` from the store

**Step 4: `frontend/src/stores/earningsStore.ts`**
- Same pattern for `sendChatMessage`
- Expose `abortChatStream()` from the store

---

### Phase 3 — Migrate wrappers (depends on Phase 1 + 2)

**Step 5: `frontend/src/components/ChatPanel.vue`**
- Keep: session sidebar, extra tickers bar, drag-and-drop, clipboard paste, file input,
  rating wiring
- Remove: `renderMarkdown`, auto-scroll watch, textarea resize, send/stop logic
- Map: `store.messages` → `BaseChatMessage[]` (computed)
- Streaming: `streamingBuffer=""` (inline mode — tokens written into messages array)
- Slot `toolbar`: model toggle + locale toggle (EN/PL)
- Slot `below-messages`: extra tickers bar
- Slot `input-actions`: paperclip button
- Slot `input-prefix`: attachment chips + file error
- Props: `showRating=true`, `accentColor="cyan"`
- Emits: `@abort→store.abortStream()`, `@rate→store.rateMessage(id, rating)`

**Step 6: `frontend/src/components/CryptoChatPanel.vue`**
- Keep: single-file upload via `store.uploadFile`, market context refresh button
- Remove: `renderMd`, auto-scroll watch, send/keydown logic
- Map: `store.messages` → `BaseChatMessage[]` (computed)
- Streaming: `streamingBuffer=store.streamingContent` (buffer mode)
- Slot `toolbar`: model toggle + refresh market button with timestamp
- Slot `input-actions`: paperclip button (calls `store.uploadFile`)
- Props: `accentColor="yellow"`
- Emits: `@abort→store.abortChatStream()`

**Step 7: `frontend/src/components/EarningsChatPanel.vue`**
- Keep: `hasAnalysis` guard, clear session button
- Remove: `renderMd`, auto-scroll watch, send/keydown logic
- Map: `store.chatMessages` → `BaseChatMessage[]` (computed)
- Streaming: `streamingBuffer=store.chatBuffer` (buffer mode)
- Slot `toolbar`: clear session button
- Props: `accentColor="violet"`, `disabled=!hasAnalysis`,
  `disabledMessage=t('earnings.chat.noAnalysis')`
- Emits: `@abort→store.abortChatStream()`

---

## Files

| File | Action |
|---|---|
| `frontend/src/types/chat.ts` | **Create** |
| `frontend/src/components/BaseChatPanel.vue` | **Create** |
| `frontend/src/stores/cryptoStore.ts` | Modify — add abort |
| `frontend/src/stores/earningsStore.ts` | Modify — add abort |
| `frontend/src/components/ChatPanel.vue` | Migrate to BaseChatPanel |
| `frontend/src/components/CryptoChatPanel.vue` | Migrate to BaseChatPanel |
| `frontend/src/components/EarningsChatPanel.vue` | Migrate to BaseChatPanel |

---

## Out of Scope

- Store field name unification (`isChatStreaming` stays in Earnings — no store renames)
- New i18n keys — all strings passed as props to `BaseChatPanel`
- Drag-and-drop and clipboard paste remain portfolio-assistant-only (`ChatPanel`)
- Session sidebar stays inside `ChatPanel` (not part of the shared core)
- No new subdirectory — `BaseChatPanel.vue` placed in `components/` alongside peers

---

## Verification Checklist

- [ ] `npx vue-tsc --noEmit` — zero TypeScript errors
- [ ] `/assistant` — chat renders, streaming works, Stop (Escape) aborts, rating visible
- [ ] `/crypto` — chat renders, streaming works, Stop (Escape) aborts, file upload works
- [ ] `/earnings` — guard shown when no analysis; after analysis: chat renders, streaming works
- [ ] Textarea grows on long messages (all three panels)
- [ ] Markdown: lists, bold, inline code render consistently across all three panels
- [ ] Empty state shown when no messages
