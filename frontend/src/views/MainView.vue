<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useAnalysisStore } from '../stores/analysisStore'
import { useDataReadinessStore } from '../stores/dataReadinessStore'
import AnalysisForm from '../components/AnalysisForm.vue'
import CsvUpload from '../components/CsvUpload.vue'
import LiveTerminal from '../components/LiveTerminal.vue'
import ChartDisplay from '../components/ChartDisplay.vue'
import LakeStatus from '../components/LakeStatus.vue'
import AnalysisToast from '../components/AnalysisToast.vue'
import HeroHeader from '../components/HeroHeader.vue'
import IntegrityPanel from '../components/IntegrityPanel.vue'
import WatchlistPanel from '../components/WatchlistPanel.vue'
import AiPanel, { type VolumeProfilePayload } from '../components/AiPanel.vue'
import { applyMoodColor } from '../composables/useMoodColor'
import { RefreshCw, CheckCircle } from 'lucide-vue-next'

const { t } = useI18n()
const store = useAnalysisStore()
const readinessStore = useDataReadinessStore()

let _analysisTicker = ''

const refreshing = ref(false)
const refreshDone = ref(false)

// Toast state
const toastVisible = ref(false)
const toastSummaryJson = ref<string | null>(null)
const toastChartUrl = ref<string | null>(null)
const chartRef = ref<HTMLElement | null>(null)
const currentRunId = ref<number | null>(null)
const currentHistorySnapshot = ref<string | null>(null)
const currentVolumeProfile = ref<VolumeProfilePayload | null>(null)

async function handleRefresh() {
  refreshing.value = true
  refreshDone.value = false
  await store.fetchLakeStatus()
  refreshing.value = false
  refreshDone.value = true
  setTimeout(() => { refreshDone.value = false }, 2000)
}

function runAnalysis(ticker: string, minDom: number, forceMinDom: boolean) {
  store.clearMainLogs()
  store.mainChartUrl = null
  store.mainRunning = true
  toastVisible.value = false
  toastSummaryJson.value = null
  currentRunId.value = null
  currentHistorySnapshot.value = null
  currentVolumeProfile.value = null
  store.clearAiInterpretation()
  _analysisTicker = ticker

  const url = `/api/analysis/run/main?ticker=${encodeURIComponent(ticker)}&min_dom=${minDom}&force_min_dom=${forceMinDom ? '1' : '0'}`
  const es = new EventSource(url)

  es.addEventListener('log', (e: MessageEvent) => {
    store.mainLogs.push(e.data)
  })
  es.addEventListener('done', (e: MessageEvent) => {
    try {
      const p = JSON.parse(e.data)
      if (p.chart_url) store.mainChartUrl = p.chart_url
      if (p.run_id) currentRunId.value = p.run_id
      if (p.summary_json) toastSummaryJson.value = p.summary_json
      else if (p.ticker) toastSummaryJson.value = JSON.stringify({ regime: p.regime ?? '', dp_total_vol: 0 })
      if (p.history_snapshot) currentHistorySnapshot.value = p.history_snapshot
      toastChartUrl.value = p.chart_url ?? null
      // Mood color — tło strony pulsuje kolorem reżimu
      const regime = p.summary_json ? (JSON.parse(p.summary_json).regime ?? '') : (p.regime ?? '')
      if (regime) applyMoodColor(regime)
      // Fetch volume profile silently — enriches the AI prompt with WHERE institutions traded
      fetchVolumeProfile(ticker)
    } catch {}
    store.mainRunning = false
    es.close()
    store.fetchLakeStatus()
    toastVisible.value = true
  })
  es.addEventListener('error', (e: MessageEvent) => {
    store.mainLogs.push(`❌ Error: ${e.data}`)
    store.mainRunning = false
    es.close()
  })
  es.onerror = () => {
    store.mainRunning = false
    es.close()
  }
}

/**
 * Fetches the Dark Pool Volume Profile for the given ticker (last 30 days, $1 buckets).
 * Result is stored in currentVolumeProfile and passed to AiPanel as a prop so it can
 * be injected into the Claude prompt at analysis time.
 * Failures are silent — AI analysis still works without VP data.
 */
async function fetchVolumeProfile(ticker: string): Promise<void> {
  try {
    const res = await fetch(
      `/api/market/volume-profile/${encodeURIComponent(ticker)}?days=30&bucket=1.0`
    )
    if (res.ok) {
      currentVolumeProfile.value = await res.json()
    }
  } catch {
    // Non-critical — AI works without VP data
    currentVolumeProfile.value = null
  }
}

function handleUpload(file: File) {
  store.clearMainUploadLogs()
  store.mainUploading = true

  const form = new FormData()
  form.append('file', file)

  fetch('/api/lake/upload/main', { method: 'POST', body: form })
    .then(async (res) => {
      if (!res.ok) {
        store.mainUploadLogs.push(`❌ Upload error: HTTP ${res.status}`)
        return
      }
      const reader = res.body!.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      // SSE line-by-line parser — robust against Vite proxy chunking
      let currentEvent = 'log'

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })

        // Process all complete lines in buffer
        const lines = buffer.split('\n')
        buffer = lines.pop() ?? ''  // keep incomplete last line

        for (const line of lines) {
          const trimmed = line.trimEnd()
          if (trimmed.startsWith('event:')) {
            currentEvent = trimmed.slice(6).trim()
          } else if (trimmed.startsWith('data:')) {
            const dataLine = trimmed.slice(5).trim()
            if (!dataLine) continue

            if (currentEvent === 'integrity') {
              store.mainIntegrityMessages.push(dataLine)
              if (
                dataLine.includes('ALL checks PASSED') ||
                dataLine.includes('✅ All lake integrity') ||
                dataLine.includes('✅ Integrity: ALL')
              ) {
                store.mainIntegrityPassed = true
              } else if (
                dataLine.includes('SOME checks FAILED') ||
                dataLine.includes('SOME checks failed') ||
                (dataLine.includes('❌') && dataLine.includes('Integrity'))
              ) {
                store.mainIntegrityPassed = false
              }
            } else if (currentEvent === 'done') {
              store.mainUploadLogs.push(dataLine)
              if (store.mainIntegrityPassed === null && store.mainIntegrityMessages.length > 0) {
                store.mainIntegrityPassed = true
              }
            } else if (currentEvent === 'error') {
              store.mainUploadLogs.push(`❌ ${dataLine}`)
            } else {
              // 'log' or unknown — push to upload terminal
              store.mainUploadLogs.push(dataLine)
            }
          } else if (trimmed === '') {
            // Empty line = end of SSE event block, reset event type
            currentEvent = 'log'
          }
        }
      }
    })
    .catch((err) => {
      store.mainUploadLogs.push(`❌ Upload failed: ${err}`)
    })
    .finally(() => {
      store.mainUploading = false
      store.fetchLakeStatus()
      readinessStore.fetchReadiness()
    })
}

function scrollToChart() {
  chartRef.value?.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

onMounted(handleRefresh)
</script>

<template>
  <div class="space-y-6">

    <!-- Toast notification -->
    <AnalysisToast
      v-if="toastVisible"
      :ticker="_analysisTicker"
      mode="main"
      :summary-json="toastSummaryJson"
      :chart-url="toastChartUrl"
      @close="toastVisible = false"
      @view-chart="scrollToChart"
    />

    <!-- Hero header -->
    <HeroHeader :ticker="_analysisTicker || undefined" :running="store.mainRunning" />

    <!-- Refresh button -->
    <div class="flex justify-end -mt-4">
      <button class="btn-secondary px-3 py-2 text-xs gap-1.5" :disabled="refreshing" @click="handleRefresh">
        <CheckCircle v-if="refreshDone" class="w-3.5 h-3.5 text-emerald-400" />
        <RefreshCw v-else class="w-3.5 h-3.5" :class="refreshing ? 'animate-spin' : ''" />
        <span>{{ refreshDone ? t('common.updated') : refreshing ? t('common.refreshing') : t('common.refreshLake') }}</span>
      </button>
    </div>

    <!-- Lake status -->
    <LakeStatus
      v-if="store.lakeStatus"
      :main-sessions="store.lakeStatus.main.sessions"
    />

    <!-- Watchlist -->
    <WatchlistPanel @run="(sym) => runAnalysis(sym, 15, false)" />

    <!-- Form + Upload — glassmorphism -->
    <div class="grid grid-cols-1 lg:grid-cols-5 gap-4">
      <div class="lg:col-span-3 panel-glass-cyan">
        <AnalysisForm mode="main" :loading="store.mainRunning" @run="runAnalysis" />
      </div>
      <div class="lg:col-span-2 panel-holo rounded-xl">
        <CsvUpload mode="main" :loading="store.mainUploading" @upload="handleUpload" />
      </div>
    </div>

    <!-- Upload terminal -->
    <div v-if="store.mainUploadLogs.length > 0">
      <LiveTerminal :lines="store.mainUploadLogs" :title="t('upload.terminalTitleMain')" height="160px" />
    </div>

    <!-- Integrity check results — shown during and after upload -->
    <IntegrityPanel
      v-if="store.mainIntegrityMessages.length > 0 || store.mainUploading"
      :passed="store.mainUploading && store.mainIntegrityMessages.length === 0 ? null : store.mainIntegrityPassed"
      :messages="store.mainIntegrityMessages"
      mode="main"
    />

    <!-- Analysis terminal -->
    <LiveTerminal :lines="store.mainLogs" :title="t('main.terminalTitle')" height="420px" />

    <!-- Chart -->
    <div ref="chartRef">
      <ChartDisplay :chart-url="store.mainChartUrl" :ticker="_analysisTicker || undefined" mode="main" :summary-json="toastSummaryJson" />
    </div>

    <!-- AI Interpretation Panel -->
    <AiPanel
      :ticker="_analysisTicker || ''"
      :summary-json="toastSummaryJson"
      :raw-logs="store.mainLogs"
      :run-id="currentRunId"
      :lake-data-date="store.lakeStatus?.main?.latest_date ?? null"
      :history-snapshot="currentHistorySnapshot"
      :volume-profile="currentVolumeProfile"
    />

  </div>
</template>
