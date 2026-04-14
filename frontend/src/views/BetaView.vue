<script setup lang="ts">
import { onMounted, ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { useBetaStore } from '../stores/betaStore'
import { useDataReadinessStore } from '../stores/dataReadinessStore'
import AnalysisForm from '../components/AnalysisForm.vue'
import CsvUpload from '../components/CsvUpload.vue'
import LiveTerminal from '../components/LiveTerminal.vue'
import ChartDisplay from '../components/ChartDisplay.vue'
import { RefreshCw, CheckCircle, FlaskConical, ShieldCheck, ShieldAlert, BarChart3, GitCompare, AlertTriangle, CheckCircle2 } from 'lucide-vue-next'

const { t, locale } = useI18n()
const store = useBetaStore()
const readinessStore = useDataReadinessStore()

let _analysisTicker = ''

const refreshing = ref(false)
const refreshDone = ref(false)
const chartRef = ref<HTMLElement | null>(null)
const auditExpanded = ref(false)
const validatorExpanded = ref(false)
const compareExpanded = ref(false)
const compareData = ref<any>(null)
const compareLoading = ref(false)

// Parsed audit data from last analysis
const auditData = computed(() => {
  if (!store.lastAuditJson) return null
  try { return JSON.parse(store.lastAuditJson) } catch { return null }
})

// Parsed validator results
const validatorRows = computed(() => {
  if (!store.validatorResultJson) return []
  try { return JSON.parse(store.validatorResultJson) } catch { return [] }
})

async function fetchCompare(ticker: string) {
  compareLoading.value = true
  compareData.value = null
  try {
    const res = await fetch(`/api/analysis/beta/compare?ticker=${encodeURIComponent(ticker)}`)
    if (res.ok) {
      compareData.value = await res.json()
      compareExpanded.value = true
    }
  } catch {}
  compareLoading.value = false
}

async function handleRefresh() {
  refreshing.value = true
  refreshDone.value = false
  await store.fetchBetaLakeStatus()
  refreshing.value = false
  refreshDone.value = true
  setTimeout(() => { refreshDone.value = false }, 2000)
}

function runAnalysis(ticker: string, minDom: number, forceMinDom: boolean) {
  store.clearLogs()
  store.betaChartUrl = null
  store.betaRunning = true
  store.lastAuditJson = null
  compareData.value = null
  _analysisTicker = ticker

  const url = `/api/analysis/beta/run?ticker=${encodeURIComponent(ticker)}&min_dom=${minDom}&force_min_dom=${forceMinDom ? '1' : '0'}&lang=${locale.value}`
  const es = new EventSource(url)

  es.addEventListener('log', (e: MessageEvent) => {
    store.betaLogs.push(e.data)
  })
  es.addEventListener('done', (e: MessageEvent) => {
    try {
      const p = JSON.parse(e.data)
      if (p.chart_url) store.betaChartUrl = p.chart_url
      if (p.audit_json) store.lastAuditJson = p.audit_json
      auditExpanded.value = true
    } catch {}
    store.betaRunning = false
    es.close()
    store.fetchBetaLakeStatus()
    // Auto-fetch compare metrics after analysis completes
    fetchCompare(ticker)
  })
  es.addEventListener('error', (e: MessageEvent) => {
    store.betaLogs.push(`❌ Error: ${e.data}`)
    store.betaRunning = false
    es.close()
  })
  es.onerror = () => {
    store.betaRunning = false
    es.close()
  }
}

function runValidator() {
  store.clearValidatorLogs()
  store.validatorRunning = true
  store.validatorResultJson = null

  const url = `/api/analysis/beta/validate?min_sessions=10&min_adv_usd=1000000&top_n=50`
  const es = new EventSource(url)

  es.addEventListener('log', (e: MessageEvent) => {
    store.validatorLogs.push(e.data)
  })
  es.addEventListener('validator', (e: MessageEvent) => {
    store.validatorResultJson = e.data
    validatorExpanded.value = true
  })
  es.addEventListener('done', () => {
    store.validatorRunning = false
    es.close()
  })
  es.addEventListener('error', (e: MessageEvent) => {
    store.validatorLogs.push(`❌ Error: ${e.data}`)
    store.validatorRunning = false
    es.close()
  })
  es.onerror = () => {
    store.validatorRunning = false
    es.close()
  }
}

function handleUpload(file: File) {
  store.clearUploadLogs()
  store.betaUploading = true

  const form = new FormData()
  form.append('file', file)

  fetch('/api/lake/beta/upload', { method: 'POST', body: form })
    .then(async (res) => {
      if (!res.ok) {
        store.betaUploadLogs.push(`❌ Upload error: HTTP ${res.status}`)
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

        const lines = buffer.split('\n')
        buffer = lines.pop() ?? ''

        for (const line of lines) {
          const trimmed = line.trimEnd()
          if (trimmed.startsWith('event:')) {
            currentEvent = trimmed.slice(6).trim()
          } else if (trimmed.startsWith('data:')) {
            const dataLine = trimmed.slice(5).trim()
            if (!dataLine) continue
            if (currentEvent === 'error') {
              store.betaUploadLogs.push(`❌ ${dataLine}`)
            } else {
              store.betaUploadLogs.push(dataLine)
            }
          } else if (trimmed === '') {
            currentEvent = 'log'
          }
        }
      }
    })
    .catch((err) => {
      store.betaUploadLogs.push(`❌ Upload failed: ${err}`)
    })
    .finally(() => {
      store.betaUploading = false
      store.fetchBetaLakeStatus()
      readinessStore.fetchReadiness()
    })
}


onMounted(handleRefresh)
</script>

<template>
  <div class="space-y-6">

    <!-- Beta header -->
    <div class="panel-glass rounded-xl p-5 border border-orange-500/20">
      <div class="flex items-start gap-3">
        <div class="w-9 h-9 rounded-lg bg-orange-500/10 flex items-center justify-center flex-shrink-0">
          <FlaskConical class="w-5 h-5 text-orange-400" />
        </div>
        <div class="flex-1 min-w-0">
          <div class="flex items-center gap-2 flex-wrap">
            <h1 class="text-lg font-bold text-white">{{ t('beta.title') }}</h1>
            <span class="px-2 py-0.5 rounded text-xs font-bold bg-orange-500/20 text-orange-400 border border-orange-500/30">BETA</span>
          </div>
          <p class="text-xs text-gray-400 mt-0.5">{{ t('beta.subtitle') }}</p>
          <p class="text-xs text-orange-400/70 mt-1 italic">{{ t('beta.disclaimer') }}</p>
        </div>

        <!-- Beta lake session count -->
        <div class="flex-shrink-0 text-right">
          <div class="text-xs text-gray-500">Beta Lake</div>
          <div class="text-lg font-mono font-bold text-orange-400">
            {{ store.betaLakeStatus?.beta?.sessions?.toLocaleString() ?? '—' }}
          </div>
          <div class="text-xs text-gray-600">sessions</div>
        </div>
      </div>
    </div>

    <!-- Refresh button -->
    <div class="flex justify-end -mt-4">
      <button class="btn-secondary px-3 py-2 text-xs gap-1.5" :disabled="refreshing" @click="handleRefresh">
        <CheckCircle v-if="refreshDone" class="w-3.5 h-3.5 text-emerald-400" />
        <RefreshCw v-else class="w-3.5 h-3.5" :class="refreshing ? 'animate-spin' : ''" />
        <span>{{ refreshDone ? t('common.updated') : refreshing ? t('common.refreshing') : t('common.refreshLake') }}</span>
      </button>
    </div>

    <!-- Form + Upload -->
    <div class="grid grid-cols-1 lg:grid-cols-5 gap-4">
      <div class="lg:col-span-3 panel-glass rounded-xl border border-orange-500/20">
        <AnalysisForm mode="beta" :loading="store.betaRunning" @run="runAnalysis" />
      </div>
      <div class="lg:col-span-2 panel-holo rounded-xl">
        <CsvUpload mode="beta" :loading="store.betaUploading" @upload="handleUpload" />
      </div>
    </div>

    <!-- Upload terminal -->
    <div v-if="store.betaUploadLogs.length > 0">
      <LiveTerminal :lines="store.betaUploadLogs" :title="t('beta.terminalTitleUpload')" height="160px" />
    </div>

    <!-- Analysis terminal -->
    <LiveTerminal :lines="store.betaLogs" :title="t('beta.terminalTitle')" height="420px" />

    <!-- Data Quality Audit panel -->
    <div class="panel-glass rounded-xl border border-orange-500/20 overflow-hidden">
      <button
        class="w-full flex items-center justify-between px-5 py-3 hover:bg-white/5 transition-colors"
        @click="auditExpanded = !auditExpanded"
      >
        <div class="flex items-center gap-2">
          <ShieldCheck v-if="auditData?.passed !== false" class="w-4 h-4 text-orange-400" />
          <ShieldAlert v-else class="w-4 h-4 text-red-400" />
          <span class="text-sm font-semibold text-white">{{ t('beta.auditTitle') }}</span>
          <span
            v-if="auditData"
            class="text-xs px-2 py-0.5 rounded font-medium"
            :class="auditData.passed ? 'bg-emerald-500/20 text-emerald-400' : 'bg-red-500/20 text-red-400'"
          >
            {{ auditData.passed ? t('beta.auditPassed') : t('beta.auditFailed') }}
          </span>
        </div>
        <span class="text-xs text-gray-500">{{ auditExpanded ? '▲' : '▼' }}</span>
      </button>

      <div v-if="auditExpanded" class="px-5 pb-4 space-y-3 border-t border-white/5">
        <!-- Empty state -->
        <p v-if="!auditData" class="text-xs text-gray-500 pt-3">{{ t('beta.auditEmpty') }}</p>

        <!-- Audit content -->
        <template v-else>
          <div class="pt-3 grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div class="bg-white/5 rounded-lg p-3">
              <div class="text-xs text-gray-500">{{ t('beta.auditSessions') }}</div>
              <div class="text-lg font-mono font-bold text-white">{{ auditData.sessions }}</div>
            </div>
            <div class="bg-white/5 rounded-lg p-3">
              <div class="text-xs text-gray-500">{{ t('beta.auditGaps') }}</div>
              <div class="text-lg font-mono font-bold" :class="auditData.session_gaps?.length > 0 ? 'text-amber-400' : 'text-emerald-400'">
                {{ auditData.session_gaps?.length ?? 0 }}
              </div>
            </div>
            <div class="bg-white/5 rounded-lg p-3">
              <div class="text-xs text-gray-500">{{ t('beta.auditOutliers') }}</div>
              <div class="text-lg font-mono font-bold" :class="auditData.price_outliers?.length > 0 ? 'text-amber-400' : 'text-emerald-400'">
                {{ auditData.price_outliers?.length ?? 0 }}
              </div>
            </div>
            <div class="bg-white/5 rounded-lg p-3">
              <div class="text-xs text-gray-500">Status</div>
              <div class="text-sm font-bold" :class="auditData.passed ? 'text-emerald-400' : 'text-red-400'">
                {{ auditData.passed ? '✅ OK' : '⚠️ Issues' }}
              </div>
            </div>
          </div>

          <!-- Warnings list -->
          <div v-if="auditData.warnings?.length" class="space-y-1">
            <div
              v-for="(w, i) in auditData.warnings"
              :key="i"
              class="text-xs font-mono px-3 py-1.5 rounded"
              :class="w.startsWith('✅') ? 'bg-emerald-900/30 text-emerald-300' : 'bg-amber-900/30 text-amber-300'"
            >
              {{ w }}
            </div>
          </div>

          <!-- Null rates -->
          <div v-if="Object.keys(auditData.null_rates ?? {}).some(k => (auditData.null_rates[k] ?? 0) > 0)" class="space-y-1">
            <div class="text-xs text-gray-500 mb-1">Null rates:</div>
            <div
              v-for="(val, col) in auditData.null_rates"
              :key="col"
              class="flex justify-between text-xs font-mono"
            >
              <span class="text-gray-400">{{ col }}</span>
              <span :class="(val as number) > 10 ? 'text-red-400' : (val as number) > 0 ? 'text-amber-400' : 'text-emerald-400'">
                {{ val }}%
              </span>
            </div>
          </div>
        </template>
      </div>
    </div>

    <!-- Beta vs Main Comparison panel -->
    <div class="panel-glass rounded-xl border border-orange-500/20 overflow-hidden">
      <button
        class="w-full flex items-center justify-between px-5 py-3 hover:bg-white/5 transition-colors"
        @click="compareExpanded = !compareExpanded"
      >
        <div class="flex items-center gap-2">
          <GitCompare class="w-4 h-4 text-orange-400" />
          <span class="text-sm font-semibold text-white">{{ t('beta.compareTitle') }}</span>
          <span v-if="compareLoading" class="text-xs text-gray-500 animate-pulse">{{ t('beta.compareComputing') }}</span>
          <span
            v-else-if="compareData && !compareData.error"
            class="text-xs px-2 py-0.5 rounded font-bold"
            :class="compareData.affected ? 'bg-orange-500/20 text-orange-400' : 'bg-gray-500/20 text-gray-500'"
          >
            {{ compareData.affected
              ? t('beta.compareHigherFloor', { ratio: compareData.floor_ratio })
              : t('beta.compareIdentical') }}
          </span>
        </div>
        <span class="text-xs text-gray-500">{{ compareExpanded ? '▲' : '▼' }}</span>
      </button>

      <div v-if="compareExpanded" class="px-5 pb-4 border-t border-white/5">
        <p v-if="!compareData && !compareLoading" class="text-xs text-gray-500 pt-3">
          {{ t('beta.compareEmpty') }}
        </p>
        <div v-else-if="compareLoading" class="pt-3 text-xs text-gray-500 animate-pulse">
          {{ t('beta.compareFetching') }}
        </div>
        <div v-else-if="compareData?.error" class="pt-3 text-xs text-red-400">
          ❌ {{ compareData.error }}
        </div>

        <template v-else-if="compareData">
          <!-- ── Signal verdict banner (prominent, user-facing) ── -->
          <div
            v-if="compareData.signal_verdict"
            class="mt-3 px-4 py-3 rounded-lg border"
            :class="{
              'bg-emerald-500/10 border-emerald-500/30': compareData.signal_verdict === 'bullish',
              'bg-red-500/10 border-red-500/30': compareData.signal_verdict === 'bearish',
              'bg-amber-500/10 border-amber-500/30': compareData.signal_verdict === 'mixed',
              'bg-gray-500/10 border-gray-500/20': compareData.signal_verdict === 'neutral',
            }"
          >
            <p
              class="text-sm font-semibold leading-snug"
              :class="{
                'text-emerald-300': compareData.signal_verdict === 'bullish',
                'text-red-300': compareData.signal_verdict === 'bearish',
                'text-amber-300': compareData.signal_verdict === 'mixed',
                'text-gray-300': compareData.signal_verdict === 'neutral',
              }"
            >
              {{ locale === 'pl' && compareData.signal_summary_pl ? compareData.signal_summary_pl : compareData.signal_summary_en }}
            </p>
          </div>

          <!-- Impact banner — technical threshold explanation (secondary) -->
          <div
            class="mt-2 px-4 py-2.5 rounded-lg text-xs"
            :class="compareData.affected
              ? 'bg-orange-500/10 border border-orange-500/30 text-orange-200'
              : 'bg-gray-500/10 border border-gray-500/20 text-gray-400'"
          >
            <div class="flex items-start gap-2">
              <AlertTriangle v-if="compareData.affected" class="w-3.5 h-3.5 text-orange-400 flex-shrink-0 mt-0.5" />
              <CheckCircle2 v-else class="w-3.5 h-3.5 text-gray-500 flex-shrink-0 mt-0.5" />
              <span>{{ locale === 'pl' && compareData.reason_pl ? compareData.reason_pl : compareData.reason }}</span>
            </div>
          </div>

          <!-- Key numbers grid -->
          <div class="mt-3 grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div class="bg-white/5 rounded-lg p-3">
              <div class="text-xs text-gray-500">{{ t('beta.compareAdv') }}</div>
              <div class="text-sm font-mono font-bold text-white">
                ${{ compareData.adv_usd >= 1e9 ? (compareData.adv_usd / 1e9).toFixed(1) + 'B' : (compareData.adv_usd / 1e6).toFixed(0) + 'M' }}
              </div>
            </div>
            <div class="bg-white/5 rounded-lg p-3">
              <div class="text-xs text-gray-500">{{ t('beta.compareMainFloor') }}</div>
              <div class="text-sm font-mono font-bold text-gray-400">
                ${{ compareData.main_floor >= 1_000_000 ? (compareData.main_floor / 1_000_000).toFixed(1) + 'M' : (compareData.main_floor / 1000).toFixed(0) + 'k' }}
              </div>
            </div>
            <div class="bg-white/5 rounded-lg p-3">
              <div class="text-xs text-gray-500">{{ t('beta.compareBetaFloor') }}</div>
              <div class="text-sm font-mono font-bold" :class="compareData.affected ? 'text-orange-400' : 'text-gray-400'">
                ${{ compareData.beta_floor >= 1_000_000 ? (compareData.beta_floor / 1_000_000).toFixed(1) + 'M' : (compareData.beta_floor / 1000).toFixed(0) + 'k' }}
              </div>
            </div>
            <div class="bg-white/5 rounded-lg p-3">
              <div class="text-xs text-gray-500">{{ t('beta.compareCvdDiff') }}</div>
              <div
                class="text-sm font-mono font-bold"
                :class="compareData.cvd_diff_pct === 0 ? 'text-gray-500' : Math.abs(compareData.cvd_diff_pct) > 5 ? 'text-orange-400' : 'text-yellow-400'"
              >
                {{ compareData.cvd_diff_pct > 0 ? '+' : '' }}{{ compareData.cvd_diff_pct }}%
              </div>
              <div class="text-xs text-gray-600 mt-0.5">{{ t('beta.compareCvdDiffLabel') }}</div>
            </div>
          </div>

          <!-- CVD comparison bars -->
          <div v-if="compareData.affected" class="mt-3 space-y-2">
            <div class="text-xs text-gray-500 mb-1">{{ t('beta.compareBarTitle') }}</div>
            <div class="flex items-center gap-3 text-xs font-mono">
              <span class="text-gray-400 w-12">Main</span>
              <div class="flex-1 bg-white/5 rounded h-5 overflow-hidden">
                <div class="h-full bg-gray-500/50 flex items-center px-2 text-xs text-gray-300" :style="{ width: '100%' }">
                  {{ compareData.cvd_20d_main >= 0 ? '+' : '' }}{{ Number(compareData.cvd_20d_main).toLocaleString() }} sh
                </div>
              </div>
            </div>
            <div class="flex items-center gap-3 text-xs font-mono">
              <span class="text-orange-400 w-12">Beta</span>
              <div class="flex-1 bg-white/5 rounded h-5 overflow-hidden">
                <div
                  class="h-full bg-orange-500/40 flex items-center px-2 text-xs text-orange-200"
                  :style="{ width: compareData.cvd_20d_main !== 0 ? Math.min(100, Math.abs(compareData.cvd_20d_beta / compareData.cvd_20d_main) * 100) + '%' : '100%' }"
                >
                  {{ compareData.cvd_20d_beta >= 0 ? '+' : '' }}{{ Number(compareData.cvd_20d_beta).toLocaleString() }} sh
                </div>
              </div>
            </div>
            <!-- Noise interpretation — backend-computed, context-aware -->
            <div
              class="text-xs mt-1 leading-snug"
              :class="{
                'text-emerald-300': compareData.signal_verdict === 'bullish',
                'text-red-300': compareData.signal_verdict === 'bearish',
                'text-amber-300': compareData.signal_verdict === 'mixed',
                'text-gray-400': compareData.signal_verdict === 'neutral' || !compareData.signal_verdict,
              }"
            >
              {{ locale === 'pl' && compareData.noise_interp_pl ? compareData.noise_interp_pl : compareData.noise_interp_en }}
            </div>
          </div>

          <!-- Per-session floor table -->
          <div class="mt-4 overflow-x-auto">
            <div class="text-xs text-gray-500 mb-2">{{ t('beta.compareSessionTable') }}</div>
            <table class="w-full text-xs font-mono">
              <thead>
                <tr class="text-gray-600 border-b border-white/5">
                  <th class="text-left py-1 pr-4">{{ t('beta.compareColDate') }}</th>
                  <th class="text-right py-1 pr-4">{{ t('beta.compareColPrice') }}</th>
                  <th class="text-right py-1 pr-4">{{ t('beta.compareColMainFloor') }}</th>
                  <th class="text-right py-1 pr-4">{{ t('beta.compareColBetaFloor') }}</th>
                  <th class="text-right py-1">{{ t('beta.compareColRatio') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in compareData.session_table"
                  :key="row.date"
                  class="border-b border-white/5"
                  :class="row.different ? 'bg-orange-500/5' : ''"
                >
                  <td class="py-1 pr-4 text-gray-400">{{ row.date }}</td>
                  <td class="py-1 pr-4 text-right text-white">${{ row.price }}</td>
                  <td class="py-1 pr-4 text-right text-gray-500">
                    ${{ row.main_floor >= 1_000_000 ? (row.main_floor / 1_000_000).toFixed(1) + 'M' : (row.main_floor / 1000).toFixed(0) + 'k' }}
                  </td>
                  <td class="py-1 pr-4 text-right" :class="row.different ? 'text-orange-400 font-bold' : 'text-gray-500'">
                    ${{ row.beta_floor >= 1_000_000 ? (row.beta_floor / 1_000_000).toFixed(1) + 'M' : (row.beta_floor / 1000).toFixed(0) + 'k' }}
                  </td>
                  <td class="py-1 text-right" :class="row.different ? 'text-orange-400' : 'text-gray-600'">
                    {{ row.floor_ratio }}x
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </div>
    </div>

    <!-- Cross-sectional Validator panel -->
    <div class="panel-glass rounded-xl border border-orange-500/20 overflow-hidden">
      <button
        class="w-full flex items-center justify-between px-5 py-3 hover:bg-white/5 transition-colors"
        @click="validatorExpanded = !validatorExpanded"
      >
        <div class="flex items-center gap-2">
          <BarChart3 class="w-4 h-4 text-orange-400" />
          <span class="text-sm font-semibold text-white">{{ t('beta.validatorTitle') }}</span>
          <span v-if="validatorRows.length > 0" class="text-xs px-2 py-0.5 rounded bg-orange-500/20 text-orange-400">
            {{ validatorRows.length }} tickers
          </span>
        </div>
        <span class="text-xs text-gray-500">{{ validatorExpanded ? '▲' : '▼' }}</span>
      </button>

      <div v-if="validatorExpanded" class="px-5 pb-4 border-t border-white/5">
        <!-- Run button -->
        <div class="pt-3 flex items-center gap-3">
          <button
            class="btn-secondary px-4 py-2 text-xs gap-2"
            :disabled="store.validatorRunning"
            @click="runValidator"
          >
            <RefreshCw class="w-3.5 h-3.5" :class="store.validatorRunning ? 'animate-spin' : ''" />
            {{ store.validatorRunning ? t('beta.validatorRunning') : t('beta.validatorRun') }}
          </button>
          <span v-if="validatorRows.length > 0" class="text-xs text-gray-500">
            Last run: {{ validatorRows.length }} tickers analyzed
          </span>
        </div>

        <!-- Validator terminal (progress) -->
        <div v-if="store.validatorLogs.length > 0" class="mt-3">
          <LiveTerminal :lines="store.validatorLogs" title="validator — stdout" height="120px" />
        </div>

        <!-- Results table -->
        <div v-if="validatorRows.length > 0" class="mt-3 overflow-x-auto">
          <table class="w-full text-xs font-mono">
            <thead>
              <tr class="text-gray-500 border-b border-white/10">
                <th class="text-left py-2 pr-4">Ticker</th>
                <th class="text-right py-2 pr-4">Sessions</th>
                <th class="text-right py-2 pr-4">ADV (DP proxy)</th>
                <th class="text-right py-2 pr-4">Spearman r</th>
                <th class="text-right py-2 pr-4">p-value</th>
                <th class="text-left py-2">Signal</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in validatorRows"
                :key="row.ticker"
                class="border-b border-white/5 hover:bg-white/5"
              >
                <td class="py-1.5 pr-4 text-white font-bold">{{ row.ticker }}</td>
                <td class="py-1.5 pr-4 text-right text-gray-400">{{ row.sessions }}</td>
                <td class="py-1.5 pr-4 text-right text-gray-400">
                  ${{ row.adv_usd >= 1_000_000 ? (row.adv_usd / 1_000_000).toFixed(1) + 'M' : (row.adv_usd / 1_000).toFixed(0) + 'k' }}
                </td>
                <td
                  class="py-1.5 pr-4 text-right font-bold"
                  :class="row.spearman_r > 0 ? 'text-emerald-400' : 'text-red-400'"
                >
                  {{ row.spearman_r > 0 ? '+' : '' }}{{ row.spearman_r }}
                </td>
                <td
                  class="py-1.5 pr-4 text-right"
                  :class="row.p_value <= 0.05 ? 'text-emerald-400' : row.p_value <= 0.10 ? 'text-amber-400' : 'text-gray-500'"
                >
                  {{ row.p_value }}
                </td>
                <td class="py-1.5">
                  <span
                    class="px-2 py-0.5 rounded text-xs"
                    :class="{
                      'bg-emerald-500/20 text-emerald-400': row.signal_quality === 'STRONG',
                      'bg-blue-500/20 text-blue-400': row.signal_quality === 'MODERATE',
                      'bg-amber-500/20 text-amber-400': row.signal_quality === 'WEAK',
                      'bg-gray-500/20 text-gray-400': row.signal_quality === 'NOISE',
                    }"
                  >
                    {{ row.signal_quality }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <p v-else-if="!store.validatorRunning" class="text-xs text-gray-500 pt-3">
          {{ t('beta.validatorEmpty') }}
        </p>
      </div>
    </div>

    <!-- Chart -->
    <div ref="chartRef">
      <ChartDisplay
        :chart-url="store.betaChartUrl"
        :ticker="_analysisTicker || undefined"
        mode="beta"
        :summary-json="null"
      />
    </div>

  </div>
</template>
