<script setup lang="ts">
/**
 * AiPanel.vue — Manual-trigger AI interpretation panel powered by Claude Opus 4.6.
 *
 * Props:
 *   ticker         — Stock ticker symbol
 *   summaryJson    — Full JSON string from whale_pool_feed analysis
 *   rawLogs        — Complete terminal log lines (filtered server-side)
 *   runId          — Optional DB run_id to persist the interpretation
 *   volumeProfile  — Optional Dark Pool Volume Profile payload
 *                    (from /api/market/volume-profile/<ticker>).
 *                    When present, the POC and top concentration nodes are
 *                    injected into the Claude prompt so it can cross-reference
 *                    WHERE institutions traded against the CVD signals.
 *
 * localStorage cache:
 *   Keyed by `ticker_runId`. When a new runId is received (new analysis done),
 *   the panel auto-checks localStorage for a prior interpretation.
 *   If found → displayed immediately with a "Cached" badge + "Regenerate" button.
 *   After streaming → auto-saved so the next visit is instant.
 *
 * The locale toggle (EN/PL) controls the response language sent to Claude.
 */
import { ref, computed, watch } from 'vue'
import { marked } from 'marked'
import { useI18n } from 'vue-i18n'
import { Bot, Loader2, AlertCircle, CheckCircle2, Save } from 'lucide-vue-next'
import { useAnalysisStore } from '../stores/analysisStore'

const { t, locale } = useI18n()

// ── Volume Profile types ──────────────────────────────────────────────────────
interface VolumeProfileBar {
  price: number
  dp_size: number
  dp_premium: number
  dp_prints: number
  is_poc: boolean
}

export interface VolumeProfilePayload {
  ticker: string
  days: number
  bucket: number
  total_dp_size: number
  poc_price: number
  date_range: { from_date: string; to_date: string }
  bars: VolumeProfileBar[]
}

// ── Props ─────────────────────────────────────────────────────────────────────
const props = defineProps<{
  ticker: string
  summaryJson: string | null
  rawLogs: string[]
  runId?: number | null
  /** Latest date present in the whale lake (YYYY-MM-DD). Stored in cache so user can
   *  see whether the cached analysis used current or stale data. */
  lakeDataDate?: string | null
  /** Plain-text statistical table of the last ~20 sessions from the whale lake.
   *  Injected verbatim into the Claude prompt, never filtered, so the model can
   *  detect gradual trend shifts (e.g. declining dominance, CVD drift) that
   *  would be invisible in individual session alert lines. */
  historySnapshot?: string | null
  /** Dark Pool Volume Profile payload from /api/market/volume-profile/<ticker>.
   *  When present, POC and top concentration nodes are formatted and injected
   *  into the Claude prompt so the model can cross-reference WHERE institutions
   *  traded against the CVD directional signals. */
  volumeProfile?: VolumeProfilePayload | null
}>()

const store = useAnalysisStore()

// ── localStorage cache ────────────────────────────────────────────────────────

interface AiCacheEntry {
  text: string
  generated_at: string   // ISO timestamp
  ticker: string
  run_id: number
  /** Latest date in whale lake at the time this analysis was generated (YYYY-MM-DD). */
  lake_data_date?: string | null
}

const _AI_CACHE_LS_KEY = 'flowradar_whale_ai'
const _AI_CACHE_MAX_ENTRIES = 50

function _loadCache(): Record<string, AiCacheEntry> {
  try {
    const raw = localStorage.getItem(_AI_CACHE_LS_KEY)
    return raw ? JSON.parse(raw) : {}
  } catch {
    return {}
  }
}

function _persistCache(cache: Record<string, AiCacheEntry>): void {
  try {
    localStorage.setItem(_AI_CACHE_LS_KEY, JSON.stringify(cache))
  } catch { /* quota exceeded — silently ignore */ }
}

/** Cache is keyed by ticker only so results persist across re-runs and ticker switches. */
function _cacheKey(ticker: string): string {
  return ticker.toUpperCase()
}

function _getFromCache(ticker: string): AiCacheEntry | null {
  return _loadCache()[_cacheKey(ticker)] ?? null
}

function _saveToCache(ticker: string, runId: number, text: string, lakeDataDate: string | null | undefined): void {
  const cache = _loadCache()
  const key = _cacheKey(ticker)
  cache[key] = {
    text,
    generated_at: new Date().toISOString(),
    ticker,
    run_id: runId,
    lake_data_date: lakeDataDate ?? null,
  }

  const entries = Object.entries(cache)
  if (entries.length > _AI_CACHE_MAX_ENTRIES) {
    entries.sort((a, b) =>
      new Date(b[1].generated_at).getTime() - new Date(a[1].generated_at).getTime()
    )
    _persistCache(Object.fromEntries(entries.slice(0, _AI_CACHE_MAX_ENTRIES)))
  } else {
    _persistCache(cache)
  }
}

function _deleteFromCache(ticker: string): void {
  const cache = _loadCache()
  delete cache[_cacheKey(ticker)]
  _persistCache(cache)
}

// ── State machine ─────────────────────────────────────────────────────────────
type PanelState = 'idle' | 'loading' | 'streaming' | 'done' | 'error'
const state = ref<PanelState>('idle')
const savingState = ref<'idle' | 'saving' | 'saved'>('idle')

/** ISO timestamp when the displayed text came from localStorage cache; null = live/unsaved */
const cachedAt = ref<string | null>(null)
/** Latest lake date (YYYY-MM-DD) that was stored when the cached analysis was generated. */
const cachedLakeDataDate = ref<string | null>(null)

const aiLocale = ref<'en' | 'pl'>(locale.value === 'pl' ? 'pl' : 'en')
const streamedText = ref('')

const renderedHtml = computed(() => {
  if (!streamedText.value) return ''
  return marked.parse(streamedText.value) as string
})

/** Human-readable datetime of the cached analysis, locale-aware. */
const formattedCachedAt = computed(() => {
  if (!cachedAt.value) return ''
  try {
    const d = new Date(cachedAt.value)
    return d.toLocaleString(locale.value === 'pl' ? 'pl-PL' : 'en-US', {
      year: 'numeric', month: 'short', day: 'numeric',
      hour: '2-digit', minute: '2-digit',
    })
  } catch {
    return cachedAt.value.slice(0, 16).replace('T', ' ')
  }
})

const canAnalyze = computed(() =>
  !!props.summaryJson && props.ticker && state.value !== 'loading' && state.value !== 'streaming'
)

// ── Auto-load cache when a new analysis run completes ────────────────────────
watch(
  () => [props.ticker, props.runId] as const,
  ([ticker, runId]) => {
    // runId cleared → new analysis starting; reset panel so stale content doesn't show
    if (!runId) {
      streamedText.value = ''
      state.value = 'idle'
      cachedAt.value = null
      cachedLakeDataDate.value = null
      savingState.value = 'idle'
      store.clearAiInterpretation()
      return
    }
    if (!ticker) return
    // Look up cache by ticker only — persists across different runIds for the same ticker
    const cached = _getFromCache(ticker)
    if (cached) {
      streamedText.value = cached.text
      store.aiInterpretation = cached.text
      state.value = 'done'
      cachedAt.value = cached.generated_at
      cachedLakeDataDate.value = cached.lake_data_date ?? null
    }
    // No cache found → panel stays idle (already reset when runId went null)
  },
  { immediate: true },
)


// ── Core streaming logic ──────────────────────────────────────────────────────
async function runAnalysis() {
  if (!canAnalyze.value) return

  state.value = 'loading'
  streamedText.value = ''
  cachedAt.value = null
  store.clearAiInterpretation()
  savingState.value = 'idle'

  try {
    const response = await fetch('/api/ai/interpret', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        ticker: props.ticker,
        summary_json: props.summaryJson,
        raw_logs: props.rawLogs,
        locale: aiLocale.value,
        history_snapshot: props.historySnapshot ?? null,
        volume_profile: props.volumeProfile ?? null,
      }),
    })

    if (!response.ok) {
      store.aiError = `HTTP ${response.status}: ${response.statusText}`
      state.value = 'error'
      return
    }

    const reader = response.body!.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    let currentEvent = 'chunk'
    state.value = 'streaming'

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
            try {
              streamedText.value += JSON.parse(raw)
            } catch {
              streamedText.value += raw
            }
            store.aiInterpretation = streamedText.value
          } else if (currentEvent === 'done') {
            state.value = 'done'
          } else if (currentEvent === 'error') {
            store.aiError = raw
            state.value = 'error'
          }
        } else if (trimmed === '') {
          currentEvent = 'chunk'
        }
      }
    }

    if (state.value === 'streaming') state.value = 'done'

    // Auto-save to localStorage cache once streaming is complete
    if (state.value === 'done' && props.ticker && streamedText.value) {
      _saveToCache(props.ticker, props.runId ?? 0, streamedText.value, props.lakeDataDate)
      cachedAt.value = new Date().toISOString()
      cachedLakeDataDate.value = props.lakeDataDate ?? null
    }

  } catch (err: unknown) {
    store.aiError = err instanceof Error ? err.message : String(err)
    state.value = 'error'
  }
}

// ── Regenerate — clears cache entry then re-runs ──────────────────────────────
function regenerate() {
  if (props.ticker) _deleteFromCache(props.ticker)
  state.value = 'idle'
  streamedText.value = ''
  cachedAt.value = null
  cachedLakeDataDate.value = null
  store.clearAiInterpretation()
  savingState.value = 'idle'
  runAnalysis()
}

// ── Save to DB ────────────────────────────────────────────────────────────────
async function saveInterpretation() {
  if (!props.runId || !streamedText.value || savingState.value !== 'idle') return

  savingState.value = 'saving'
  try {
    const res = await fetch(`/api/ai/save/${props.runId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ai_interpretation: streamedText.value }),
    })
    if (!res.ok) { savingState.value = 'idle'; return }
    savingState.value = 'saved'
  } catch {
    savingState.value = 'idle'
  }
}

function reset() {
  state.value = 'idle'
  streamedText.value = ''
  cachedAt.value = null
  cachedLakeDataDate.value = null
  store.clearAiInterpretation()
  savingState.value = 'idle'
}
</script>

<template>
  <div class="panel-glass-cyan rounded-xl overflow-hidden">

    <!-- Header bar -->
    <div class="flex items-center justify-between px-4 py-3 border-b border-border-subtle">
      <div class="flex items-center gap-2">
        <Bot class="w-4 h-4 text-accent-cyan" />
        <span class="text-sm font-semibold text-accent-cyan font-mono tracking-wide">
          {{ t('ai.panelTitle') }}
        </span>
        <!-- State badges -->
        <span
          v-if="state === 'streaming'"
          class="text-xs px-2 py-0.5 rounded-full bg-accent-cyan/15 text-accent-cyan animate-pulse"
        >{{ t('ai.stateBadgeStreaming') }}</span>
        <span
          v-else-if="state === 'done' && cachedAt"
          class="text-xs px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-400 cursor-default"
          :title="t('ai.cachedAt', { date: formattedCachedAt })"
        >
          💾 {{ t('ai.cachedBadge') }} · {{ formattedCachedAt }}<template v-if="cachedLakeDataDate"> · {{ t('ai.dataFromLabel') }}: {{ cachedLakeDataDate }}</template>
        </span>
        <span
          v-else-if="state === 'done' && !cachedAt"
          class="text-xs px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400"
        >{{ t('ai.stateBadgeDone') }}</span>
        <span
          v-else-if="state === 'error'"
          class="text-xs px-2 py-0.5 rounded-full bg-red-500/15 text-red-400"
        >{{ t('ai.stateBadgeError') }}</span>
      </div>

      <!-- Action buttons -->
      <div class="flex items-center gap-2">

        <!-- Language toggle — always visible -->
        <div class="flex items-center gap-1 text-xs text-gray-500 mr-1">
          <span class="hidden sm:inline opacity-60">{{ t('ai.langHint') }}:</span>
          <button
            class="px-2 py-1 rounded-lg transition-colors font-mono"
            :class="aiLocale === 'en'
              ? 'bg-accent-cyan/20 text-accent-cyan'
              : 'text-gray-500 hover:text-gray-300 hover:bg-white/5'"
            :disabled="state === 'loading' || state === 'streaming'"
            @click="aiLocale = 'en'"
          >{{ t('ai.langToggleEn') }}</button>
          <button
            class="px-2 py-1 rounded-lg transition-colors font-mono"
            :class="aiLocale === 'pl'
              ? 'bg-accent-cyan/20 text-accent-cyan'
              : 'text-gray-500 hover:text-gray-300 hover:bg-white/5'"
            :disabled="state === 'loading' || state === 'streaming'"
            @click="aiLocale = 'pl'"
          >{{ t('ai.langTogglePl') }}</button>
        </div>

        <!-- Save to DB — shown after done and run_id present -->
        <button
          v-if="state === 'done' && runId"
          class="flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg
                 bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-400
                 transition-colors disabled:opacity-40"
          :disabled="savingState === 'saving' || savingState === 'saved'"
          @click="saveInterpretation"
        >
          <CheckCircle2 v-if="savingState === 'saved'" class="w-3.5 h-3.5" />
          <Loader2 v-else-if="savingState === 'saving'" class="w-3.5 h-3.5 animate-spin" />
          <Save v-else class="w-3.5 h-3.5" />
          <span>{{
            savingState === 'saved' ? t('ai.savedButton') :
            savingState === 'saving' ? t('ai.savingButton') :
            t('ai.saveButton')
          }}</span>
        </button>

        <!-- Regenerate — shown when displaying a cached result -->
        <button
          v-if="state === 'done' && cachedAt"
          class="text-xs px-2 py-1.5 rounded-lg text-amber-500 hover:text-amber-300
                 hover:bg-amber-500/10 transition-colors"
          :title="t('ai.cachedAt', { date: formattedCachedAt })"
          @click="regenerate"
        >{{ t('ai.regenerate') }}</button>

        <!-- Reset — shown when done (not cached) or error -->
        <button
          v-else-if="(state === 'done' && !cachedAt) || state === 'error'"
          class="text-xs px-2 py-1.5 rounded-lg text-gray-500 hover:text-gray-300
                 hover:bg-white/5 transition-colors"
          @click="reset"
        >{{ t('ai.resetButton') }}</button>

        <!-- Main trigger button -->
        <button
          class="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold
                 bg-accent-cyan/15 hover:bg-accent-cyan/25 text-accent-cyan
                 border border-accent-cyan/20 hover:border-accent-cyan/40
                 transition-all disabled:opacity-40 disabled:cursor-not-allowed"
          :disabled="!canAnalyze"
          @click="runAnalysis"
        >
          <Loader2
            v-if="state === 'loading' || state === 'streaming'"
            class="w-4 h-4 animate-spin"
          />
          <Bot v-else class="w-4 h-4" />
          <span>{{
            state === 'loading' ? t('ai.buttonSending') :
            state === 'streaming' ? t('ai.buttonAnalysing') :
            t('ai.buttonIdle')
          }}</span>
        </button>
      </div>
    </div>

    <!-- Empty state — waiting for analysis -->
    <div
      v-if="state === 'idle' && !summaryJson"
      class="px-6 py-8 text-center text-gray-500 text-sm"
    >
      <Bot class="w-8 h-8 mx-auto mb-3 opacity-20" />
      <p>{{ t('ai.emptyNoAnalysis') }}</p>
    </div>

    <!-- Ready to analyze -->
    <div
      v-else-if="state === 'idle' && summaryJson"
      class="px-6 py-6 text-center text-gray-400 text-sm"
    >
      <Bot class="w-8 h-8 mx-auto mb-3 text-accent-cyan/30" />
      <p class="text-gray-300 font-medium mb-1">
        {{ t('ai.emptyReady') }} <span class="text-accent-cyan font-mono">{{ ticker }}</span>
      </p>
      <p class="text-xs text-gray-500">{{ t('ai.emptyReadyHint') }}</p>
    </div>

    <!-- Error state -->
    <div v-else-if="state === 'error'" class="px-5 py-4 flex items-start gap-3">
      <AlertCircle class="w-5 h-5 text-red-400 mt-0.5 shrink-0" />
      <div>
        <p class="text-sm font-semibold text-red-400">{{ t('ai.errorTitle') }}</p>
        <p class="text-xs text-gray-400 mt-1">{{ store.aiError }}</p>
      </div>
    </div>

    <!-- Streaming / done — rendered markdown -->
    <div
      v-else-if="state === 'streaming' || state === 'done'"
      class="px-5 py-4"
    >
      <!-- Date banner — shown for cached results so user sees when it was generated -->
      <div
        v-if="cachedAt && state === 'done'"
        class="mb-3 pb-2 border-b border-amber-500/15 flex items-center flex-wrap gap-x-1.5 gap-y-1 text-xs text-amber-400/80"
      >
        <span>📅</span>
        <span>{{ t('ai.generatedLabel') }}:</span>
        <strong class="text-amber-400 font-mono">{{ formattedCachedAt }}</strong>
        <template v-if="cachedLakeDataDate">
          <span class="opacity-40 mx-0.5">·</span>
          <span>📊 {{ t('ai.dataFromLabel') }}:</span>
          <strong class="text-amber-400 font-mono">{{ cachedLakeDataDate }}</strong>
        </template>
      </div>
      <div
        class="prose prose-invert prose-sm max-w-none
               prose-headings:text-accent-cyan prose-headings:font-mono
               prose-strong:text-white prose-code:text-accent-cyan
               prose-li:text-gray-300 prose-p:text-gray-300
               prose-a:text-accent-cyan"
        v-html="renderedHtml"
      />
      <span
        v-if="state === 'streaming'"
        class="inline-block w-1.5 h-4 bg-accent-cyan ml-0.5 align-middle
               animate-[blink_0.9s_step-end_infinite]"
      />
    </div>

  </div>
</template>
