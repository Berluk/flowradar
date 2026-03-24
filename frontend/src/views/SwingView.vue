<script setup lang="ts">
/**
 * SwingView.vue — OI Anomaly Swing Trading scanner view.
 *
 * Layout:
 *   1. Header  — title + scan date badge
 *   2. Uploader — inline drop zone → POST /api/v1/swing/scan (JSON)
 *   3. Summary bar — total / convergent / divergent / bullish / bearish counts
 *   4. Batch AI panel — manual trigger → POST /api/v1/swing/analyze/batch (SSE)
 *   5. Setups table — qualified setups with CONVERGENT / DIVERGENT badges
 *   6. Drawer — slide-over for single-setup deep-dive SSE stream
 *
 * SSE streams (batch + ticker) each have an independent AbortController.
 * A new scan always aborts any in-flight batch stream.
 * Closing the drawer aborts the ticker stream.
 * Both stream buttons are disabled while their stream is running — no loops possible.
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { marked } from 'marked'
import {
  AlertCircle,
  Bot,
  ChevronRight,
  FileText,
  Loader2,
  Search,
  TrendingUp,
  Upload,
  X,
} from 'lucide-vue-next'
import { useSwingStore, type SwingSetup } from '../stores/swingStore'
import { useDataReadinessStore } from '../stores/dataReadinessStore'

const { t, locale } = useI18n()
const store = useSwingStore()
const readinessStore = useDataReadinessStore()

// ── Uploader state ────────────────────────────────────────────────────────────
const dragOver = ref(false)
const selectedFile = ref<File | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)

function onDrop(e: DragEvent) {
  dragOver.value = false
  const f = e.dataTransfer?.files[0]
  if (f?.name.endsWith('.csv')) selectedFile.value = f
}

function onFileChange(e: Event) {
  const f = (e.target as HTMLInputElement).files?.[0]
  if (f) selectedFile.value = f
}

function clearFile() {
  selectedFile.value = null
  if (fileInputRef.value) fileInputRef.value.value = ''
}

// ── AbortControllers — one per stream ─────────────────────────────────────────
let batchAbort: AbortController | null = null
let tickerAbort: AbortController | null = null
let searchAbort: AbortController | null = null

onBeforeUnmount(() => {
  batchAbort?.abort()
  tickerAbort?.abort()
  searchAbort?.abort()
})

// ── Generic POST-SSE helper ───────────────────────────────────────────────────
/**
 * Streams a POST SSE endpoint using fetch + ReadableStream.
 * Parses SSE lines: event: / data: / blank-line protocol.
 * Calls onChunk for every 'chunk' event, onDone for 'done', onError for 'error'.
 * Aborts cleanly when signal fires — no lingering requests.
 */
async function postSSE(
  url: string,
  body: unknown,
  signal: AbortSignal,
  onChunk: (text: string) => void,
  onDone: () => void,
  onError: (msg: string) => void,
): Promise<void> {
  let response: Response
  try {
    response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    })
  } catch (err: unknown) {
    if ((err as Error)?.name === 'AbortError') return
    onError(err instanceof Error ? err.message : String(err))
    return
  }

  if (!response.ok) {
    onError(`HTTP ${response.status}: ${response.statusText}`)
    return
  }

  const reader = response.body!.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let currentEvent = 'chunk'

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() ?? ''

      for (const line of lines) {
        const trimmed = line.trimEnd()
        if (trimmed.startsWith('event:')) {
          currentEvent = trimmed.slice(6).trim()
        } else if (trimmed.startsWith('data:')) {
          const raw = trimmed.slice(5).trim()
          if (!raw) continue

          if (currentEvent === 'chunk') {
            try { onChunk(JSON.parse(raw)) } catch { onChunk(raw) }
          } else if (currentEvent === 'done') {
            onDone()
            return
          } else if (currentEvent === 'error') {
            onError(raw)
            return
          }
        } else if (trimmed === '') {
          currentEvent = 'chunk'
        }
      }
    }
    // Stream ended without explicit 'done' event
    onDone()
  } catch (err: unknown) {
    if ((err as Error)?.name === 'AbortError') return
    onError(err instanceof Error ? err.message : String(err))
  } finally {
    reader.releaseLock()
  }
}

// ── Scan ──────────────────────────────────────────────────────────────────────
async function runScan() {
  if (!selectedFile.value || store.scanning) return

  // Abort any in-flight batch stream before clearing state
  batchAbort?.abort()
  batchAbort = null
  store.clearScan()
  store.scanning = true

  const form = new FormData()
  form.append('file', selectedFile.value)

  try {
    const res = await fetch('/api/v1/swing/scan', { method: 'POST', body: form })
    if (!res.ok) {
      const detail = await res.json().catch(() => ({ detail: res.statusText }))
      store.scanError = detail?.detail ?? `HTTP ${res.status}`
      return
    }
    const data = await res.json()
    store.scanSummary = data.scan_summary ?? null
    store.setups = data.setups ?? []
    // Refresh file list so the newly saved file appears immediately
    store.fetchFiles()
  } catch (err: unknown) {
    store.scanError = err instanceof Error ? err.message : String(err)
  } finally {
    store.scanning = false
    readinessStore.fetchReadiness()
  }
}

async function scanFromDisk(filename: string) {
  if (store.scanning) return
  batchAbort?.abort()
  batchAbort = null
  store.clearScan()
  store.scanning = true

  try {
    const res = await fetch('/api/v1/swing/scan-from-disk', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename }),
    })
    if (!res.ok) {
      const detail = await res.json().catch(() => ({ detail: res.statusText }))
      store.scanError = detail?.detail ?? `HTTP ${res.status}`
      return
    }
    const data = await res.json()
    store.scanSummary = data.scan_summary ?? null
    store.setups = data.setups ?? []
  } catch (err: unknown) {
    store.scanError = err instanceof Error ? err.message : String(err)
  } finally {
    store.scanning = false
    readinessStore.fetchReadiness()
  }
}

// ── Batch AI ──────────────────────────────────────────────────────────────────
async function runBatch() {
  if (!store.setups.length) return
  if (store.batchState === 'loading' || store.batchState === 'streaming') return

  // Abort previous batch if any
  batchAbort?.abort()
  batchAbort = new AbortController()

  store.batchState = 'loading'
  store.batchText = ''
  store.batchError = null

  await postSSE(
    '/api/v1/swing/analyze/batch',
    { setups: store.setups, locale: store.aiLocale },
    batchAbort.signal,
    (chunk) => {
      if (store.batchState === 'loading') store.batchState = 'streaming'
      store.batchText += chunk
    },
    () => { store.batchState = 'done' },
    (msg) => { store.batchError = msg; store.batchState = 'error' },
  )
}

function resetBatch() {
  batchAbort?.abort()
  batchAbort = null
  store.batchState = 'idle'
  store.batchText = ''
  store.batchError = null
}

// ── Ticker deep-dive ──────────────────────────────────────────────────────────
async function runTicker() {
  const setup = store.activeSetup
  if (!setup) return
  if (store.tickerState === 'loading' || store.tickerState === 'streaming') return

  // Abort previous ticker stream
  tickerAbort?.abort()
  tickerAbort = new AbortController()

  store.tickerState = 'loading'
  store.tickerText = ''
  store.tickerError = null

  await postSSE(
    '/api/v1/swing/analyze/ticker',
    { setup, locale: store.aiLocale },
    tickerAbort.signal,
    (chunk) => {
      if (store.tickerState === 'loading') store.tickerState = 'streaming'
      store.tickerText += chunk
    },
    () => { store.tickerState = 'done' },
    (msg) => { store.tickerError = msg; store.tickerState = 'error' },
  )
}

function resetTicker() {
  tickerAbort?.abort()
  tickerAbort = null
  store.tickerState = 'idle'
  store.tickerText = ''
  store.tickerError = null
}

function openDrawer(setup: SwingSetup) {
  store.openDrawer(setup)
}

function closeDrawer() {
  // Always abort the ticker stream when drawer closes
  tickerAbort?.abort()
  tickerAbort = null
  store.closeDrawer()
}

// ── ESC key to close drawer ───────────────────────────────────────────────────
function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape' && store.drawerOpen) closeDrawer()
}
onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))

// ── Computed markdown ─────────────────────────────────────────────────────────
const batchHtml = computed(() =>
  store.batchText ? (marked.parse(store.batchText) as string) : ''
)
const tickerHtml = computed(() =>
  store.tickerText ? (marked.parse(store.tickerText) as string) : ''
)
const searchAiHtml = computed(() =>
  store.searchAiText ? (marked.parse(store.searchAiText) as string) : ''
)

// ── Ticker Search ─────────────────────────────────────────────────────────────
async function runTickerSearch() {
  const ticker = store.searchTicker.trim().toUpperCase()
  if (!ticker || store.searchLoading) return

  // Abort any in-flight search AI stream
  searchAbort?.abort()
  searchAbort = null
  store.clearSearch()
  store.searchTicker = ticker
  store.searchLoading = true

  try {
    const body: Record<string, unknown> = { ticker, lookback_sessions: 10 }
    if (store.searchFilename) body.filename = store.searchFilename

    const res = await fetch('/api/v1/swing/search', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
    if (!res.ok) {
      const detail = await res.json().catch(() => ({ detail: res.statusText }))
      store.searchError = detail?.detail ?? `HTTP ${res.status}`
      return
    }
    const data = await res.json()
    store.searchResultTicker = data.ticker ?? ticker
    store.searchFound = data.found ?? false
    store.searchScanDate = data.scan_date ?? ''
    store.searchSetups = data.setups ?? []
    store.searchDpContext = data.dp_context ?? null
    store.searchSpotPrice = data.current_spot_price ?? null
    store.searchOpexContext = data.opex_context ?? null

    // ── Auto-load cached AI analysis for this ticker+date ─────────────────────
    const cached = store.getFromSearchAiCache(store.searchResultTicker, store.searchScanDate)
    if (cached) {
      store.searchAiText = cached.text
      store.searchAiState = 'done'
      store.searchAiCachedAt = cached.generated_at
      store.searchAiDataDate = cached.oi_data_date ?? cached.scan_date ?? null
    }
  } catch (err: unknown) {
    store.searchError = err instanceof Error ? err.message : String(err)
  } finally {
    store.searchLoading = false
  }
}

async function runSearchAnalyze() {
  if (store.searchAiState === 'loading' || store.searchAiState === 'streaming') return
  // Guard: no ticker-specific data → backend would return generic market response
  if (!store.searchFound || store.searchSetups.length === 0) return

  searchAbort?.abort()
  searchAbort = new AbortController()

  store.searchAiState = 'loading'
  store.searchAiText = ''
  store.searchAiError = null
  store.searchAiCachedAt = null

  await postSSE(
    '/api/v1/swing/search/analyze',
    {
      ticker: store.searchResultTicker,
      setups: store.searchSetups,
      dp_context: store.searchDpContext ?? {},
      current_spot_price: store.searchSpotPrice,
      scan_date: store.searchScanDate,
      opex_context: store.searchOpexContext,
      locale: store.aiLocale,
    },
    searchAbort.signal,
    (chunk) => {
      if (store.searchAiState === 'loading') store.searchAiState = 'streaming'
      store.searchAiText += chunk
    },
    () => {
      store.searchAiState = 'done'
      // Persist to localStorage so the user doesn't pay twice for the same analysis
      store.saveToSearchAiCache(store.searchResultTicker, store.searchScanDate, store.searchAiText)
      store.searchAiCachedAt = new Date().toISOString()
      store.searchAiDataDate = store.searchScanDate
    },
    (msg) => { store.searchAiError = msg; store.searchAiState = 'error' },
  )
}

function resetSearchAnalyze() {
  searchAbort?.abort()
  searchAbort = null
  store.searchAiState = 'idle'
  store.searchAiText = ''
  store.searchAiError = null
  store.searchAiCachedAt = null
  store.searchAiDataDate = null
}

/** Clears the cached entry and resets AI state — user can then request a fresh analysis. */
function regenerateSearch() {
  store.deleteFromSearchAiCache(store.searchResultTicker, store.searchScanDate)
  resetSearchAnalyze()
}

// ── Badge helpers ─────────────────────────────────────────────────────────────
function confluenceBadge(status: string): { cls: string; label: string } {
  switch (status) {
    case 'CONVERGENT':  return { cls: 'badge-green',  label: t('swing.badgeConvergent') }
    case 'DIVERGENT':   return { cls: 'badge-amber',  label: t('swing.badgeDivergent') }
    case 'NEUTRAL_DP':  return { cls: 'badge-blue',   label: t('swing.badgeNeutralDp') }
    default:            return { cls: 'badge-gray',   label: t('swing.badgeNoData') }
  }
}

function biasBadge(bias: string): { cls: string } {
  if (bias === 'BULLISH') return { cls: 'badge-green' }
  if (bias === 'BEARISH') return { cls: 'badge-red' }
  return { cls: 'badge-gray' }
}

function optionTypeBadge(type: string): string {
  return type === 'CALL' ? 'badge-blue' : 'badge-purple'
}

function fmtPremium(val: number): string {
  if (!val) return '—'
  if (val >= 1_000_000) return `$${(val / 1_000_000).toFixed(1)}M`
  if (val >= 1_000)     return `$${(val / 1_000).toFixed(0)}K`
  return `$${val}`
}

function fmtNetCvd(val: number | null): string {
  if (val === null || val === undefined) return '—'
  if (Math.abs(val) >= 1_000_000) return `${(val / 1_000_000).toFixed(1)}M`
  if (Math.abs(val) >= 1_000)     return `${(val / 1_000).toFixed(0)}K`
  return String(val)
}

// Sync aiLocale with app locale on mount + fetch existing files
onMounted(() => {
  store.aiLocale = locale.value === 'pl' ? 'pl' : 'en'
  store.fetchFiles()
})
</script>

<template>
  <div class="space-y-6">

    <!-- ── 1. Header ─────────────────────────────────────────────────── -->
    <div class="flex items-start justify-between gap-4">
      <div>
        <h1 class="text-2xl font-bold text-white flex items-center gap-3">
          <TrendingUp class="w-6 h-6 text-emerald-400" />
          {{ t('swing.title') }}
        </h1>
        <p class="text-sm text-gray-500 mt-1">{{ t('swing.subtitle') }}</p>
      </div>
      <div v-if="store.scanSummary" class="flex items-center gap-2 shrink-0">
        <span class="text-xs font-mono text-gray-500">{{ store.scanSummary.scan_date }}</span>
        <span class="badge badge-green">{{ store.scanSummary.total_qualified }} setups</span>
      </div>
    </div>

    <!-- ── 2. File selection ─────────────────────────────────────────── -->
    <div class="grid grid-cols-1 lg:grid-cols-5 gap-4">

      <!-- ── 2a. Files already on disk ──────────────────────────────── -->
      <div class="lg:col-span-3 panel p-4 space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-semibold text-gray-300 flex items-center gap-2">
            <FileText class="w-4 h-4 text-emerald-400" />
            {{ t('swing.diskFilesTitle') }}
          </h3>
          <button
            class="text-xs text-gray-500 hover:text-gray-300 transition-colors flex items-center gap-1"
            :disabled="store.filesLoading"
            @click="store.fetchFiles()"
          >
            <Loader2 v-if="store.filesLoading" class="w-3 h-3 animate-spin" />
            <span v-else class="text-xs">↻</span>
          </button>
        </div>

        <!-- Loading -->
        <div v-if="store.filesLoading" class="py-4 text-center text-xs text-gray-600">
          <Loader2 class="w-4 h-4 animate-spin mx-auto mb-1" />
        </div>

        <!-- Empty state -->
        <div v-else-if="store.availableFiles.length === 0" class="py-5 text-center text-xs text-gray-600">
          <FileText class="w-6 h-6 mx-auto mb-1 opacity-30" />
          {{ t('swing.diskFilesEmpty') }}
        </div>

        <!-- File list -->
        <div v-else class="space-y-1.5 max-h-48 overflow-y-auto pr-1">
          <div
            v-for="f in store.availableFiles"
            :key="f.filename"
            class="flex items-center justify-between px-3 py-2 rounded-lg
                   border border-border-subtle hover:border-emerald-500/30
                   hover:bg-emerald-500/5 transition-all group cursor-pointer"
            @click="scanFromDisk(f.filename)"
          >
            <div class="flex items-center gap-2.5 min-w-0">
              <FileText class="w-3.5 h-3.5 text-emerald-400 shrink-0" />
              <div class="min-w-0">
                <p class="text-xs font-mono text-gray-200 truncate">{{ f.filename }}</p>
                <p class="text-xs text-gray-600">{{ f.size_kb }} KB</p>
              </div>
            </div>
            <div class="flex items-center gap-2 shrink-0 ml-2">
              <span class="text-xs font-mono text-gray-500">{{ f.date }}</span>
              <button
                class="flex items-center gap-1 text-xs px-2.5 py-1 rounded-md
                       bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-400
                       border border-emerald-500/20 transition-all
                       disabled:opacity-40 disabled:cursor-not-allowed"
                :disabled="store.scanning"
                @click.stop="scanFromDisk(f.filename)"
              >
                <Loader2 v-if="store.scanning" class="w-3 h-3 animate-spin" />
                <TrendingUp v-else class="w-3 h-3" />
                {{ store.scanning ? t('swing.scanningButton') : t('swing.scanButton') }}
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- ── 2b. Upload new file ─────────────────────────────────────── -->
      <div class="lg:col-span-2 panel-holo rounded-xl">
        <div class="panel p-4 space-y-3 h-full">
          <div class="flex items-center gap-2">
            <Upload class="w-4 h-4 text-emerald-400" />
            <span class="text-sm font-semibold text-gray-300">{{ t('swing.uploadTitle') }}</span>
          </div>
          <p class="text-xs text-gray-600 font-mono -mt-1">chain-oi-changes-YYYY-MM-DD.csv</p>

          <!-- Hidden file input -->
          <input
            ref="fileInputRef"
            type="file"
            accept=".csv"
            style="position:absolute;width:1px;height:1px;opacity:0;overflow:hidden;pointer-events:none"
            tabindex="-1"
            aria-hidden="true"
            @change="onFileChange"
          />

          <!-- Drop zone -->
          <div
            class="border-2 border-dashed rounded-lg px-4 py-5 text-center transition-all duration-200 cursor-pointer"
            :class="dragOver
              ? 'border-emerald-400/80 bg-emerald-400/5'
              : 'border-emerald-500/40 hover:bg-surface-700/30'"
            @click="fileInputRef?.click()"
            @dragover.prevent="dragOver = true"
            @dragleave="dragOver = false"
            @drop.prevent="onDrop"
          >
            <div v-if="!selectedFile" class="pointer-events-none">
              <Upload class="w-6 h-6 mx-auto mb-1.5 text-gray-600" />
              <p class="text-xs text-gray-400">
                {{ t('upload.dropText') }} <span class="font-mono">.csv</span> {{ t('upload.dropText2') }}
              </p>
            </div>
            <div v-else class="flex items-center justify-center gap-2 pointer-events-none">
              <FileText class="w-4 h-4 text-emerald-400 shrink-0" />
              <span class="text-xs font-mono text-gray-200 truncate max-w-[160px]">{{ selectedFile.name }}</span>
            </div>
          </div>

          <!-- Buttons -->
          <div class="flex gap-2">
            <button
              type="button"
              class="btn-primary flex-1 text-xs py-2"
              style="background-color:#10b981;color:#fff;"
              :disabled="!selectedFile || store.scanning"
              @click.stop="runScan"
            >
              <Loader2 v-if="store.scanning" class="w-3.5 h-3.5 animate-spin" />
              <Upload v-else class="w-3.5 h-3.5" />
              {{ store.scanning ? t('swing.scanningButton') : t('swing.uploadAndScan') }}
            </button>
            <button v-if="selectedFile" type="button" class="btn-secondary px-2.5 py-2" @click.stop="clearFile">
              <X class="w-3.5 h-3.5" />
            </button>
          </div>

          <!-- Scan error -->
          <div v-if="store.scanError" class="flex items-center gap-2 text-xs text-red-400 font-mono">
            <AlertCircle class="w-3.5 h-3.5 shrink-0" />
            {{ store.scanError }}
          </div>
        </div>
      </div>
    </div>

    <!-- ── 2c. Ticker Search panel ────────────────────────────────────── -->
    <div class="panel p-4 space-y-4">

      <!-- Header -->
      <div class="flex items-center gap-2">
        <Search class="w-4 h-4 text-emerald-400" />
        <span class="text-sm font-semibold text-gray-300">{{ t('swing.tickerSearchTitle') }}</span>
        <span class="text-xs text-gray-600">— {{ t('swing.tickerSearchSubtitle') }}</span>
      </div>

      <!-- Input row -->
      <div class="flex flex-wrap gap-2 items-center">
        <!-- Ticker input -->
        <input
          v-model="store.searchTicker"
          type="text"
          class="w-36 px-3 py-2 rounded-lg bg-surface-800 border border-border-subtle
                 text-sm font-mono text-white placeholder-gray-600 uppercase
                 focus:outline-none focus:border-emerald-500/50 transition-colors"
          :placeholder="t('swing.tickerSearchPlaceholder')"
          maxlength="10"
          :disabled="store.searchLoading"
          @keydown.enter="runTickerSearch"
        />

        <!-- File selector -->
        <div class="flex items-center gap-1.5 text-xs text-gray-500">
          <span>{{ t('swing.tickerSearchFromFile') }}:</span>
          <select
            v-model="store.searchFilename"
            class="px-2 py-1.5 rounded-lg bg-surface-800 border border-border-subtle
                   text-xs text-gray-300 font-mono focus:outline-none focus:border-emerald-500/50
                   transition-colors disabled:opacity-40"
            :disabled="store.searchLoading || store.availableFiles.length === 0"
          >
            <option :value="null">{{ t('swing.tickerSearchMostRecent') }}</option>
            <option
              v-for="f in store.availableFiles"
              :key="f.filename"
              :value="f.filename"
            >{{ f.date }}</option>
          </select>
        </div>

        <!-- Search button -->
        <button
          class="flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-semibold
                 bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-400
                 border border-emerald-500/20 hover:border-emerald-500/40
                 transition-all disabled:opacity-40 disabled:cursor-not-allowed"
          :disabled="!store.searchTicker.trim() || store.searchLoading || store.availableFiles.length === 0"
          @click="runTickerSearch"
        >
          <Loader2 v-if="store.searchLoading" class="w-3.5 h-3.5 animate-spin" />
          <Search v-else class="w-3.5 h-3.5" />
          {{ store.searchLoading ? t('swing.tickerSearchButtonSearching') : t('swing.tickerSearchButton') }}
        </button>

        <!-- No files warning -->
        <span
          v-if="store.availableFiles.length === 0 && !store.filesLoading"
          class="text-xs text-amber-500/70 flex items-center gap-1"
        >
          <AlertCircle class="w-3 h-3 shrink-0" />
          {{ t('swing.tickerSearchNoFiles') }}
        </span>
      </div>

      <!-- Search error -->
      <div v-if="store.searchError" class="flex items-center gap-2 text-xs text-red-400 font-mono">
        <AlertCircle class="w-3.5 h-3.5 shrink-0" />
        {{ store.searchError }}
      </div>

      <!-- ── Results ─────────────────────────────────────────────────── -->
      <template v-if="store.searchResultTicker">

        <!-- Result header row -->
        <div class="flex flex-wrap items-center gap-3 pt-1">
          <span class="text-lg font-bold text-white font-mono">{{ store.searchResultTicker }}</span>
          <span v-if="store.searchSpotPrice" class="text-sm font-mono text-gray-300">
            ${{ store.searchSpotPrice.toFixed(2) }}
          </span>
          <span class="text-xs font-mono text-gray-500">{{ store.searchScanDate }}</span>

          <!-- Found / not-found badge -->
          <span
            v-if="store.searchFound"
            class="badge badge-green"
          >
            {{ t('swing.tickerSearchFoundX', { count: store.searchSetups.length, date: store.searchScanDate }) }}
          </span>
          <span v-else class="badge badge-gray">
            {{ t('swing.tickerSearchNotFound', { ticker: store.searchResultTicker }) }}
          </span>
        </div>

        <!-- DP Context mini-card -->
        <div
          v-if="store.searchDpContext"
          class="flex flex-wrap gap-3 p-3 rounded-lg bg-surface-800/60 border border-border-subtle"
        >
          <div class="flex items-center gap-1.5 text-xs">
            <span class="text-gray-500 uppercase tracking-wide">{{ t('swing.tickerSearchDpTitle') }}</span>
          </div>
          <div class="flex flex-wrap gap-2 w-full">
            <!-- Internal divergence alert -->
            <span
              v-if="store.searchDpContext.dp_internal_divergence"
              class="w-full badge badge-amber text-xs"
            >
              {{ t('swing.detailDpInternalDiv') }}
            </span>
            <!-- Net bias -->
            <span
              v-if="store.searchDpContext.dp_bias_label"
              :class="['badge', biasBadge(store.searchDpContext.dp_bias_label).cls]"
            >
              {{ store.searchDpContext.dp_bias_label }}
            </span>
            <span
              v-if="store.searchDpContext.confluence_status"
              :class="['badge', confluenceBadge(store.searchDpContext.confluence_status).cls]"
            >
              {{ confluenceBadge(store.searchDpContext.confluence_status).label }}
            </span>
            <!-- Block / Intraday split -->
            <template v-if="store.searchDpContext.dp_block_bias_label || store.searchDpContext.dp_intraday_bias_label">
              <span class="text-xs text-gray-600 flex items-center gap-1">
                {{ t('swing.detailDpBlock') }}:
                <span
                  v-if="store.searchDpContext.dp_block_bias_label"
                  :class="['badge badge-xs', biasBadge(store.searchDpContext.dp_block_bias_label).cls]"
                >{{ store.searchDpContext.dp_block_bias_label }}</span>
              </span>
              <span class="text-xs text-gray-600 flex items-center gap-1">
                {{ t('swing.detailDpIntraday') }}:
                <span
                  v-if="store.searchDpContext.dp_intraday_bias_label"
                  :class="['badge badge-xs', biasBadge(store.searchDpContext.dp_intraday_bias_label).cls]"
                >{{ store.searchDpContext.dp_intraday_bias_label }}</span>
              </span>
            </template>
            <!-- CVD metrics -->
            <span class="text-xs font-mono text-gray-400">
              {{ t('swing.detailDpNet') }} <span :class="(store.searchDpContext.dp_computed_net_cvd ?? 0) >= 0 ? 'text-emerald-400' : 'text-red-400'">
                {{ fmtNetCvd(store.searchDpContext.dp_computed_net_cvd ?? null) }}
              </span>
            </span>
            <span
              v-if="store.searchDpContext.dp_block_net_vol != null"
              class="text-xs font-mono"
              :class="(store.searchDpContext.dp_block_net_vol ?? 0) >= 0 ? 'text-emerald-500' : 'text-red-500'"
            >
              {{ t('swing.detailDpBlock') }} {{ store.searchDpContext.dp_block_net_vol.toLocaleString() }}
            </span>
            <span v-if="store.searchDpContext.dp_whale_trades" class="text-xs font-mono text-gray-500">
              🐋 {{ store.searchDpContext.dp_whale_trades }} trades
            </span>
            <span v-if="store.searchDpContext.sessions_found !== undefined" class="text-xs text-gray-600">
              {{ store.searchDpContext.sessions_found }} sessions
            </span>
          </div>
        </div>

        <!-- OI Contracts table (only when setups exist) -->
        <div v-if="store.searchSetups.length > 0" class="overflow-x-auto rounded-lg border border-border-subtle">
          <table class="w-full text-xs">
            <thead>
              <tr class="border-b border-border-subtle text-gray-500 uppercase tracking-wide bg-surface-800/40">
                <th class="px-3 py-2 text-left font-medium">{{ t('swing.tickerSearchColType') }}</th>
                <th class="px-3 py-2 text-right font-medium">{{ t('swing.tickerSearchColStrike') }}</th>
                <th class="px-3 py-2 text-right font-medium">{{ t('swing.tickerSearchColDte') }}</th>
                <th class="px-3 py-2 text-right font-medium">{{ t('swing.tickerSearchColOiDiff') }}</th>
                <th class="px-3 py-2 text-left font-medium">{{ t('swing.tickerSearchColTier') }}</th>
                <th class="px-3 py-2 text-left font-medium">{{ t('swing.tickerSearchColBias') }}</th>
                <th class="px-3 py-2 text-right font-medium">{{ t('swing.tickerSearchColPremium') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(s, i) in store.searchSetups"
                :key="`${s.option_type}-${s.strike}-${s.dte}`"
                class="border-b border-border-subtle/40"
                :class="i % 2 === 0 ? '' : 'bg-surface-800/20'"
              >
                <td class="px-3 py-2">
                  <span :class="['badge', optionTypeBadge(s.option_type)]">{{ s.option_type }}</span>
                </td>
                <td class="px-3 py-2 text-right font-mono text-gray-300">${{ s.strike }}</td>
                <td class="px-3 py-2 text-right font-mono">
                  <span :class="s.dte <= 21 ? 'text-red-400' : s.dte <= 30 ? 'text-amber-400' : 'text-green-400'">
                    {{ s.dte }}d
                  </span>
                </td>
                <td class="px-3 py-2 text-right font-mono text-gray-300">
                  +{{ s.oi_diff_plain.toLocaleString() }}
                </td>
                <td class="px-3 py-2">
                  <span v-if="s.spike_tier" class="font-mono text-gray-400 text-xs">{{ s.spike_tier }}</span>
                  <span v-else class="text-gray-600">—</span>
                </td>
                <td class="px-3 py-2">
                  <span :class="['badge', biasBadge(s.directional_bias).cls]">{{ s.directional_bias }}</span>
                </td>
                <td class="px-3 py-2 text-right font-mono text-gray-400">
                  {{ fmtPremium(s.prev_total_premium) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- ── AI Full OI Analysis panel ─────────────────────────────── -->
        <div class="panel-glass-cyan rounded-xl overflow-hidden">

          <!-- AI header -->
          <div class="flex items-center justify-between px-4 py-3 border-b border-emerald-500/20">
            <div class="flex items-center gap-2 flex-wrap">
              <Bot class="w-4 h-4 text-emerald-400 shrink-0" />
              <span class="text-sm font-semibold text-emerald-400 font-mono">
                {{
                  store.searchTicker
                    ? t('swing.tickerSearchAiTitleFor', { ticker: store.searchTicker.toUpperCase() })
                    : t('swing.tickerSearchAiTitle')
                }}
              </span>
              <!-- Streaming badge -->
              <span
                v-if="store.searchAiState === 'streaming'"
                class="text-xs px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400 animate-pulse"
              >{{ t('ai.stateBadgeStreaming') }}</span>
              <!-- Done (live) badge -->
              <span
                v-else-if="store.searchAiState === 'done' && !store.searchAiCachedAt"
                class="text-xs px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400"
              >{{ t('ai.stateBadgeDone') }}</span>
              <!-- Cached badge — shows generated_at date + OI data date -->
              <span
                v-else-if="store.searchAiState === 'done' && store.searchAiCachedAt"
                class="text-xs px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-400 flex items-center gap-1"
                :title="t('swing.tickerSearchAiCachedAt', { date: store.searchAiCachedAt })"
              >
                💾 {{ t('swing.tickerSearchAiCached') }} · {{ store.searchAiCachedAt.slice(0, 10) }}<template v-if="store.searchAiDataDate"> · {{ t('ai.dataFromLabel') }}: {{ store.searchAiDataDate }}</template>
              </span>
              <span
                v-else-if="store.searchAiState === 'error'"
                class="text-xs px-2 py-0.5 rounded-full bg-red-500/15 text-red-400"
              >{{ t('ai.stateBadgeError') }}</span>
            </div>

            <div class="flex items-center gap-1 shrink-0">
              <!-- Locale toggle -->
              <button
                class="px-2 py-1 rounded text-xs font-mono transition-colors"
                :class="store.aiLocale === 'en' ? 'bg-emerald-500/20 text-emerald-400' : 'text-gray-500 hover:text-gray-300'"
                :disabled="store.searchAiState === 'loading' || store.searchAiState === 'streaming'"
                @click="store.aiLocale = 'en'"
              >EN</button>
              <button
                class="px-2 py-1 rounded text-xs font-mono transition-colors"
                :class="store.aiLocale === 'pl' ? 'bg-emerald-500/20 text-emerald-400' : 'text-gray-500 hover:text-gray-300'"
                :disabled="store.searchAiState === 'loading' || store.searchAiState === 'streaming'"
                @click="store.aiLocale = 'pl'"
              >PL</button>

              <!-- Regenerate (replaces Reset when cached) -->
              <button
                v-if="store.searchAiState === 'done' && store.searchAiCachedAt"
                class="ml-1 text-xs px-2 py-1 rounded text-amber-500/80 hover:text-amber-400 hover:bg-amber-500/10 transition-colors"
                :title="t('swing.tickerSearchAiRegenerate')"
                @click="regenerateSearch"
              >{{ t('swing.tickerSearchAiRegenerate') }}</button>

              <!-- Reset (when done without cache, or on error) -->
              <button
                v-else-if="(store.searchAiState === 'done' && !store.searchAiCachedAt) || store.searchAiState === 'error'"
                class="ml-1 text-xs px-2 py-1 rounded text-gray-500 hover:text-gray-300 hover:bg-white/5 transition-colors"
                @click="resetSearchAnalyze"
              >{{ t('ai.resetButton') }}</button>

              <!-- Trigger -->
              <button
                class="ml-1 flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold
                       bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-400
                       border border-emerald-500/20 transition-all
                       disabled:opacity-40 disabled:cursor-not-allowed"
                :disabled="store.searchAiState === 'loading' || store.searchAiState === 'streaming' || !store.searchFound || store.searchSetups.length === 0"
                :title="!store.searchFound || store.searchSetups.length === 0 ? t('swing.tickerSearchAiNoData') : undefined"
                @click="runSearchAnalyze"
              >
                <Loader2
                  v-if="store.searchAiState === 'loading' || store.searchAiState === 'streaming'"
                  class="w-3.5 h-3.5 animate-spin"
                />
                <Bot v-else class="w-3.5 h-3.5" />
                {{
                  store.searchAiState === 'loading' ? t('ai.buttonSending') :
                  store.searchAiState === 'streaming' ? t('ai.buttonAnalysing') :
                  store.searchTicker
                    ? t('swing.tickerSearchAiButtonFor', { ticker: store.searchTicker.toUpperCase() })
                    : t('swing.tickerSearchAiButton')
                }}
              </button>
            </div>
          </div>

          <!-- AI body -->
          <div class="px-4 py-4">
            <!-- Idle -->
            <div v-if="store.searchAiState === 'idle'" class="text-center py-4 text-gray-600 text-sm">
              <Bot class="w-7 h-7 mx-auto mb-2 opacity-20" />
              <p>{{
                store.searchTicker
                  ? t('swing.tickerSearchAiIdleFor', { ticker: store.searchTicker.toUpperCase() })
                  : t('swing.tickerSearchAiIdle')
              }}</p>
            </div>

            <!-- Error -->
            <div v-else-if="store.searchAiState === 'error'" class="flex items-start gap-2">
              <AlertCircle class="w-4 h-4 text-red-400 mt-0.5 shrink-0" />
              <p class="text-xs text-red-400">{{ store.searchAiError }}</p>
            </div>

            <!-- Streaming / done -->
            <div v-else>
              <!-- Date banner — cached results only -->
              <div
                v-if="store.searchAiCachedAt && store.searchAiState === 'done'"
                class="mb-3 pb-2 border-b border-amber-500/15 flex items-center flex-wrap gap-x-1.5 gap-y-1 text-xs text-amber-400/80"
              >
                <span>📅</span>
                <span>{{ t('ai.generatedLabel') }}:</span>
                <strong class="text-amber-400 font-mono">{{ store.searchAiCachedAt.slice(0, 10) }}</strong>
                <template v-if="store.searchAiDataDate">
                  <span class="opacity-40 mx-0.5">·</span>
                  <span>📊 {{ t('ai.dataFromLabel') }}:</span>
                  <strong class="text-amber-400 font-mono">{{ store.searchAiDataDate }}</strong>
                </template>
              </div>
              <div
                class="prose prose-invert prose-sm max-w-none
                       prose-headings:text-emerald-400 prose-headings:font-mono
                       prose-strong:text-white prose-code:text-emerald-400
                       prose-li:text-gray-300 prose-p:text-gray-300"
                v-html="searchAiHtml"
              />
              <span
                v-if="store.searchAiState === 'streaming'"
                class="inline-block w-1.5 h-4 bg-emerald-400 ml-0.5 align-middle
                       animate-[blink_0.9s_step-end_infinite]"
              />
            </div>
          </div>
        </div>

      </template>
    </div>

    <!-- ── 3. Summary bar (post-scan) ────────────────────────────────── -->
    <div v-if="store.scanSummary" class="grid grid-cols-2 sm:grid-cols-4 gap-3">
      <div class="panel p-3 text-center">
        <p class="text-2xl font-bold text-white font-mono">{{ store.scanSummary.total_qualified }}</p>
        <p class="text-xs text-gray-500 mt-0.5">{{ t('swing.statTotal') }}</p>
      </div>
      <div class="panel p-3 text-center">
        <p class="text-2xl font-bold text-emerald-400 font-mono">{{ store.scanSummary.convergent_count }}</p>
        <p class="text-xs text-gray-500 mt-0.5">{{ t('swing.statConvergent') }}</p>
      </div>
      <div class="panel p-3 text-center">
        <p class="text-2xl font-bold text-amber-400 font-mono">{{ store.scanSummary.divergent_count }}</p>
        <p class="text-xs text-gray-500 mt-0.5">{{ t('swing.statDivergent') }}</p>
      </div>
      <div class="panel p-3 text-center">
        <p class="text-2xl font-bold text-cyan-400 font-mono">{{ store.scanSummary.bullish_count }}</p>
        <p class="text-xs text-gray-500 mt-0.5">{{ t('swing.statBullish') }}</p>
      </div>
    </div>

    <!-- ── 4. Batch AI panel (post-scan) ─────────────────────────────── -->
    <div v-if="store.setups.length > 0" class="panel-glass-cyan rounded-xl overflow-hidden">

      <!-- Header bar -->
      <div class="flex items-center justify-between px-4 py-3 border-b border-emerald-500/20">
        <div class="flex items-center gap-2">
          <Bot class="w-4 h-4 text-emerald-400" />
          <span class="text-sm font-semibold text-emerald-400 font-mono tracking-wide">
            {{ t('swing.batchTitle') }}
          </span>
          <span
            v-if="store.batchState === 'streaming'"
            class="text-xs px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400 animate-pulse"
          >{{ t('ai.stateBadgeStreaming') }}</span>
          <span
            v-else-if="store.batchState === 'done'"
            class="text-xs px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400"
          >{{ t('ai.stateBadgeDone') }}</span>
          <span
            v-else-if="store.batchState === 'error'"
            class="text-xs px-2 py-0.5 rounded-full bg-red-500/15 text-red-400"
          >{{ t('ai.stateBadgeError') }}</span>
        </div>

        <div class="flex items-center gap-2">
          <!-- Locale toggle -->
          <div class="flex items-center gap-1 text-xs text-gray-500 mr-1">
            <button
              class="px-2 py-1 rounded-lg transition-colors font-mono"
              :class="store.aiLocale === 'en'
                ? 'bg-emerald-500/20 text-emerald-400'
                : 'text-gray-500 hover:text-gray-300 hover:bg-white/5'"
              :disabled="store.batchState === 'loading' || store.batchState === 'streaming'"
              @click="store.aiLocale = 'en'"
            >{{ t('ai.langToggleEn') }}</button>
            <button
              class="px-2 py-1 rounded-lg transition-colors font-mono"
              :class="store.aiLocale === 'pl'
                ? 'bg-emerald-500/20 text-emerald-400'
                : 'text-gray-500 hover:text-gray-300 hover:bg-white/5'"
              :disabled="store.batchState === 'loading' || store.batchState === 'streaming'"
              @click="store.aiLocale = 'pl'"
            >{{ t('ai.langTogglePl') }}</button>
          </div>

          <!-- Reset button -->
          <button
            v-if="store.batchState === 'done' || store.batchState === 'error'"
            class="text-xs px-2 py-1.5 rounded-lg text-gray-500 hover:text-gray-300 hover:bg-white/5 transition-colors"
            @click="resetBatch"
          >{{ t('ai.resetButton') }}</button>

          <!-- Main trigger -->
          <button
            class="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold
                   bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-400
                   border border-emerald-500/20 hover:border-emerald-500/40
                   transition-all disabled:opacity-40 disabled:cursor-not-allowed"
            :disabled="store.batchState === 'loading' || store.batchState === 'streaming'"
            @click="runBatch"
          >
            <Loader2
              v-if="store.batchState === 'loading' || store.batchState === 'streaming'"
              class="w-4 h-4 animate-spin"
            />
            <Bot v-else class="w-4 h-4" />
            <span>{{
              store.batchState === 'loading' ? t('ai.buttonSending') :
              store.batchState === 'streaming' ? t('ai.buttonAnalysing') :
              t('swing.batchButton')
            }}</span>
          </button>
        </div>
      </div>

      <!-- Idle state -->
      <div
        v-if="store.batchState === 'idle'"
        class="px-6 py-8 text-center text-gray-500 text-sm"
      >
        <Bot class="w-8 h-8 mx-auto mb-3 opacity-20" />
        <p>{{ t('swing.batchIdle') }}</p>
      </div>

      <!-- Error state -->
      <div v-else-if="store.batchState === 'error'" class="px-5 py-4 flex items-start gap-3">
        <AlertCircle class="w-5 h-5 text-red-400 mt-0.5 shrink-0" />
        <div>
          <p class="text-sm font-semibold text-red-400">{{ t('ai.errorTitle') }}</p>
          <p class="text-xs text-gray-400 mt-1">{{ store.batchError }}</p>
        </div>
      </div>

      <!-- Streaming / done — rendered markdown -->
      <div
        v-else-if="store.batchState === 'streaming' || store.batchState === 'done'"
        class="px-5 py-4"
      >
        <div
          class="prose prose-invert prose-sm max-w-none
                 prose-headings:text-emerald-400 prose-headings:font-mono
                 prose-strong:text-white prose-code:text-emerald-400
                 prose-li:text-gray-300 prose-p:text-gray-300
                 prose-a:text-emerald-400"
          v-html="batchHtml"
        />
        <span
          v-if="store.batchState === 'streaming'"
          class="inline-block w-1.5 h-4 bg-emerald-400 ml-0.5 align-middle
                 animate-[blink_0.9s_step-end_infinite]"
        />
      </div>
    </div>

    <!-- ── 5. Setups table ───────────────────────────────────────────── -->
    <div v-if="store.setups.length > 0" class="panel overflow-hidden">
      <div class="flex items-center justify-between px-4 py-3 border-b border-border-subtle">
        <h2 class="text-sm font-semibold text-gray-300">
          {{ t('swing.tableTitle') }}
          <span class="text-gray-600 font-mono text-xs ml-2">{{ store.setups.length }}</span>
        </h2>
        <span class="text-xs text-gray-600">{{ t('swing.tableHint') }}</span>
      </div>

      <div class="overflow-x-auto">
        <table class="w-full text-xs">
          <thead>
            <tr class="border-b border-border-subtle text-gray-500 uppercase tracking-wide">
              <th class="px-4 py-2.5 text-left font-medium">{{ t('swing.colTicker') }}</th>
              <th class="px-3 py-2.5 text-left font-medium">{{ t('swing.colType') }}</th>
              <th class="px-3 py-2.5 text-right font-medium">{{ t('swing.colStrike') }}</th>
              <th class="px-3 py-2.5 text-right font-medium">{{ t('swing.colDte') }}</th>
              <th class="px-3 py-2.5 text-left font-medium">{{ t('swing.colBias') }}</th>
              <th class="px-3 py-2.5 text-left font-medium">{{ t('swing.colSpike') }}</th>
              <th class="px-3 py-2.5 text-right font-medium">{{ t('swing.colPremium') }}</th>
              <th class="px-3 py-2.5 text-left font-medium">{{ t('swing.colConfluence') }}</th>
              <th class="px-3 py-2.5 text-left font-medium">{{ t('swing.colDpBias') }}</th>
              <th class="px-3 py-2.5 text-left font-medium">{{ t('swing.colNetCvd') }}</th>
              <th class="px-2 py-2.5"></th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(setup, i) in store.setups"
              :key="`${setup.underlying_symbol}-${setup.option_type}-${setup.strike}-${setup.dte}`"
              class="border-b border-border-subtle/50 hover:bg-surface-700/40 cursor-pointer
                     transition-colors duration-100 group"
              :class="i % 2 === 0 ? '' : 'bg-surface-800/30'"
              @click="openDrawer(setup)"
            >
              <!-- Ticker -->
              <td class="px-4 py-2.5">
                <div class="flex items-center gap-1.5">
                  <span class="font-mono font-bold text-white">{{ setup.underlying_symbol }}</span>
                  <span v-if="setup.near_earnings" title="Near earnings" class="text-amber-400 text-xs">⚡</span>
                  <span v-if="setup.is_etf" title="ETF/Index" class="text-blue-400 text-xs">Ⅱ</span>
                </div>
              </td>

              <!-- Option type -->
              <td class="px-3 py-2.5">
                <span :class="['badge', optionTypeBadge(setup.option_type)]">{{ setup.option_type }}</span>
              </td>

              <!-- Strike -->
              <td class="px-3 py-2.5 text-right font-mono text-gray-300">${{ setup.strike }}</td>

              <!-- DTE -->
              <td class="px-3 py-2.5 text-right font-mono">
                <span :class="setup.dte <= 21 ? 'text-red-400' : setup.dte <= 30 ? 'text-amber-400' : 'text-green-400'">
                  {{ setup.dte }}d
                </span>
              </td>

              <!-- Directional bias -->
              <td class="px-3 py-2.5">
                <span :class="['badge', biasBadge(setup.directional_bias).cls]">
                  {{ setup.directional_bias }}
                </span>
              </td>

              <!-- Spike tier -->
              <td class="px-3 py-2.5">
                <span class="font-mono text-gray-400 text-xs">{{ setup.spike_tier }}</span>
              </td>

              <!-- Premium -->
              <td class="px-3 py-2.5 text-right font-mono text-gray-300">
                {{ fmtPremium(setup.prev_total_premium) }}
              </td>

              <!-- Confluence -->
              <td class="px-3 py-2.5">
                <span :class="['badge', confluenceBadge(setup.dark_pool_context?.confluence_status ?? 'NO_DATA').cls]">
                  {{ confluenceBadge(setup.dark_pool_context?.confluence_status ?? 'NO_DATA').label }}
                </span>
              </td>

              <!-- DP Bias -->
              <td class="px-3 py-2.5">
                <span v-if="setup.dark_pool_context?.dp_bias_label"
                      :class="['badge', biasBadge(setup.dark_pool_context.dp_bias_label).cls]">
                  {{ setup.dark_pool_context.dp_bias_label }}
                </span>
                <span v-else class="text-gray-600">—</span>
              </td>

              <!-- Net CVD -->
              <td class="px-3 py-2.5 text-right font-mono">
                <span :class="(setup.dark_pool_context?.dp_computed_net_cvd ?? 0) >= 0
                  ? 'text-emerald-400' : 'text-red-400'">
                  {{ fmtNetCvd(setup.dark_pool_context?.dp_computed_net_cvd ?? null) }}
                </span>
              </td>

              <!-- Chevron -->
              <td class="px-2 py-2.5 text-gray-600 group-hover:text-gray-300 transition-colors">
                <ChevronRight class="w-3.5 h-3.5" />
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Empty state after scan with 0 results -->
    <div
      v-else-if="!store.scanning && store.scanSummary && store.setups.length === 0"
      class="panel p-10 text-center text-gray-600"
    >
      <TrendingUp class="w-8 h-8 mx-auto mb-2 opacity-30" />
      <p class="text-sm">{{ t('swing.noSetups') }}</p>
    </div>

    <!-- ── 6. Drawer overlay ─────────────────────────────────────────── -->
    <Teleport to="body">
      <!-- Backdrop -->
      <Transition
        enter-from-class="opacity-0"
        enter-to-class="opacity-100"
        leave-from-class="opacity-100"
        leave-to-class="opacity-0"
        enter-active-class="transition-opacity duration-200"
        leave-active-class="transition-opacity duration-200"
      >
        <div
          v-if="store.drawerOpen"
          class="fixed inset-0 bg-black/60 z-40 backdrop-blur-sm"
          @click="closeDrawer"
        />
      </Transition>

      <!-- Drawer panel -->
      <Transition
        enter-from-class="translate-x-full opacity-0"
        enter-to-class="translate-x-0 opacity-100"
        leave-from-class="translate-x-0 opacity-100"
        leave-to-class="translate-x-full opacity-0"
        enter-active-class="transition-all duration-300 ease-out"
        leave-active-class="transition-all duration-250 ease-in"
      >
        <div
          v-if="store.drawerOpen && store.activeSetup"
          class="fixed right-0 top-0 h-full w-full max-w-xl z-50 flex flex-col
                 bg-surface-900 border-l border-border-subtle shadow-2xl overflow-hidden"
          @click.stop
        >
          <!-- Drawer header -->
          <div class="flex items-center justify-between px-5 py-4 border-b border-border-subtle shrink-0">
            <div class="flex items-center gap-3">
              <div class="flex items-center gap-2">
                <span class="text-lg font-bold text-white font-mono">
                  {{ store.activeSetup.underlying_symbol }}
                </span>
                <span :class="['badge', optionTypeBadge(store.activeSetup.option_type)]">
                  {{ store.activeSetup.option_type }}
                </span>
                <span class="text-sm font-mono text-gray-400">
                  ${{ store.activeSetup.strike }} · {{ store.activeSetup.dte }}d
                </span>
              </div>
              <span :class="['badge', confluenceBadge(store.activeSetup.dark_pool_context?.confluence_status ?? 'NO_DATA').cls]">
                {{ confluenceBadge(store.activeSetup.dark_pool_context?.confluence_status ?? 'NO_DATA').label }}
              </span>
            </div>
            <button
              class="p-1.5 rounded-lg text-gray-500 hover:text-white hover:bg-surface-700 transition-colors"
              @click="closeDrawer"
            >
              <X class="w-4 h-4" />
            </button>
          </div>

          <!-- Drawer body — scrollable -->
          <div class="flex-1 overflow-y-auto p-5 space-y-5">

            <!-- Setup details grid -->
            <div class="grid grid-cols-2 gap-3">
              <div class="panel p-3 space-y-1">
                <p class="text-xs text-gray-500 uppercase tracking-wide">{{ t('swing.detailOiSpike') }}</p>
                <p class="font-mono text-sm text-white">+{{ store.activeSetup.oi_diff_plain.toLocaleString() }}</p>
                <p class="text-xs text-gray-600">{{ store.activeSetup.spike_tier }}</p>
              </div>
              <div class="panel p-3 space-y-1">
                <p class="text-xs text-gray-500 uppercase tracking-wide">{{ t('swing.detailPremium') }}</p>
                <p class="font-mono text-sm text-white">{{ fmtPremium(store.activeSetup.prev_total_premium) }}</p>
                <p class="text-xs text-gray-600">${{ store.activeSetup.avg_fill_price }} avg fill</p>
              </div>
              <div class="panel p-3 space-y-1">
                <p class="text-xs text-gray-500 uppercase tracking-wide">{{ t('swing.detailBias') }}</p>
                <span :class="['badge', biasBadge(store.activeSetup.directional_bias).cls]">
                  {{ store.activeSetup.directional_bias }}
                </span>
                <p class="text-xs text-gray-600">ask ratio {{ (store.activeSetup.ask_ratio * 100).toFixed(0) }}%</p>
              </div>
              <div class="panel p-3 space-y-1">
                <p class="text-xs text-gray-500 uppercase tracking-wide">{{ t('swing.detailDp') }}</p>
                <!-- Internal divergence alert -->
                <span
                  v-if="store.activeSetup.dark_pool_context?.dp_internal_divergence"
                  class="badge badge-amber text-xs block w-full text-center"
                  :title="t('swing.detailDpInternalDiv')"
                >
                  ⚡ {{ t('swing.detailDpInternalDiv') }}
                </span>
                <!-- Net bias (primary) -->
                <span v-if="store.activeSetup.dark_pool_context?.dp_bias_label"
                      :class="['badge', biasBadge(store.activeSetup.dark_pool_context.dp_bias_label).cls]">
                  {{ store.activeSetup.dark_pool_context.dp_bias_label }}
                </span>
                <span v-else class="text-gray-600 text-xs">—</span>
                <!-- Block vs Intraday split (shown when they exist and differ) -->
                <div
                  v-if="store.activeSetup.dark_pool_context?.dp_block_bias_label || store.activeSetup.dark_pool_context?.dp_intraday_bias_label"
                  class="flex flex-wrap gap-1 pt-0.5"
                >
                  <span class="text-xs text-gray-600">{{ t('swing.detailDpBlock') }}:</span>
                  <span
                    v-if="store.activeSetup.dark_pool_context?.dp_block_bias_label"
                    :class="['badge badge-xs', biasBadge(store.activeSetup.dark_pool_context.dp_block_bias_label).cls]"
                  >{{ store.activeSetup.dark_pool_context.dp_block_bias_label }}</span>
                  <span class="text-xs text-gray-600 ml-1">{{ t('swing.detailDpIntraday') }}:</span>
                  <span
                    v-if="store.activeSetup.dark_pool_context?.dp_intraday_bias_label"
                    :class="['badge badge-xs', biasBadge(store.activeSetup.dark_pool_context.dp_intraday_bias_label).cls]"
                  >{{ store.activeSetup.dark_pool_context.dp_intraday_bias_label }}</span>
                </div>
                <!-- Net CVD and block net vol -->
                <p class="text-xs text-gray-600 font-mono">
                  {{ t('swing.detailDpNet') }} {{ fmtNetCvd(store.activeSetup.dark_pool_context?.dp_computed_net_cvd ?? null) }}
                </p>
                <p
                  v-if="store.activeSetup.dark_pool_context?.dp_block_net_vol != null"
                  class="text-xs font-mono"
                  :class="(store.activeSetup.dark_pool_context.dp_block_net_vol ?? 0) >= 0 ? 'text-emerald-500' : 'text-red-500'"
                >
                  {{ t('swing.detailDpBlock') }} net {{ store.activeSetup.dark_pool_context.dp_block_net_vol.toLocaleString() }}
                </p>
              </div>
            </div>

            <!-- Flags row -->
            <div v-if="store.activeSetup.near_earnings || store.activeSetup.is_etf" class="flex gap-2">
              <span v-if="store.activeSetup.near_earnings" class="badge badge-amber">
                ⚡ {{ t('swing.flagEarnings') }}
              </span>
              <span v-if="store.activeSetup.is_etf" class="badge badge-blue">
                Ⅱ {{ t('swing.flagEtf') }}
              </span>
            </div>

            <!-- ── AI Deep-dive panel ──────────────────────────────── -->
            <div class="panel-glass-cyan rounded-xl overflow-hidden">

              <!-- AI header -->
              <div class="flex items-center justify-between px-4 py-3 border-b border-emerald-500/20">
                <div class="flex items-center gap-2">
                  <Bot class="w-4 h-4 text-emerald-400" />
                  <span class="text-sm font-semibold text-emerald-400 font-mono">
                    {{ t('swing.drawerTitle') }}
                  </span>
                  <span
                    v-if="store.tickerState === 'streaming'"
                    class="text-xs px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400 animate-pulse"
                  >{{ t('ai.stateBadgeStreaming') }}</span>
                  <span
                    v-else-if="store.tickerState === 'done'"
                    class="text-xs px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400"
                  >{{ t('ai.stateBadgeDone') }}</span>
                </div>

                <div class="flex items-center gap-1">
                  <!-- Locale toggle -->
                  <button
                    class="px-2 py-1 rounded text-xs font-mono transition-colors"
                    :class="store.aiLocale === 'en'
                      ? 'bg-emerald-500/20 text-emerald-400'
                      : 'text-gray-500 hover:text-gray-300'"
                    :disabled="store.tickerState === 'loading' || store.tickerState === 'streaming'"
                    @click="store.aiLocale = 'en'"
                  >EN</button>
                  <button
                    class="px-2 py-1 rounded text-xs font-mono transition-colors"
                    :class="store.aiLocale === 'pl'
                      ? 'bg-emerald-500/20 text-emerald-400'
                      : 'text-gray-500 hover:text-gray-300'"
                    :disabled="store.tickerState === 'loading' || store.tickerState === 'streaming'"
                    @click="store.aiLocale = 'pl'"
                  >PL</button>

                  <!-- Reset -->
                  <button
                    v-if="store.tickerState === 'done' || store.tickerState === 'error'"
                    class="ml-1 text-xs px-2 py-1 rounded text-gray-500 hover:text-gray-300 hover:bg-white/5 transition-colors"
                    @click="resetTicker"
                  >{{ t('ai.resetButton') }}</button>

                  <!-- Trigger -->
                  <button
                    class="ml-1 flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold
                           bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-400
                           border border-emerald-500/20
                           transition-all disabled:opacity-40 disabled:cursor-not-allowed"
                    :disabled="store.tickerState === 'loading' || store.tickerState === 'streaming'"
                    @click="runTicker"
                  >
                    <Loader2
                      v-if="store.tickerState === 'loading' || store.tickerState === 'streaming'"
                      class="w-3.5 h-3.5 animate-spin"
                    />
                    <Bot v-else class="w-3.5 h-3.5" />
                    {{
                      store.tickerState === 'loading' ? t('ai.buttonSending') :
                      store.tickerState === 'streaming' ? t('ai.buttonAnalysing') :
                      t('swing.drawerAnalyze')
                    }}
                  </button>
                </div>
              </div>

              <!-- AI body -->
              <div class="px-4 py-4">
                <!-- Idle -->
                <div v-if="store.tickerState === 'idle'" class="text-center py-4 text-gray-600 text-sm">
                  <Bot class="w-7 h-7 mx-auto mb-2 opacity-20" />
                  <p>{{ t('swing.drawerIdle') }}</p>
                </div>

                <!-- Error -->
                <div v-else-if="store.tickerState === 'error'" class="flex items-start gap-2">
                  <AlertCircle class="w-4 h-4 text-red-400 mt-0.5 shrink-0" />
                  <p class="text-xs text-red-400">{{ store.tickerError }}</p>
                </div>

                <!-- Streaming / done -->
                <div v-else>
                  <div
                    class="prose prose-invert prose-sm max-w-none
                           prose-headings:text-emerald-400 prose-headings:font-mono
                           prose-strong:text-white prose-code:text-emerald-400
                           prose-li:text-gray-300 prose-p:text-gray-300"
                    v-html="tickerHtml"
                  />
                  <span
                    v-if="store.tickerState === 'streaming'"
                    class="inline-block w-1.5 h-4 bg-emerald-400 ml-0.5 align-middle
                           animate-[blink_0.9s_step-end_infinite]"
                  />
                </div>
              </div>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>

  </div>
</template>
