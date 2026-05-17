<script setup lang="ts">
/**
 * EarningsHistoryView.vue — Full-page browser for past earnings analyses.
 *
 * Features:
 *   - Reports filtered to status === 'done', grouped by date then report_type
 *   - Search by ticker or company name
 *   - Sentiment filter chips (All / Bullish / Bearish / Neutral / Unknown)
 *   - Expandable cards with key metrics + ai_summary preview
 *   - "Open Full Analysis" loads the report in EarningsView via store action
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ArrowLeft, ChevronDown, ChevronRight, History } from 'lucide-vue-next'
import { useEarningsStore, type EarningsReport } from '../stores/earningsStore'

const { t, locale } = useI18n()
const router = useRouter()
const store = useEarningsStore()

// ── Filter state ──────────────────────────────────────────────────────────────

type Sentiment = 'all' | 'bullish' | 'bearish' | 'neutral' | 'unknown'

const searchQuery = ref('')
const filterSentiment = ref<Sentiment>('all')

// ── Expand state ──────────────────────────────────────────────────────────────

const expandedIds = ref<Set<number>>(new Set())
const previewExpanded = ref<Set<number>>(new Set())

function toggleCard(id: number): void {
  if (expandedIds.value.has(id)) {
    expandedIds.value = new Set([...expandedIds.value].filter((x) => x !== id))
  } else {
    expandedIds.value = new Set([...expandedIds.value, id])
  }
}

function togglePreview(id: number): void {
  if (previewExpanded.value.has(id)) {
    previewExpanded.value = new Set([...previewExpanded.value].filter((x) => x !== id))
  } else {
    previewExpanded.value = new Set([...previewExpanded.value, id])
  }
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function sentimentColor(s: string): string {
  if (s === 'bullish') return 'text-green-400'
  if (s === 'bearish') return 'text-red-400'
  if (s === 'neutral') return 'text-gray-400'
  return 'text-gray-500'
}

function beatMissIcon(bm: unknown): string {
  if (bm === 'beat') return '✅'
  if (bm === 'miss') return '❌'
  if (bm === 'inline') return '➡️'
  return '—'
}

function summaryPreview(text: string, expanded: boolean): string {
  if (expanded || text.length <= 600) return text
  return text.slice(0, 600) + '…'
}

function reportTypeLabel(type: string): string {
  if (type === 'quarterly') return 'Quarterly'
  if (type === 'annual') return 'Annual'
  return 'Other'
}

function toDateString(iso: string): string {
  return new Date(iso).toDateString()
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString(locale.value, {
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatGroupLabel(dateStr: string): string {
  const todayStr = new Date().toDateString()
  const yesterdayStr = new Date(Date.now() - 86_400_000).toDateString()
  if (dateStr === todayStr) return t('earnings.history.today')
  if (dateStr === yesterdayStr) return t('earnings.history.yesterday')
  const d = new Date(dateStr)
  return d.toLocaleDateString(locale.value, {
    weekday: 'long',
    year: 'numeric',
    month: 'long',
    day: 'numeric',
  })
}

function metricValue(metrics: Record<string, unknown>, key: string): string {
  const v = metrics[key]
  if (v === null || v === undefined) return '—'
  return String(v)
}

// ── Computed ──────────────────────────────────────────────────────────────────

const completedReports = computed<EarningsReport[]>(() =>
  store.reports.filter((r) => r.status === 'done'),
)

const filteredReports = computed<EarningsReport[]>(() => {
  const q = searchQuery.value.trim().toLowerCase()
  return completedReports.value.filter((r) => {
    const matchesSearch =
      q === '' ||
      r.ticker.toLowerCase().includes(q) ||
      r.company_name.toLowerCase().includes(q)
    const matchesSentiment =
      filterSentiment.value === 'all' ||
      (r.analysis?.sentiment ?? 'unknown') === filterSentiment.value
    return matchesSearch && matchesSentiment
  })
})

// Two-level grouping: date → report_type
interface ReportTypeGroup {
  label: string
  type: string
  reports: EarningsReport[]
}

interface DateGroup {
  label: string
  dateStr: string
  typeGroups: ReportTypeGroup[]
}

const TYPE_ORDER = ['quarterly', 'annual', 'other']

const groupedReports = computed<DateGroup[]>(() => {
  const dateMap = new Map<string, Map<string, EarningsReport[]>>()

  for (const report of filteredReports.value) {
    const dateStr = toDateString(report.uploaded_at)
    if (!dateMap.has(dateStr)) dateMap.set(dateStr, new Map())
    const typeMap = dateMap.get(dateStr)!
    const type = report.report_type
    if (!typeMap.has(type)) typeMap.set(type, [])
    typeMap.get(type)!.push(report)
  }

  return Array.from(dateMap.entries()).map(([dateStr, typeMap]) => {
    const typeGroups: ReportTypeGroup[] = TYPE_ORDER.filter((t) => typeMap.has(t)).map((t) => ({
      label: reportTypeLabel(t),
      type: t,
      reports: typeMap.get(t)!,
    }))
    return {
      label: formatGroupLabel(dateStr),
      dateStr,
      typeGroups,
    }
  })
})

// ── Open analysis ─────────────────────────────────────────────────────────────

function openAnalysis(report: EarningsReport): void {
  store.openReportInAnalyzer(report)
  router.push('/earnings')
}

// ── Mount ─────────────────────────────────────────────────────────────────────

onMounted(async () => {
  if (store.reports.length === 0) {
    await store.fetchReports()
  }
})
</script>

<template>
  <div class="max-w-4xl mx-auto px-4 py-6">

    <!-- Header -->
    <div class="flex items-center gap-4 mb-6">
      <button
        class="flex items-center gap-1.5 text-xs text-gray-400 hover:text-accent-cyan transition-colors"
        @click="router.push('/earnings')"
      >
        <ArrowLeft class="w-3.5 h-3.5" />
        {{ t('earnings.history.backToEarnings') }}
      </button>
      <div class="flex-1">
        <h1 class="text-lg font-bold text-white">{{ t('earnings.history.title') }}</h1>
        <p class="text-xs text-gray-500 mt-0.5">{{ t('earnings.history.subtitle') }}</p>
      </div>
      <History class="w-5 h-5 text-gray-600" />
    </div>

    <!-- Search + filter bar -->
    <div class="flex flex-col sm:flex-row items-start sm:items-center gap-3 mb-6">
      <input
        v-model="searchQuery"
        type="text"
        :placeholder="t('earnings.history.searchPlaceholder')"
        class="flex-1 bg-surface-800/60 border border-border-subtle rounded-lg px-3 py-2 text-sm text-gray-200 placeholder-gray-600 focus:outline-none focus:border-accent-cyan/50 transition-colors w-full"
      />
      <div class="flex items-center gap-1.5 flex-wrap">
        <button
          v-for="chip in (['all', 'bullish', 'bearish', 'neutral', 'unknown'] as const)"
          :key="chip"
          class="px-3 py-1 rounded-full text-xs font-medium border transition-colors"
          :class="filterSentiment === chip
            ? 'bg-accent-cyan/20 border-accent-cyan/60 text-accent-cyan'
            : 'bg-transparent border-border-subtle text-gray-500 hover:text-gray-300 hover:border-gray-500'"
          @click="filterSentiment = chip"
        >
          {{ t(`earnings.history.filter${chip.charAt(0).toUpperCase() + chip.slice(1)}`) }}
        </button>
      </div>
    </div>

    <!-- Empty: no completed analyses at all -->
    <div
      v-if="completedReports.length === 0"
      class="flex flex-col items-center justify-center py-20 gap-3"
    >
      <History class="w-10 h-10 text-gray-700" />
      <p class="text-sm text-gray-400 font-medium">{{ t('earnings.history.empty') }}</p>
    </div>

    <!-- Empty: filtered -->
    <div
      v-else-if="filteredReports.length === 0"
      class="flex flex-col items-center justify-center py-20 gap-3"
    >
      <History class="w-10 h-10 text-gray-700" />
      <p class="text-sm text-gray-400 font-medium">{{ t('earnings.history.emptyFiltered') }}</p>
    </div>

    <!-- Date groups -->
    <div v-else class="space-y-8">
      <section v-for="dateGroup in groupedReports" :key="dateGroup.dateStr">

        <!-- Date label -->
        <div class="flex items-center gap-3 mb-3">
          <span class="text-xs font-semibold text-gray-500 uppercase tracking-wider">
            {{ dateGroup.label }}
          </span>
          <div class="flex-1 h-px bg-border-subtle" />
        </div>

        <!-- Type sub-groups -->
        <div class="space-y-5">
          <div v-for="typeGroup in dateGroup.typeGroups" :key="typeGroup.type">

            <!-- Sub-group separator (only when more than one type exists on this date) -->
            <div
              v-if="dateGroup.typeGroups.length > 1"
              class="flex items-center gap-2 mb-2"
            >
              <div class="flex-1 h-px bg-border-subtle/50" />
              <span class="text-[10px] font-medium text-gray-600 uppercase tracking-widest px-1">
                {{ typeGroup.label }}
              </span>
              <div class="flex-1 h-px bg-border-subtle/50" />
            </div>

            <!-- Report cards -->
            <div class="space-y-2">
              <div
                v-for="report in typeGroup.reports"
                :key="report.id"
                class="rounded-xl border border-border-subtle bg-surface-800/50 overflow-hidden"
              >
                <!-- Card header (click to expand) -->
                <button
                  class="w-full flex items-center gap-3 px-4 py-3 hover:bg-surface-700/50 transition-colors text-left"
                  @click="toggleCard(report.id)"
                >
                  <component
                    :is="expandedIds.has(report.id) ? ChevronDown : ChevronRight"
                    class="w-3.5 h-3.5 shrink-0 text-gray-500"
                  />

                  <!-- Ticker + company -->
                  <span class="font-mono font-bold text-sm text-white shrink-0">
                    {{ report.ticker }}
                  </span>
                  <span class="text-sm text-gray-400 truncate flex-1">
                    {{ report.company_name }}
                  </span>

                  <!-- Period -->
                  <span class="text-xs text-gray-600 shrink-0 font-mono">
                    {{ report.period }}
                  </span>

                  <!-- Sentiment badge -->
                  <span
                    class="text-xs font-semibold shrink-0"
                    :class="sentimentColor(report.analysis?.sentiment ?? 'unknown')"
                  >
                    ●&nbsp;{{ report.analysis?.sentiment ?? 'unknown' }}
                  </span>

                  <!-- Time -->
                  <span class="text-xs text-gray-600 shrink-0">
                    {{ formatTime(report.uploaded_at) }}
                  </span>
                </button>

                <!-- Expanded body -->
                <div
                  v-if="expandedIds.has(report.id) && report.analysis"
                  class="border-t border-border-subtle px-4 py-4 space-y-4"
                >
                  <!-- Key metrics row -->
                  <div class="grid grid-cols-2 sm:grid-cols-3 gap-3">
                    <!-- Revenue -->
                    <div class="bg-surface-700/40 rounded-lg px-3 py-2">
                      <p class="text-[10px] text-gray-500 uppercase tracking-wider mb-0.5">
                        {{ t('earnings.analysis.revenue') }}
                      </p>
                      <p class="text-sm text-gray-200 font-medium">
                        {{ metricValue(report.analysis.key_metrics as Record<string, unknown>, 'revenue') }}
                        <span class="text-xs ml-1">{{ beatMissIcon((report.analysis.key_metrics as Record<string, unknown>)['revenue_beat_miss']) }}</span>
                      </p>
                    </div>
                    <!-- EPS -->
                    <div class="bg-surface-700/40 rounded-lg px-3 py-2">
                      <p class="text-[10px] text-gray-500 uppercase tracking-wider mb-0.5">
                        {{ t('earnings.analysis.eps') }}
                      </p>
                      <p class="text-sm text-gray-200 font-medium">
                        {{ metricValue(report.analysis.key_metrics as Record<string, unknown>, 'eps') }}
                        <span class="text-xs ml-1">{{ beatMissIcon((report.analysis.key_metrics as Record<string, unknown>)['eps_beat_miss']) }}</span>
                      </p>
                    </div>
                    <!-- Gross Margin -->
                    <div class="bg-surface-700/40 rounded-lg px-3 py-2">
                      <p class="text-[10px] text-gray-500 uppercase tracking-wider mb-0.5">
                        {{ t('earnings.analysis.grossMargin') }}
                      </p>
                      <p class="text-sm text-gray-200 font-medium">
                        {{ metricValue(report.analysis.key_metrics as Record<string, unknown>, 'gross_margin') }}
                      </p>
                    </div>
                    <!-- FCF -->
                    <div class="bg-surface-700/40 rounded-lg px-3 py-2">
                      <p class="text-[10px] text-gray-500 uppercase tracking-wider mb-0.5">
                        {{ t('earnings.analysis.fcf') }}
                      </p>
                      <p class="text-sm text-gray-200 font-medium">
                        {{ metricValue(report.analysis.key_metrics as Record<string, unknown>, 'free_cash_flow') }}
                      </p>
                    </div>
                    <!-- Guidance -->
                    <div class="bg-surface-700/40 rounded-lg px-3 py-2">
                      <p class="text-[10px] text-gray-500 uppercase tracking-wider mb-0.5">
                        {{ t('earnings.analysis.guidance') }}
                      </p>
                      <p class="text-sm text-gray-200 font-medium">
                        {{ metricValue(report.analysis.key_metrics as Record<string, unknown>, 'guidance') }}
                      </p>
                    </div>
                  </div>

                  <!-- AI Summary -->
                  <div v-if="report.analysis.ai_summary" class="space-y-2">
                    <p class="text-xs text-gray-500">
                      {{
                        summaryPreview(
                          report.analysis.ai_summary,
                          previewExpanded.has(report.id),
                        )
                      }}
                    </p>
                    <button
                      v-if="report.analysis.ai_summary.length > 600"
                      class="text-xs text-accent-cyan hover:text-cyan-300 transition-colors"
                      @click="togglePreview(report.id)"
                    >
                      {{
                        previewExpanded.has(report.id)
                          ? t('earnings.history.previewLess')
                          : t('earnings.history.previewMore')
                      }}
                    </button>
                  </div>

                  <!-- Open Analysis button -->
                  <div class="flex justify-end pt-1">
                    <button
                      class="flex items-center gap-1.5 text-xs font-medium text-accent-cyan hover:text-cyan-300 border border-accent-cyan/30 hover:border-cyan-300/50 rounded-lg px-3 py-1.5 transition-colors"
                      @click="openAnalysis(report)"
                    >
                      {{ t('earnings.history.openAnalysis') }}
                    </button>
                  </div>
                </div>

                <!-- Expanded but no analysis guard -->
                <div
                  v-else-if="expandedIds.has(report.id) && !report.analysis"
                  class="border-t border-border-subtle px-4 py-4 text-xs text-gray-600"
                >
                  {{ t('earnings.analysis.noReport') }}
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>

  </div>
</template>
