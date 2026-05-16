<script setup lang="ts">
/**
 * EarningsAnalysisPanel.vue — AI analysis results for a selected earnings report.
 *
 * Shows:
 *   - Key metrics grid (EarningsMetricCard)
 *   - Streamed AI summary
 *   - Sentiment verdict badge
 *   - "Run Analysis" button
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { marked } from 'marked'
import { Loader2 } from 'lucide-vue-next'
import { useEarningsStore } from '../stores/earningsStore'
import EarningsMetricCard from './EarningsMetricCard.vue'
import type { EarningsReport } from '../stores/earningsStore'

const { t, locale } = useI18n()
const store = useEarningsStore()

const props = defineProps<{ report: EarningsReport }>()

// ── Computed helpers ───────────────────────────────────────────────────────────

const analysis = computed(() => props.report.analysis ?? null)

/** Strip the ```json ... ``` block from Claude output — it's already in key_metrics. */
function _stripJsonBlock(text: string): string {
    return text.replace(/```json[\s\S]*?```\s*/g, '').trim()
}

const rawDisplayText = computed(() => {
    if (store.isStreaming) return store.streamBuffer
    return analysis.value?.ai_summary ?? ''
})

const renderedHtml = computed(() => {
    const stripped = _stripJsonBlock(rawDisplayText.value)
    if (!stripped) return ''
    return marked.parse(stripped) as string
})

const sentimentClass = computed(() => {
    switch (analysis.value?.sentiment) {
        case 'bullish': return 'bg-green-500/20 text-green-300'
        case 'bearish': return 'bg-red-500/20 text-red-400'
        case 'neutral': return 'bg-gray-500/20 text-gray-300'
        default:        return 'bg-gray-700/40 text-gray-400'
    }
})

function metricVal(key: string): string {
    const m = analysis.value?.key_metrics
    if (!m || typeof m !== 'object') return '—'
    const v = (m as Record<string, unknown>)[key]
    if (!v) return '—'
    if (typeof v === 'object' && v !== null && 'value' in v) {
        return String((v as Record<string, unknown>)['value']) || '—'
    }
    return String(v)
}

function metricBeatMiss(key: string): 'beat' | 'miss' | 'inline' | 'unknown' | undefined {
    const m = analysis.value?.key_metrics
    if (!m || typeof m !== 'object') return undefined
    const v = (m as Record<string, unknown>)[key]
    if (typeof v === 'object' && v !== null && 'beat_miss' in v) {
        const bm = (v as Record<string, unknown>)['beat_miss']
        if (bm === 'beat' || bm === 'miss' || bm === 'inline' || bm === 'unknown') return bm
    }
    return undefined
}

function guidanceVal(): string {
    const m = analysis.value?.key_metrics
    if (!m || typeof m !== 'object') return '—'
    const g = (m as Record<string, unknown>)['guidance']
    if (typeof g === 'object' && g !== null) {
        const gObj = g as Record<string, unknown>
        return gObj['direction'] ? `${gObj['direction']}` : '—'
    }
    return '—'
}

// ── Actions ────────────────────────────────────────────────────────────────────

async function handleRunAnalysis(): Promise<void> {
    const ok = await store.runAnalysis(props.report.id)
    if (ok) {
        await store.streamAnalysis(props.report.id, locale.value, store.extendedThinking)
        await store.fetchAnalysis(props.report.id)
    }
}
</script>

<template>
    <div class="flex flex-col gap-4 h-full overflow-y-auto">
        <!-- Header row -->
        <div class="flex items-center justify-between">
            <div>
                <span class="font-mono text-lg font-bold text-violet-300">{{ report.ticker }}</span>
                <span class="text-sm text-gray-400 ml-2">{{ report.company_name }} · {{ report.period }}</span>
            </div>
            <div class="flex items-center gap-2">
                <!-- Sentiment badge -->
                <span
                    v-if="analysis?.sentiment && analysis.sentiment !== 'unknown'"
                    :class="['text-xs px-2 py-0.5 rounded-full font-medium', sentimentClass]"
                >
                    {{ t('earnings.analysis.sentiment') }}: {{ analysis.sentiment }}
                </span>
                <!-- Extended Thinking toggle -->
                <label
                    class="flex items-center gap-1.5 cursor-pointer select-none"
                    :title="t('earnings.analysis.extendedThinkingHint')"
                >
                    <span class="text-xs text-gray-400">{{ t('earnings.analysis.extendedThinking') }}</span>
                    <button
                        role="switch"
                        :aria-checked="store.extendedThinking"
                        :disabled="store.isAnalysing || store.isStreaming"
                        :class="[
                            'relative inline-flex h-4 w-7 items-center rounded-full transition-colors duration-200 focus:outline-none disabled:opacity-40 disabled:cursor-not-allowed',
                            store.extendedThinking ? 'bg-violet-500' : 'bg-gray-600'
                        ]"
                        @click="store.extendedThinking = !store.extendedThinking"
                    >
                        <span
                            :class="[
                                'inline-block h-2.5 w-2.5 rounded-full bg-white shadow transform transition-transform duration-200',
                                store.extendedThinking ? 'translate-x-3.5' : 'translate-x-0.5'
                            ]"
                        />
                    </button>
                </label>
                <!-- Run analysis button -->
                <button
                    :disabled="store.isAnalysing || store.isStreaming"
                    @click="handleRunAnalysis"
                    class="flex items-center gap-1.5 px-3 py-1.5 rounded bg-violet-600 hover:bg-violet-500 disabled:opacity-40 disabled:cursor-not-allowed text-xs font-medium text-white transition-colors"
                >
                    <Loader2 v-if="store.isAnalysing || store.isStreaming" :size="12" class="animate-spin" />
                    {{ (store.isAnalysing || store.isStreaming) ? t('earnings.analysis.running') : t('earnings.analysis.run') }}
                </button>
            </div>
        </div>

        <!-- Key metrics grid -->
        <div v-if="analysis" class="grid grid-cols-2 sm:grid-cols-3 gap-3">
            <EarningsMetricCard
                :label="t('earnings.analysis.revenue')"
                :value="metricVal('revenue')"
                :beat-miss="metricBeatMiss('revenue')"
            />
            <EarningsMetricCard
                :label="t('earnings.analysis.eps')"
                :value="metricVal('eps')"
                :beat-miss="metricBeatMiss('eps')"
            />
            <EarningsMetricCard
                :label="t('earnings.analysis.grossMargin')"
                :value="metricVal('gross_margin')"
            />
            <EarningsMetricCard
                :label="t('earnings.analysis.fcf')"
                :value="metricVal('free_cash_flow')"
            />
            <EarningsMetricCard
                :label="t('earnings.analysis.guidance')"
                :value="guidanceVal()"
            />
        </div>

        <!-- AI Summary -->
        <div v-if="renderedHtml" class="bg-gray-800/60 rounded-lg p-4">
            <h3 class="text-xs text-gray-400 uppercase tracking-wide mb-3">{{ t('earnings.analysis.summary') }}</h3>
            <!-- eslint-disable-next-line vue/no-v-html -->
            <div
                class="prose-earnings text-sm text-gray-200 leading-relaxed"
                v-html="renderedHtml"
            />
        </div>

        <!-- Placeholder when no analysis yet -->
        <div
            v-if="!analysis && !store.isStreaming && !store.isAnalysing"
            class="flex-1 flex items-center justify-center text-gray-500 text-sm"
        >
            {{ t('earnings.analysis.noReport') }}
        </div>
    </div>
</template>
