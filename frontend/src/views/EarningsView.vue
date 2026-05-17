<script setup lang="ts">
/**
 * EarningsView.vue — Main view for the Earnings Analyzer feature.
 *
 * Two-panel layout:
 *   Left (1/3): EarningsUpload + EarningsReportList
 *   Right (2/3): tabbed — Analysis | Discussion (when a report is selected)
 */
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { History } from 'lucide-vue-next'
import { useEarningsStore } from '../stores/earningsStore'
import type { EarningsReport } from '../stores/earningsStore'
import EarningsUpload from '../components/EarningsUpload.vue'
import EarningsReportList from '../components/EarningsReportList.vue'
import EarningsAnalysisPanel from '../components/EarningsAnalysisPanel.vue'
import EarningsChatPanel from '../components/EarningsChatPanel.vue'

const { t } = useI18n()
const router = useRouter()
const store = useEarningsStore()

const activeTab = ref<'analysis' | 'discussion'>('analysis')

onMounted(() => {
    store.fetchReports()
})

function handleSelect(report: EarningsReport): void {
    store.selectReport(report)
    activeTab.value = 'analysis'
    // Proactively load fresh data from DB for both panels
    store.fetchAnalysis(report.id)
    if (report.analysis?.ai_summary) {
        store.fetchChatSessions(report.id)
    }
}

async function handleUploaded(): Promise<void> {
    await store.fetchReports()
}
</script>

<template>
    <div class="flex h-full gap-4 p-4 bg-gray-900 text-gray-100 min-h-0">
        <!-- Left panel -->
        <div class="w-1/3 flex flex-col gap-4 overflow-y-auto min-h-0">
            <!-- Left panel header with History button -->
            <div class="flex items-center justify-between">
                <span class="text-xs font-semibold text-gray-500 uppercase tracking-wider">
                    {{ t('earnings.title') }}
                </span>
                <button
                    class="flex items-center gap-1.5 text-xs text-gray-400 hover:text-violet-400 border border-border-subtle rounded-lg px-3 py-1.5 transition-colors"
                    @click="router.push('/earnings-history')"
                >
                    <History class="w-3.5 h-3.5" />
                    {{ t('earnings.history.title') }}
                </button>
            </div>
            <EarningsUpload @uploaded="handleUploaded" />
            <EarningsReportList
                :reports="store.reports"
                @select="handleSelect"
            />
        </div>

        <!-- Right panel -->
        <div class="flex-1 flex flex-col min-h-0 bg-gray-850 rounded-lg overflow-hidden">
            <!-- Empty right state -->
            <div
                v-if="!store.selectedReport"
                class="flex-1 flex items-center justify-center text-gray-500 text-sm"
            >
                {{ t('earnings.analysis.noReport') }}
            </div>

            <template v-else>
                <!-- Tab bar -->
                <div class="flex border-b border-gray-700 shrink-0">
                    <button
                        v-for="tab in (['analysis', 'discussion'] as const)"
                        :key="tab"
                        :class="[
                            'px-5 py-3 text-sm font-medium transition-colors',
                            activeTab === tab
                                ? 'text-violet-300 border-b-2 border-violet-400'
                                : 'text-gray-400 hover:text-gray-200'
                        ]"
                        @click="activeTab = tab"
                    >
                        {{ tab === 'analysis' ? t('earnings.analysis.tabAnalysis') : t('earnings.analysis.tabDiscussion') }}
                    </button>
                </div>

                <!-- Tab content -->
                <div class="flex-1 overflow-hidden p-4">
                    <EarningsAnalysisPanel
                        v-if="activeTab === 'analysis'"
                        :report="store.selectedReport"
                    />
                    <EarningsChatPanel
                        v-else
                        :report="store.selectedReport"
                    />
                </div>
            </template>
        </div>
    </div>
</template>
