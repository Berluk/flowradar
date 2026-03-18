<script setup lang="ts">
/**
 * AiPanel.vue — Manual-trigger AI interpretation panel powered by Gemini 3.1 Pro.
 *
 * Props:
 *   ticker      — Stock ticker symbol
 *   summaryJson — Full JSON string from whale_pool_feed analysis
 *   rawLogs     — Complete terminal log lines (filtered server-side)
 *   runId       — Optional DB run_id to persist the interpretation
 *
 * The locale toggle (EN/PL) controls the response language sent to Gemini.
 * The request is always sent in English; 'pl' appends a translation instruction.
 *
 * States: idle → loading → streaming → done | error
 */
import { ref, computed } from 'vue'
import { marked } from 'marked'
import { useI18n } from 'vue-i18n'
import { Bot, Loader2, AlertCircle, CheckCircle2, Save } from 'lucide-vue-next'
import { useAnalysisStore } from '../stores/analysisStore'

const { t, locale } = useI18n()

const props = defineProps<{
  ticker: string
  summaryJson: string | null
  rawLogs: string[]
  runId?: number | null
}>()

const store = useAnalysisStore()

// ── State machine ─────────────────────────────────────────────────────────────
type PanelState = 'idle' | 'loading' | 'streaming' | 'done' | 'error'
const state = ref<PanelState>('idle')
const savingState = ref<'idle' | 'saving' | 'saved'>('idle')

// Locale for the AI response — mirrors the app locale but can be toggled
// independently so the user can read the response in PL while the app is in EN.
const aiLocale = ref<'en' | 'pl'>(locale.value === 'pl' ? 'pl' : 'en')

// Accumulated streamed text
const streamedText = ref('')

const renderedHtml = computed(() => {
  if (!streamedText.value) return ''
  return marked.parse(streamedText.value) as string
})

const canAnalyze = computed(() =>
  !!props.summaryJson && props.ticker && state.value !== 'loading' && state.value !== 'streaming'
)

// ── Core streaming logic ──────────────────────────────────────────────────────
async function runAnalysis() {
  if (!canAnalyze.value) return

  state.value = 'loading'
  streamedText.value = ''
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
            // Chunks are JSON-encoded to safely transport embedded newlines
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

  } catch (err: unknown) {
    store.aiError = err instanceof Error ? err.message : String(err)
    state.value = 'error'
  }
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
    if (!res.ok) {
      savingState.value = 'idle'
      return
    }
    savingState.value = 'saved'
  } catch {
    savingState.value = 'idle'
  }
}

function reset() {
  state.value = 'idle'
  streamedText.value = ''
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
        <!-- State badge -->
        <span
          v-if="state === 'streaming'"
          class="text-xs px-2 py-0.5 rounded-full bg-accent-cyan/15 text-accent-cyan animate-pulse"
        >{{ t('ai.stateBadgeStreaming') }}</span>
        <span
          v-else-if="state === 'done'"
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

        <!-- Save button — shown after streaming done and run_id present -->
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

        <!-- Reset button -->
        <button
          v-if="state === 'done' || state === 'error'"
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

