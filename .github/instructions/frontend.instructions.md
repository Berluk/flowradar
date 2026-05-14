---
description: "Use when writing or modifying Vue 3 components, TypeScript stores, composables, i18n files, or router configuration. Rules are grouped by domain: (1) TypeScript & Vue quality, (2) Pinia state management, (3) SSE integration, (4) i18n, (5) auth layer. Most critical: no `any`, no hardcoded strings, all SSE errors must be handled."
applyTo: "frontend/**"
---

# FlowRadar — Frontend Instructions

---

> ✅ Auth is fully implemented (Phase 2–3 complete). JWT via localStorage,
> `authStore.ts`, protected routes via `meta: { requiresAuth: true }` navigation guard.

---

## Stack

- **Vue 3** — Composition API (`<script setup>`)
- **TypeScript** — strict mode, no `any`
- **Tailwind CSS** — utility-first, no custom CSS unless unavoidable
- **Pinia** — state management (one store per domain)
- **Vite** — build tool (`npm run dev` / `npm run build`)
- **vue-i18n** — bilingual UI (Polish + English)

---

## Code Quality — Non-Negotiable

### TypeScript

- **No `any`** — use proper types or `unknown` + narrowing
- All `ref()` values must be typed: `ref<string>("")`, `ref<number[]>([])`
- All component `emit` events must be declared:
  ```typescript
  const emit = defineEmits<{
    (e: "upload", file: File): void;
  }>();
  ```
- All component `props` must be typed with `withDefaults` / `defineProps<>()`:
  ```typescript
  const props = withDefaults(
    defineProps<{
      loading: boolean;
      mode: "main" | "legacy" | "beta";
    }>(),
    { loading: false },
  );
  ```

### Vue 3 Composition API

Always use `<script setup>` — no Options API, no `defineComponent`:

```vue
<script setup lang="ts">
import { ref, computed, onMounted } from "vue";
</script>
```

### Tailwind

- Use utility classes directly — no `@apply` in `<style>` blocks
- Dark theme is default — all UI is dark (`bg-gray-900`, `text-gray-100`)
- Consistent spacing: `p-4`, `gap-4`, `space-y-2`

---

## State Management — Pinia

One store per domain. Stores live in `frontend/src/stores/`.

**Pattern:**

```typescript
// stores/analysisStore.ts
import { defineStore } from "pinia";
import { ref } from "vue";

export const useAnalysisStore = defineStore("analysis", () => {
  const isStreaming = ref(false);
  const logs = ref<string[]>([]);

  function reset() {
    isStreaming.value = false;
    logs.value = [];
  }

  return { isStreaming, logs, reset };
});
```

### Store map

| Store                   | Responsibility                                               | Status    |
| ----------------------- | ------------------------------------------------------------ | --------- |
| `analysisStore.ts`      | Main + Legacy analysis state, upload logs, integrity results | ✅ Exists |
| `betaStore.ts`          | Beta analysis state                                          | ✅ Exists |
| `marketQuotesStore.ts`  | Live ticker quotes                                           | ✅ Exists |
| `watchlistStore.ts`     | User watchlist (persisted to localStorage)                   | ✅ Exists |
| `swingStore.ts`         | OI swing scanner state                                       | ✅ Exists |
| `authStore.ts`          | User state, JWT token, `login()`, `logout()`, `fetchMe()`    | ✅ Exists |
| `assistantStore.ts`     | Portfolio assistant state, SSE chat, session + message mgmt  | ✅ Exists |
| `earningsStore.ts`      | Earnings analyzer state                                      | ✅ Exists |
| `marginStore.ts`        | Margin risk calculator state                                 | ✅ Exists |
| `dataReadinessStore.ts` | Global data readiness indicator                              | ✅ Exists |

---

## SSE — Server-Sent Events

All long-running operations (analysis, upload) use SSE. The composable is `useSSE.ts`.

**Event types from backend:**

| Event       | Meaning                                           |
| ----------- | ------------------------------------------------- |
| `log`       | Ingestion/analysis output line — push to terminal |
| `integrity` | Post-ingest integrity check result                |
| `done`      | Operation completed successfully                  |
| `error`     | Operation failed — show error state               |

**Direct SSE pattern (in views, without composable):**

```typescript
const es = new EventSource("/api/analysis/stream?ticker=AAPL");
es.addEventListener("log", (e) => logs.value.push(e.data));
es.addEventListener("done", (e) => {
  isDone.value = true;
  es.close();
});
es.addEventListener("error", (e) => {
  hasError.value = true;
  es.close();
});
// Always handle the SSE 'error' event: set an error state, close the EventSource,
// and surface a user-visible message. Do not leave EventSource open after an error.
// Retry logic is not automatic — the user must re-trigger the action.
```

**Upload pattern (fetch + SSE response reading):**

```typescript
const form = new FormData();
form.append("file", file);
fetch("/api/lake/upload/main", { method: "POST", body: form }).then((res) => {
  const reader = res.body!.getReader();
  // read SSE lines from stream...
});
```

---

## i18n Rules

All user-visible strings must go through `vue-i18n`. **No hardcoded strings in templates.**

```vue
<!-- ✅ CORRECT -->
<p>{{ t('upload.title') }}</p>

<!-- ❌ WRONG -->
<p>Upload CSV</p>
```

**Both language files must always be updated together:**

- `frontend/src/i18n/en.ts` — English
- `frontend/src/i18n/pl.ts` — Polish

**Adding a new key:**

```typescript
// en.ts
export default {
  myFeature: {
    title: "My Feature",
    description: "Does something useful",
  },
};

// pl.ts
export default {
  myFeature: {
    title: "Moja funkcja",
    description: "Robi coś użytecznego",
  },
};
```

---

## Component Patterns

### Props + emits

```vue
<script setup lang="ts">
const props = defineProps<{ loading: boolean }>();
const emit = defineEmits<{ (e: "submit", value: string): void }>();
</script>
```

### Async data loading

```vue
<script setup lang="ts">
import { ref, onMounted } from "vue";

const data = ref<MyType | null>(null);
const error = ref<string | null>(null);

onMounted(async () => {
  try {
    const res = await fetch("/api/something");
    data.value = await res.json();
  } catch (e) {
    error.value = String(e);
  }
});
</script>
```

### Computed from store

```vue
<script setup lang="ts">
import { computed } from "vue";
import { useAnalysisStore } from "@/stores/analysisStore";

const store = useAnalysisStore();
const hasData = computed(() => store.logs.length > 0);
</script>
```

---

## Frontend File Map

### ✅ Existing files

| File                               | Responsibility                                        |
| ---------------------------------- | ----------------------------------------------------- |
| `views/MainView.vue`               | Main tab — upload + analysis (main lake)              |
| `views/LegacyView.vue`             | Legacy tab — upload + analysis (legacy lake)          |
| `views/BetaView.vue`               | Beta tab — upload + beta analysis                     |
| `views/HistoryView.vue`            | Analysis run history                                  |
| `views/SwingView.vue`              | OI swing scanner                                      |
| `views/GuideView.vue`              | User guide / documentation                            |
| `views/LoginView.vue`              | Email + password login form                           |
| `views/RegisterView.vue`           | Registration form                                     |
| `views/AssistantView.vue`          | AI portfolio assistant (ChatPanel + PortfolioManager) |
| `views/MarginView.vue`             | Margin risk calculator                                |
| `views/EarningsView.vue`           | Earnings analyzer                                     |
| `views/ChatHistoryView.vue`        | Assistant chat session history                        |
| `components/CsvUpload.vue`         | File drop zone + upload button — emits `upload` event |
| `components/LiveTerminal.vue`      | Scrolling terminal — displays SSE log lines           |
| `components/IntegrityPanel.vue`    | Post-upload integrity check results display           |
| `components/AiPanel.vue`           | Claude AI narrative display                           |
| `components/AnalysisForm.vue`      | Ticker input + trigger                                |
| `components/ChartDisplay.vue`      | Analysis chart image display                          |
| `components/LakeStatus.vue`        | Session count badges for all 3 lakes                  |
| `components/WatchlistPanel.vue`    | User watchlist management                             |
| `components/MarketStatus.vue`      | Live market open/close indicator                      |
| `components/ChatPanel.vue`         | SSE-based chat UI for portfolio assistant             |
| `components/PortfolioManager.vue`  | Portfolio positions CRUD                              |
| `components/EarningsChatPanel.vue` | Earnings analyzer AI chat                             |
| `composables/useSSE.ts`            | SSE connection lifecycle composable                   |
| `composables/useMoodColor.ts`      | CVD signal → color mapping                            |
| `i18n/en.ts`                       | English strings                                       |
| `i18n/pl.ts`                       | Polish strings                                        |
| `router/index.ts`                  | Vue Router — all routes                               |
| `data/tickers.ts`                  | Static ticker list                                    |

---

## Dev Commands

```bash
# Dev server (hot reload)
cd frontend && npm run dev

# Production build
cd frontend && npm run build 2>&1 | tail -20

# Type check
cd frontend && npx vue-tsc --noEmit 2>&1 | tail -20
```
