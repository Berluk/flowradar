<script setup lang="ts">
import { onMounted, ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { useAnalysisStore, type RunRecord } from '../stores/analysisStore'
import { History, Trash2, BarChart2, RefreshCw, Search, Filter, CheckCircle, Activity, FlaskConical } from 'lucide-vue-next'

const { t } = useI18n()
const store = useAnalysisStore()

const filterMode = ref<'all' | 'main' | 'legacy'>('all')
const filterTicker = ref('')
const previewRun = ref<RunRecord | null>(null)
const refreshDone = ref(false)
// Toggle between timeline and table view
const viewMode = ref<'timeline' | 'table'>('timeline')

const filteredHistory = computed(() => {
  return store.history.filter(r => {
    const modeOk = filterMode.value === 'all' || r.mode === filterMode.value
    const tickerOk = !filterTicker.value || r.ticker.includes(filterTicker.value.toUpperCase())
    return modeOk && tickerOk
  })
})

async function refresh() {
  refreshDone.value = false
  const mode = filterMode.value !== 'all' ? filterMode.value : undefined
  await store.fetchHistory(mode, filterTicker.value || undefined)
  refreshDone.value = true
  setTimeout(() => { refreshDone.value = false }, 2000)
}

function regimeBadge(summary: string | null): { text: string; cls: string; regimeCls: string } {
  if (!summary) return { text: t('history.regimes.unknown'), cls: 'badge-gray', regimeCls: 'regime-neutral' }
  try {
    const s = JSON.parse(summary)
    const r: string = s.regime ?? ''
    if (r.includes('ACCUMULATION')) return { text: t('history.regimes.accumulation'), cls: 'badge-green', regimeCls: 'regime-accumulation' }
    if (r.includes('DISTRIBUTION')) return { text: t('history.regimes.distribution'), cls: 'badge-red', regimeCls: 'regime-distribution' }
    if (r.includes('TOP PROXIMITY')) return { text: t('history.regimes.topProximity'), cls: 'badge-amber', regimeCls: 'regime-top' }
    if (r.includes('STEALTH'))       return { text: t('history.regimes.stealth'), cls: 'badge-blue', regimeCls: 'regime-stealth' }
    return { text: t('history.regimes.neutral'), cls: 'badge-gray', regimeCls: 'regime-neutral' }
  } catch {
    return { text: t('history.regimes.unknown'), cls: 'badge-gray', regimeCls: 'regime-neutral' }
  }
}

function dpVol(summary: string | null): string | null {
  try {
    const s = summary ? JSON.parse(summary) : null
    const v = s?.dp_total_vol
    if (!v) return null
    if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`
    if (v >= 1_000)     return `${(v / 1_000).toFixed(0)}K`
    return String(v)
  } catch { return null }
}

function formatDate(iso: string) {
  return new Date(iso).toLocaleString('en-US', {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'
  })
}

function formatDay(iso: string) {
  return new Date(iso).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })
}

// Group by day for timeline
const groupedByDay = computed(() => {
  const groups: Record<string, RunRecord[]> = {}
  for (const r of filteredHistory.value) {
    const day = new Date(r.run_at).toDateString()
    if (!groups[day]) groups[day] = []
    groups[day].push(r)
  }
  return Object.entries(groups)
})

onMounted(refresh)
</script>

<template>
  <div class="space-y-6">
    <!-- Header -->
    <div class="flex items-center justify-between">
      <div>
        <h1 class="text-2xl font-bold text-white flex items-center gap-3">
          <History class="w-6 h-6 text-accent-amber" />
          {{ t('history.title') }}
        </h1>
        <p class="text-sm text-gray-500 mt-1">{{ t('history.subtitle') }}</p>
      </div>
      <button
        class="btn-secondary px-3 py-2 text-xs gap-1.5"
        :disabled="store.historyLoading"
        @click="refresh"
      >
        <CheckCircle v-if="refreshDone" class="w-3.5 h-3.5 text-emerald-400" />
        <RefreshCw v-else class="w-3.5 h-3.5" :class="store.historyLoading ? 'animate-spin' : ''" />
        <span>{{ refreshDone ? t('common.updated') : store.historyLoading ? t('common.refreshing') : t('common.refresh') }}</span>
      </button>
    </div>

    <!-- Filters + view toggle -->
    <div class="panel p-4 flex flex-wrap items-center gap-3">
      <Filter class="w-4 h-4 text-gray-500 shrink-0" />

      <div class="flex rounded-lg overflow-hidden border border-border-muted">
        <button
          v-for="m in ['all', 'main', 'legacy'] as const" :key="m"
          class="px-4 py-1.5 text-xs font-medium transition-colors capitalize"
          :class="filterMode === m ? 'bg-surface-500 text-white' : 'text-gray-400 hover:text-white hover:bg-surface-600'"
          @click="filterMode = m; refresh()"
        >{{ m === 'all' ? t('history.filterAll') : m }}</button>
      </div>

      <div class="relative flex-1 min-w-[160px] max-w-xs">
        <Search class="absolute left-3 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-gray-500" />
        <input v-model="filterTicker" type="text" :placeholder="t('history.filterTickerPlaceholder')"
               class="input-field pl-9 py-1.5 text-xs uppercase" @keydown.enter="refresh" />
      </div>

      <!-- View toggle -->
      <div class="flex rounded-lg overflow-hidden border border-border-muted ml-auto">
        <button
          v-for="v in [{ k: 'timeline', icon: '⏱' }, { k: 'table', icon: '⊞' }]" :key="v.k"
          class="px-3 py-1.5 text-xs font-medium transition-colors"
          :class="viewMode === v.k ? 'bg-surface-500 text-white' : 'text-gray-400 hover:text-white hover:bg-surface-600'"
          @click="viewMode = v.k as 'timeline' | 'table'"
        >{{ v.icon }}</button>
      </div>

      <span class="text-xs text-gray-500">
        {{ filteredHistory.length }} {{ filteredHistory.length === 1 ? t('history.runs') : t('history.runsPlural') }}
      </span>
    </div>

    <!-- ── TIMELINE VIEW ───────────────────────────────────────────────────── -->
    <div v-if="viewMode === 'timeline'" class="space-y-6">
      <div v-if="store.historyLoading" class="text-center py-12 text-gray-600">
        <div class="flex items-center justify-center gap-2">
          <div class="w-4 h-4 border-2 border-accent-cyan border-t-transparent rounded-full animate-spin"></div>
          {{ t('history.loading') }}
        </div>
      </div>
      <div v-else-if="filteredHistory.length === 0" class="text-center py-12 text-gray-600">
        <History class="w-8 h-8 mx-auto mb-2 opacity-40" />
        {{ t('history.empty') }}
      </div>

      <!-- Day group -->
      <div v-for="([day, runs]) in groupedByDay" :key="day" class="space-y-2">
        <!-- Day label -->
        <div class="flex items-center gap-3">
          <div class="h-px flex-1 bg-border-subtle"></div>
          <span class="text-xs font-mono text-gray-500 px-3 py-1 rounded-full border border-border-muted bg-surface-800">
            {{ formatDay(runs[0].run_at) }}
          </span>
          <div class="h-px flex-1 bg-border-subtle"></div>
        </div>

        <!-- Run cards -->
        <div class="relative pl-8 space-y-3">
          <!-- Vertical line -->
          <div class="absolute left-3 top-0 bottom-0 w-px bg-border-muted"></div>

          <div
            v-for="run in runs" :key="run.id"
            class="relative panel hover:bg-surface-700/50 transition-all duration-200 p-4 animate-fade-in"
          >
            <!-- Timeline dot -->
            <div
              class="absolute -left-5 top-5 w-3 h-3 rounded-full border-2 border-surface-800"
              :class="regimeBadge(run.summary_json).regimeCls"
              style="border-width:2px; left:-21px;"
            ></div>

            <div class="flex items-start justify-between gap-4">
              <!-- Left: ticker + meta -->
              <div class="flex items-start gap-3">
                <div
                  class="w-10 h-10 rounded-xl flex items-center justify-center shrink-0 text-xs font-bold"
                  :class="run.mode === 'main' ? 'bg-accent-cyan/10 text-accent-cyan' : 'bg-purple-500/10 text-purple-400'"
                >
                  <component :is="run.mode === 'main' ? Activity : FlaskConical" class="w-5 h-5" />
                </div>
                <div>
                  <div class="flex items-center gap-2">
                    <span class="font-mono font-bold text-white text-lg leading-none">{{ run.ticker }}</span>
                    <span :class="run.mode === 'main' ? 'badge-green' : 'badge-purple'" class="badge capitalize text-xs">{{ run.mode }}</span>
                    <span :class="{ 'badge-green': run.status === 'done', 'badge-red': run.status === 'error', 'badge-amber': run.status === 'pending' }" class="badge capitalize text-xs">{{ run.status }}</span>
                  </div>
                  <div class="flex items-center gap-3 mt-1">
                    <span class="text-xs text-gray-500 font-mono">#{{ run.id }} · {{ formatDate(run.run_at) }}</span>
                    <span class="text-xs text-gray-600">min_dom {{ run.min_dom.toFixed(1) }}%</span>
                  </div>
                </div>
              </div>

              <!-- Right: regime + dp vol + actions -->
              <div class="flex items-center gap-3 shrink-0">
                <!-- DP Vol -->
                <div v-if="dpVol(run.summary_json)" class="text-right">
                  <p class="text-xs text-gray-600 leading-none">DP Vol</p>
                  <p class="text-sm font-mono font-bold text-accent-cyan">{{ dpVol(run.summary_json) }}</p>
                </div>

                <!-- Regime badge -->
                <div
                  class="px-3 py-1.5 rounded-xl text-xs font-bold"
                  :class="regimeBadge(run.summary_json).regimeCls"
                >{{ regimeBadge(run.summary_json).text }}</div>

                <!-- Chart button -->
                <button
                  v-if="run.chart_path"
                  class="btn-secondary px-2.5 py-1.5 text-xs"
                  @click="previewRun = run"
                >
                  <BarChart2 class="w-3.5 h-3.5" />
                  {{ t('history.viewChart') }}
                </button>

                <!-- Delete -->
                <button class="btn-danger px-2 py-1.5 text-xs" @click="store.deleteRun(run.id)">
                  <Trash2 class="w-3 h-3" />
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- ── TABLE VIEW (original) ─────────────────────────────────────────── -->
    <div v-else class="panel overflow-hidden">
      <div class="overflow-x-auto">
        <table class="w-full text-sm">
          <thead>
            <tr class="border-b border-border-subtle">
              <th class="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">{{ t('history.colRun') }}</th>
              <th class="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">{{ t('history.colTicker') }}</th>
              <th class="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">{{ t('history.colMode') }}</th>
              <th class="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">{{ t('history.colMinDom') }}</th>
              <th class="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">{{ t('history.colRegime') }}</th>
              <th class="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">{{ t('history.colStatus') }}</th>
              <th class="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">{{ t('history.colChart') }}</th>
              <th class="text-right px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">{{ t('history.colActions') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="store.historyLoading"><td colspan="8" class="text-center py-12 text-gray-600">{{ t('history.loading') }}</td></tr>
            <tr v-else-if="filteredHistory.length === 0"><td colspan="8" class="text-center py-12 text-gray-600">{{ t('history.empty') }}</td></tr>
            <tr v-for="run in filteredHistory" :key="run.id" class="border-b border-border-subtle hover:bg-surface-700/40 transition-colors">
              <td class="px-4 py-3 font-mono text-xs text-gray-400">#{{ run.id }} · {{ formatDate(run.run_at) }}</td>
              <td class="px-4 py-3"><span class="font-mono font-semibold text-white">{{ run.ticker }}</span></td>
              <td class="px-4 py-3"><span :class="run.mode === 'main' ? 'badge-green' : 'badge-purple'" class="badge capitalize">{{ run.mode }}</span></td>
              <td class="px-4 py-3 font-mono text-xs text-gray-400">{{ run.min_dom.toFixed(1) }}%</td>
              <td class="px-4 py-3"><span :class="regimeBadge(run.summary_json).cls">{{ regimeBadge(run.summary_json).text }}</span></td>
              <td class="px-4 py-3"><span :class="{ 'badge-green': run.status === 'done', 'badge-red': run.status === 'error', 'badge-amber': run.status === 'pending' }" class="badge capitalize">{{ run.status }}</span></td>
              <td class="px-4 py-3">
                <button v-if="run.chart_path" class="text-accent-cyan hover:text-cyan-300 text-xs flex items-center gap-1" @click="previewRun = run">
                  <BarChart2 class="w-3.5 h-3.5" />{{ t('history.viewChart') }}
                </button>
                <span v-else class="text-gray-600 text-xs">{{ t('history.noChart') }}</span>
              </td>
              <td class="px-4 py-3 text-right"><button class="btn-danger px-2 py-1 text-xs" @click="store.deleteRun(run.id)"><Trash2 class="w-3 h-3" /></button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Chart preview modal -->
    <Teleport to="body">
      <div v-if="previewRun" class="fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-6" @click.self="previewRun = null">
        <div class="panel w-full max-w-5xl p-4 space-y-3">
          <div class="flex items-center justify-between">
            <h3 class="font-semibold text-white">
              {{ previewRun.ticker }} — #{{ previewRun.id }}
              <span class="text-xs text-gray-400 ml-2">{{ formatDate(previewRun.run_at) }}</span>
            </h3>
            <button class="btn-secondary px-3 py-1.5 text-xs" @click="previewRun = null">{{ t('history.close') }}</button>
          </div>
          <img v-if="previewRun?.chart_path" :src="previewRun!.chart_path" class="w-full rounded-lg" :alt="`${previewRun!.ticker} chart`" />
        </div>
      </div>
    </Teleport>
  </div>
</template>

