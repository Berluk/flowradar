# EarningsHistoryView — Implementation Plan

**Created:** 2026-05-17
**Status:** Approved — ready to implement

---

## TL;DR

Add `EarningsHistoryView.vue` — a full-page browser for past earnings analyses.
All data already exists in the DB and is returned by `GET /api/earnings/reports/`
(with nested `analysis`). **Zero new backend endpoints.** Implementation pattern:
`ChatHistoryView.vue`. Access via a button inside `EarningsView` (same pattern as
AssistantView → /chat-history).

---

## Phases

### Phase 1 — Store & Router (independent)

**Step 1: `frontend/src/stores/earningsStore.ts`**
- Add action `openReportInAnalyzer(report: EarningsReport)`:
  - Sets `selectedReport.value = report`
  - Clears `streamBuffer`, `chatBuffer`, `currentSession`, `chatMessages`, `error`
  - Does NOT navigate (navigation is done in the view — same pattern as `store.loadSession`
    in assistantStore)
- Existing `selectReport()` does something similar — check whether to unify or just add
  the new action alongside it

**Step 2: `frontend/src/router/index.ts`**
- Add lazy-loaded route:
  ```ts
  { path: '/earnings-history', component: () => import('../views/EarningsHistoryView.vue'), meta: { requiresAuth: true } }
  ```

---

### Phase 2 — i18n (independent, parallel with Phase 1)

**Step 3: `frontend/src/i18n/en.ts`**
- Add a new `history:` section under `earnings:`:
  ```ts
  history: {
    title: 'Analysis History',
    subtitle: 'Browse past earnings analyses',
    backToEarnings: 'Back to Earnings',
    searchPlaceholder: 'Search by ticker or company...',
    filterAll: 'All',
    empty: 'No completed analyses yet.',
    emptyFiltered: 'No analyses match your filters.',
    openAnalysis: 'Open Full Analysis',
    previewMore: 'Show more',
    previewLess: 'Show less',
    today: 'Today',
    yesterday: 'Yesterday',
  }
  ```

**Step 4: `frontend/src/i18n/pl.ts`**
- Same in Polish:
  ```ts
  history: {
    title: 'Historia Analiz',
    subtitle: 'Przeglądaj wcześniejsze analizy wyników',
    backToEarnings: 'Wróć do Earnings',
    searchPlaceholder: 'Szukaj po tickerze lub nazwie firmy...',
    filterAll: 'Wszystkie',
    empty: 'Brak ukończonych analiz.',
    emptyFiltered: 'Brak wyników dla podanych filtrów.',
    openAnalysis: 'Otwórz Pełną Analizę',
    previewMore: 'Pokaż więcej',
    previewLess: 'Zwiń',
    today: 'Dzisiaj',
    yesterday: 'Wczoraj',
  }
  ```

---

### Phase 3 — EarningsHistoryView (depends on Phase 1 + 2)

**Step 5: `frontend/src/views/EarningsHistoryView.vue`**

Pattern: `ChatHistoryView.vue` (date grouping, expand/collapse cards, back button).

**Layout:**
```
┌─────────────────────────────────────────────────┐
│ ← Back to Earnings    Analysis History          │  (header)
├─────────────────────────────────────────────────┤
│ [🔍 Search by ticker or company...]             │  (search input)
│ Verdict: [All] [Bullish] [Bearish] [Neutral]    │  (sentiment filter chips)
├─────────────────────────────────────────────────┤
│ Today                                           │  (date group label)
│   ── Quarterly ─────────────────────────────    │  (report_type sub-group)
│ ┌───────────────────────────────────────────┐   │
│ │ AAPL  Apple Inc.  Q1-2026   ● Bullish     │   │  (collapsed card)
│ │                              12:34        │   │
│ └───────────────────────────────────────────┘   │
│   ── Annual ────────────────────────────────    │  (report_type sub-group)
│ ┌─── [expanded] ────────────────────────────┐   │
│ │ MSFT  Microsoft  FY-2025    ● Bullish  ↑  │   │
│ │ ─────────────────────────────────────     │   │
│ │ Revenue: $68B ✅  EPS: $3.46 ✅           │   │
│ │ Gross Margin: 70.1%  FCF: $21B            │   │
│ │ Guidance: ↑ raised                        │   │
│ │                                           │   │
│ │ Microsoft delivered exceptional FY...     │   │
│ │ [Show more]                               │   │
│ │                           [Open Analysis] │   │
│ └───────────────────────────────────────────┘   │
└─────────────────────────────────────────────────┘
```

**Two-level grouping:**
- Level 1: Date (Today / Yesterday / locale-formatted date) — same as ChatHistoryView
- Level 2 (within each date): sub-groups by `report_type` — Quarterly → Annual → Other
  - Sub-header: `── Quarterly ─────────` (gray separator with label)
  - Only rendered when reports of that type actually exist on that date
  - Sub-header hidden when only one report_type is present within a date group

> **Note:** `Type: [All] [Quarterly] [Annual] [Other]` filter chips removed — replaced
> by the visual sub-group separators in the list. Keeps the filter bar minimal.

**Script logic:**
- `onMounted` → `store.fetchReports()` (only if `store.reports` is empty)
- `completedReports` computed: `store.reports.filter(r => r.status === 'done')`
- `searchQuery` ref, `filterSentiment` ref (`'all' | 'bullish' | 'bearish' | 'neutral' | 'unknown'`)
- `filteredReports` computed: filter by `ticker.toUpperCase().includes(q)` or
  `company_name.toLowerCase().includes(q)`; then by sentiment
- Date + report_type grouping computed:
  ```ts
  interface ReportTypeGroup { label: string; reports: EarningsReport[] }
  interface DateGroup { label: string; typeGroups: ReportTypeGroup[] }
  ```
  Type order: Quarterly → Annual → Other.
- `expandedIds` ref `Set<number>`
- `previewExpanded` ref `Set<number>` — tracks "Show more" state per card
- `toggleCard(id)` — expand/collapse card
- `togglePreview(id)` — expand/collapse ai_summary text
- `openAnalysis(report)`:
  ```ts
  store.openReportInAnalyzer(report)
  router.push('/earnings')
  ```

**Helper functions:**
- `sentimentColor(s)` — bullish→`text-green-400`, bearish→`text-red-400`,
  neutral→`text-gray-400`, unknown→`text-gray-500`
- `beatMissIcon(bm)` — beat→`'✅'`, miss→`'❌'`, inline→`'➡️'`, unknown→`'—'`
- `summaryPreview(text, expanded)` — returns full text when expanded, else
  `text.slice(0, 600) + (text.length > 600 ? '…' : '')`
- `reportTypeLabel(type)` — `'quarterly'→'Quarterly'`, `'annual'→'Annual'`,
  `'other'→'Other'`

**Key metrics displayed (from `analysis.key_metrics`):**
- Revenue: value + beat/miss icon
- EPS: value + beat/miss icon
- Gross Margin: value (no beat/miss)
- Free Cash Flow: value (no beat/miss)
- Guidance: direction string

---

### Phase 4 — Navigation (depends on Phase 3)

**Step 6: `frontend/src/views/EarningsView.vue`**
- Add a small "History" ghost button in the left panel header (above or alongside
  the report list title)
- Icon: `History` or `ClockCounterClockwise` from lucide-vue-next
- `@click="router.push('/earnings-history')"`
- Pattern: identical to the "Chat History" button in `AssistantView.vue` (line 39)
- No new nav tab — the main nav is already crowded (9 entries)

---

## Files

| File | Action |
|---|---|
| `frontend/src/views/EarningsHistoryView.vue` | **Create** |
| `frontend/src/stores/earningsStore.ts` | Add `openReportInAnalyzer()` |
| `frontend/src/router/index.ts` | Add `/earnings-history` route |
| `frontend/src/views/EarningsView.vue` | Add "History" button |
| `frontend/src/i18n/en.ts` | Add `earnings.history.*` keys |
| `frontend/src/i18n/pl.ts` | Add `earnings.history.*` keys |

---

## Verification Checklist

- [ ] `npx vue-tsc --noEmit` — zero TypeScript errors
- [ ] `/earnings` — "History" button visible in left panel; click navigates to `/earnings-history`
- [ ] `/earnings-history` — shows only reports with `status === 'done'`, grouped by date
- [ ] Date groups contain Quarterly / Annual / Other sub-group separators where applicable
- [ ] Search by ticker and company name filters the list
- [ ] Sentiment chips filter the list
- [ ] Clicking a card expands it: key metrics row + ai_summary preview visible
- [ ] "Show more" / "Show less" toggles full summary text
- [ ] "Open Full Analysis" → navigates to `/earnings` with the selected report loaded in the right panel
- [ ] Empty state shown when no completed analyses exist
- [ ] Empty state shown when no results match current filters
- [ ] `← Back to Earnings` navigates to `/earnings`

---

## Decisions

- **No new backend endpoints** — `GET /api/earnings/reports/` already returns full data
  including `analysis.ai_summary`, `key_metrics`, and `sentiment`
- **No new nav tab** — accessed via button inside `EarningsView` (same pattern as
  AssistantView → /chat-history); main nav already has 9 entries
- **Only `status === 'done'` reports shown** — pending/processing/error reports have no
  `ai_summary` so they make no sense in a history browser
- **Out of scope:** side-by-side comparison, CSV export, user notes, persistent chat
  history browsing (revisiting old chat is done by returning to the report in EarningsView)
