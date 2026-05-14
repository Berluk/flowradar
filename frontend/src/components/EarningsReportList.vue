<script setup lang="ts">
/**
 * EarningsReportList.vue — List of uploaded earnings reports.
 *
 * Displays each report with ticker, period, file count, status badge, delete button.
 * Expanding a row shows the individual files with format icons.
 * Emits 'select' when a row is clicked.
 */
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { FileText, FileSpreadsheet, Trash2, ChevronDown, ChevronRight } from 'lucide-vue-next'
import type { EarningsReport } from '../stores/earningsStore'
import { useEarningsStore } from '../stores/earningsStore'

const { t } = useI18n()
const store = useEarningsStore()

const props = defineProps<{ reports: EarningsReport[] }>()
const emit = defineEmits<{ select: [report: EarningsReport] }>()

const expandedId = ref<number | null>(null)

function toggle(id: number): void {
    expandedId.value = expandedId.value === id ? null : id
}

async function handleDelete(report: EarningsReport, e: MouseEvent): Promise<void> {
    e.stopPropagation()
    if (!confirm(t('earnings.list.deleteConfirm'))) return
    await store.deleteReport(report.id)
}

function statusClass(status: EarningsReport['status']): string {
    switch (status) {
        case 'pending':    return 'bg-gray-600/30 text-gray-400'
        case 'processing': return 'bg-amber-500/20 text-amber-300 animate-pulse'
        case 'done':       return 'bg-green-500/20 text-green-300'
        case 'error':      return 'bg-red-500/20 text-red-400'
        default:           return 'bg-gray-600/30 text-gray-400'
    }
}

function formatIcon(fmt: string): typeof FileText {
    return fmt === 'xlsx' ? FileSpreadsheet : FileText
}
</script>

<template>
    <div class="flex flex-col gap-1 mt-2">
        <!-- Empty state -->
        <p v-if="reports.length === 0" class="text-sm text-gray-500 text-center py-6">
            {{ t('earnings.list.empty') }}
        </p>

        <div
            v-for="report in reports"
            :key="report.id"
            class="rounded-lg bg-gray-800 overflow-hidden"
        >
            <!-- Row header -->
            <button
                class="w-full flex items-center gap-3 px-3 py-2.5 hover:bg-gray-700 transition-colors text-left"
                @click="() => { toggle(report.id); emit('select', report) }"
            >
                <component
                    :is="expandedId === report.id ? ChevronDown : ChevronRight"
                    :size="14"
                    class="text-gray-400 shrink-0"
                />
                <span class="font-mono text-sm font-semibold text-violet-300 w-16 shrink-0">
                    {{ report.ticker }}
                </span>
                <span class="text-sm text-gray-200 flex-1 truncate">
                    {{ report.period }}
                    <span class="text-gray-400 text-xs ml-1">{{ report.report_type }}</span>
                </span>
                <span class="text-xs text-gray-400 shrink-0">
                    {{ report.files.length }} {{ report.files.length === 1 ? 'file' : 'files' }}
                </span>
                <span :class="['text-xs px-2 py-0.5 rounded-full shrink-0', statusClass(report.status)]">
                    {{ report.status }}
                </span>
                <button
                    class="text-gray-500 hover:text-red-400 shrink-0 p-1"
                    @click="(e) => handleDelete(report, e)"
                >
                    <Trash2 :size="14" />
                </button>
            </button>

            <!-- Expanded file list -->
            <div v-if="expandedId === report.id" class="px-4 pb-2 flex flex-col gap-1">
                <div
                    v-for="file in report.files"
                    :key="file.id"
                    class="flex items-center gap-2 text-xs text-gray-400 py-0.5"
                >
                    <component :is="formatIcon(file.file_format)" :size="12" class="shrink-0" />
                    <span class="truncate flex-1">{{ file.file_name }}</span>
                    <span class="shrink-0">{{ file.file_size_kb }} KB</span>
                    <span class="uppercase shrink-0 text-gray-500">{{ file.file_format }}</span>
                </div>
            </div>
        </div>
    </div>
</template>
