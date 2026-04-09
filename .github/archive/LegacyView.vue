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
import { applyMoodColor } from '../composables/useMoodColor'
import { RefreshCw, FlaskConical, CheckCircle } from 'lucide-vue-next'

const { t } = useI18n()
const store = useAnalysisStore()
const readinessStore = useDataReadinessStore()

let _analysisTicker = ''

const refreshing = ref(false)
const refreshDone = ref(false)
const toastVisible = ref(false)
const toastSummaryJson = ref<string | null>(null)
const toastChartUrl = ref<string | null>(null)
const chartRef = ref<HTMLElement | null>(null)

async function handleRefresh() {
  refreshing.value = true
  refreshDone.value = false
  await store.fetchLakeStatus()
  refreshing.value = false
  refreshDone.value = true
  setTimeout(() => { refreshDone.value = false }, 2000)
}

function scrollToChart() {
  chartRef.value?.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

function runAnalysis(ticker: string, minDom: number) {
  store.clearLegacyLogs()
  store.legacyChartUrl = null
  store.legacyRunning = true
  toastVisible.value = false
  _analysisTicker = ticker

  const url = `/api/analysis/run/legacy?ticker=${encodeURIComponent(ticker)}&min_dom=${minDom}`
  const es = new EventSource(url)

  es.addEventListener('log', (e: MessageEvent) => { store.legacyLogs.push(e.data) })
  es.addEventListener('done', (e: MessageEvent) => {
    try {
      const p = JSON.parse(e.data)
      if (p.chart_url) store.legacyChartUrl = p.chart_url
      if (p.summary_json) toastSummaryJson.value = p.summary_json
      toastChartUrl.value = p.chart_url ?? null
      const regime = p.summary_json ? (JSON.parse(p.summary_json).regime ?? '') : (p.regime ?? '')
      if (regime) applyMoodColor(regime)
    } catch {}
    store.legacyRunning = false
    es.close()
    store.fetchLakeStatus()
    toastVisible.value = true
  })
  es.addEventListener('error', (e: MessageEvent) => {
    store.legacyLogs.push(`❌ Error: ${e.data}`)
    store.legacyRunning = false
    es.close()
  })
  es.onerror = () => { store.legacyRunning = false; es.close() }
}

function handleUpload(file: File) {
  store.clearLegacyUploadLogs()
  store.legacyUploading = true

  const form = new FormData()
  form.append('file', file)

  fetch('/api/lake/upload/legacy', { method: 'POST', body: form })
    .then(async (res) => {
      if (!res.ok) {
        store.legacyUploadLogs.push(`❌ Upload error: HTTP ${res.status}`)
        return
      }
      const reader = res.body!.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let currentEvent = 'log'

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })

        // Line-by-line SSE parser — robust against Vite proxy chunking
        const lines = buffer.split('\n')
        buffer = lines.pop() ?? ''

        for (const line of lines) {
          const trimmed = line.trimEnd()
          if (trimmed.startsWith('event:')) {
            currentEvent = trimmed.slice(6).trim()
          } else if (trimmed.startsWith('data:')) {
            const dataLine = trimmed.slice(5).trim()
            if (!dataLine) continue

            if (currentEvent === 'integrity') {
              store.legacyIntegrityMessages.push(dataLine)
              if (
                dataLine.includes('ALL checks PASSED') ||
                dataLine.includes('✅ All lake integrity') ||
                dataLine.includes('✅ Integrity: ALL')
              ) {
                store.legacyIntegrityPassed = true
              } else if (
                dataLine.includes('SOME checks FAILED') ||
                dataLine.includes('SOME checks failed') ||
                (dataLine.includes('❌') && dataLine.includes('Integrity'))
              ) {
                store.legacyIntegrityPassed = false
              }
            } else if (currentEvent === 'done') {
              store.legacyUploadLogs.push(dataLine)
              if (store.legacyIntegrityPassed === null && store.legacyIntegrityMessages.length > 0) {
                store.legacyIntegrityPassed = true
              }
            } else if (currentEvent === 'error') {
              store.legacyUploadLogs.push(`❌ ${dataLine}`)
            } else {
              store.legacyUploadLogs.push(dataLine)
            }
          } else if (trimmed === '') {
            currentEvent = 'log'
          }
        }
      }
    })
    .catch((err) => {
      store.legacyUploadLogs.push(`❌ Upload failed: ${err}`)
    })
    .finally(() => {
      store.legacyUploading = false
      store.fetchLakeStatus()
      readinessStore.fetchReadiness()
    })
}

onMounted(handleRefresh)
</script>

<template>
  <div class="space-y-6">

    <!-- Toast -->
    <AnalysisToast
      v-if="toastVisible"
      :ticker="_analysisTicker"
      mode="legacy"
      :summary-json="toastSummaryJson"
      :chart-url="toastChartUrl"
      @close="toastVisible = false"
      @view-chart="scrollToChart"
    />

    <!-- Hero header -->
    <HeroHeader mode="legacy" :ticker="_analysisTicker || undefined" :running="store.legacyRunning" />

    <!-- Refresh button -->
    <div class="flex justify-end -mt-4">
      <button class="btn-secondary px-3 py-2 text-xs gap-1.5" :disabled="refreshing" @click="handleRefresh">
        <CheckCircle v-if="refreshDone" class="w-3.5 h-3.5 text-emerald-400" />
        <RefreshCw v-else class="w-3.5 h-3.5" :class="refreshing ? 'animate-spin' : ''" />
        <span>{{ refreshDone ? t('common.updated') : refreshing ? t('common.refreshing') : t('common.refreshLake') }}</span>
      </button>
    </div>

    <!-- Disclaimer -->
    <div class="flex items-start gap-3 px-4 py-3 rounded-lg bg-purple-900/20 border border-purple-700/30">
      <FlaskConical class="w-4 h-4 text-purple-400 shrink-0 mt-0.5" />
      <p class="text-xs text-purple-300">{{ t('legacy.disclaimer') }}</p>
    </div>

    <!-- Lake status -->
    <LakeStatus
      v-if="store.lakeStatus"
      :main-sessions="store.lakeStatus.main.sessions"
      :legacy-sessions="store.lakeStatus.legacy.sessions"
    />

    <!-- Form + Upload — glassmorphism purple -->
    <div class="grid grid-cols-1 lg:grid-cols-5 gap-4">
      <div class="lg:col-span-3 panel-glass-purple">
        <AnalysisForm mode="legacy" :loading="store.legacyRunning" @run="runAnalysis" />
      </div>
      <div class="lg:col-span-2">
        <CsvUpload mode="legacy" :loading="store.legacyUploading" @upload="handleUpload" />
      </div>
    </div>

    <!-- Upload logs -->
    <div v-if="store.legacyUploadLogs.length > 0">
      <LiveTerminal :lines="store.legacyUploadLogs" :title="t('upload.terminalTitleLegacy')" height="160px" />
    </div>

    <!-- Integrity check results -->
    <IntegrityPanel
      v-if="store.legacyIntegrityMessages.length > 0 || store.legacyUploading"
      :passed="store.legacyUploading && store.legacyIntegrityMessages.length === 0 ? null : store.legacyIntegrityPassed"
      :messages="store.legacyIntegrityMessages"
      mode="legacy"
    />

    <!-- Analysis terminal -->
    <LiveTerminal :lines="store.legacyLogs" :title="t('legacy.terminalTitle')" height="420px" />

    <!-- Chart -->
    <div ref="chartRef">
      <ChartDisplay :chart-url="store.legacyChartUrl" :ticker="_analysisTicker || undefined" mode="legacy" :summary-json="toastSummaryJson" />
    </div>

  </div>
</template>
