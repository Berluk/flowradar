<script setup lang="ts">
/**
 * EarningsUpload.vue — Multi-file drag-and-drop upload form.
 *
 * Accepts: PDF, XLSX, CSV, DOCX, TXT (up to 10 files, max 50 MB each).
 * Validates each file client-side before allowing upload.
 * Emits 'uploaded' on successful submit.
 */
import { ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { FileText, X, Upload, Loader2 } from 'lucide-vue-next'
import { useEarningsStore } from '../stores/earningsStore'

const { t } = useI18n()
const store = useEarningsStore()

const emit = defineEmits<{ uploaded: [] }>()

// ── Constants ──────────────────────────────────────────────────────────────────
const ALLOWED_EXTENSIONS = ['.pdf', '.xlsx', '.xls', '.csv', '.docx', '.txt']
const MAX_SIZE_BYTES = 50 * 1024 * 1024
const MAX_FILES = 10

// ── State ──────────────────────────────────────────────────────────────────────
const isDragging = ref(false)
const stagedFiles = ref<File[]>([])
const fileErrors = ref<Record<number, string>>({})
const ticker = ref('')
const companyName = ref('')
const period = ref('')
const reportType = ref<'quarterly' | 'annual' | 'other'>('quarterly')

// ── Computed ───────────────────────────────────────────────────────────────────
const hasInvalidFiles = computed(() => Object.keys(fileErrors.value).length > 0)

const canSubmit = computed(() =>
    stagedFiles.value.length > 0 &&
    !hasInvalidFiles.value &&
    ticker.value.trim().length > 0 &&
    companyName.value.trim().length > 0 &&
    period.value.trim().length > 0 &&
    !store.isUploading
)

// ── File validation ────────────────────────────────────────────────────────────
function validateFile(file: File, index: number): void {
    const ext = '.' + file.name.split('.').pop()?.toLowerCase()
    if (!ALLOWED_EXTENSIONS.includes(ext)) {
        fileErrors.value[index] = t('earnings.upload.errorExtension', { ext })
        return
    }
    if (file.size > MAX_SIZE_BYTES) {
        const mb = (file.size / (1024 * 1024)).toFixed(1)
        fileErrors.value[index] = t('earnings.upload.errorSize', { mb })
        return
    }
    delete fileErrors.value[index]
}

function addFiles(incoming: FileList | File[]): void {
    const toAdd = Array.from(incoming)
    const remaining = MAX_FILES - stagedFiles.value.length
    const accepted = toAdd.slice(0, remaining)
    accepted.forEach(file => {
        const idx = stagedFiles.value.length
        stagedFiles.value.push(file)
        validateFile(file, idx)
    })
}

function removeFile(index: number): void {
    stagedFiles.value.splice(index, 1)
    // Rebuild fileErrors with shifted indices
    const updated: Record<number, string> = {}
    Object.entries(fileErrors.value).forEach(([k, v]) => {
        const ki = parseInt(k)
        if (ki < index) updated[ki] = v
        else if (ki > index) updated[ki - 1] = v
    })
    fileErrors.value = updated
}

// ── Drag-and-drop ──────────────────────────────────────────────────────────────
function onDragOver(e: DragEvent): void {
    e.preventDefault()
    isDragging.value = true
}

function onDragLeave(): void {
    isDragging.value = false
}

function onDrop(e: DragEvent): void {
    e.preventDefault()
    isDragging.value = false
    if (e.dataTransfer?.files) addFiles(e.dataTransfer.files)
}

function onFileInput(e: Event): void {
    const input = e.target as HTMLInputElement
    if (input.files) addFiles(input.files)
    input.value = ''
}

// ── Submit ─────────────────────────────────────────────────────────────────────
async function submit(): Promise<void> {
    if (!canSubmit.value) return
    const formData = new FormData()
    formData.append('ticker', ticker.value.trim().toUpperCase())
    formData.append('company_name', companyName.value.trim())
    formData.append('period', period.value.trim())
    formData.append('report_type', reportType.value)
    stagedFiles.value.forEach(f => formData.append('files', f))

    const result = await store.uploadReport(formData)
    if (result) {
        stagedFiles.value = []
        fileErrors.value = {}
        ticker.value = ''
        companyName.value = ''
        period.value = ''
        reportType.value = 'quarterly'
        emit('uploaded')
    }
}

function formatSize(bytes: number): string {
    if (bytes < 1024) return `${bytes} B`
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
</script>

<template>
    <div class="flex flex-col gap-4">
        <h2 class="text-base font-semibold text-gray-100">{{ t('earnings.title') }}</h2>

        <!-- Drop zone -->
        <div
            class="border-2 border-dashed rounded-lg p-6 text-center cursor-pointer transition-colors"
            :class="isDragging ? 'border-violet-400 bg-violet-400/10' : 'border-gray-600 hover:border-gray-400'"
            @dragover="onDragOver"
            @dragleave="onDragLeave"
            @drop="onDrop"
            @click="($refs.fileInput as HTMLInputElement).click()"
        >
            <Upload class="mx-auto mb-2 text-gray-400" :size="28" />
            <p class="text-sm text-gray-300">{{ t('earnings.upload.dragDrop') }}</p>
            <p class="text-xs text-gray-500 mt-1">{{ t('earnings.upload.accepted') }}</p>
            <input
                ref="fileInput"
                type="file"
                multiple
                class="hidden"
                accept=".pdf,.xlsx,.xls,.csv,.docx,.txt"
                @change="onFileInput"
            />
        </div>

        <!-- Staged files -->
        <div v-if="stagedFiles.length > 0" class="flex flex-col gap-1">
            <div
                v-for="(file, i) in stagedFiles"
                :key="i"
                class="flex items-center gap-2 px-3 py-2 rounded bg-gray-800"
                :class="fileErrors[i] ? 'ring-1 ring-red-500' : ''"
            >
                <FileText class="text-gray-400 shrink-0" :size="16" />
                <span class="flex-1 text-sm text-gray-200 truncate">{{ file.name }}</span>
                <span class="text-xs text-gray-400 shrink-0">{{ formatSize(file.size) }}</span>
                <button @click.stop="removeFile(i)" class="text-gray-500 hover:text-red-400 shrink-0">
                    <X :size="14" />
                </button>
                <p v-if="fileErrors[i]" class="absolute mt-8 text-xs text-red-400">{{ fileErrors[i] }}</p>
            </div>
        </div>

        <!-- Form fields -->
        <div class="grid grid-cols-2 gap-3">
            <div>
                <label class="block text-xs text-gray-400 mb-1">{{ t('earnings.upload.ticker') }}</label>
                <input
                    v-model="ticker"
                    type="text"
                    maxlength="10"
                    placeholder="AAPL"
                    class="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-sm text-gray-100 focus:outline-none focus:border-violet-400 uppercase"
                    @input="ticker = ticker.toUpperCase()"
                />
            </div>
            <div>
                <label class="block text-xs text-gray-400 mb-1">{{ t('earnings.upload.period') }}</label>
                <input
                    v-model="period"
                    type="text"
                    maxlength="20"
                    placeholder="Q1-2026"
                    class="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-sm text-gray-100 focus:outline-none focus:border-violet-400"
                />
            </div>
            <div class="col-span-2">
                <label class="block text-xs text-gray-400 mb-1">{{ t('earnings.upload.company') }}</label>
                <input
                    v-model="companyName"
                    type="text"
                    maxlength="255"
                    placeholder="Apple Inc."
                    class="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-sm text-gray-100 focus:outline-none focus:border-violet-400"
                />
            </div>
            <div class="col-span-2">
                <label class="block text-xs text-gray-400 mb-1">{{ t('earnings.upload.reportType') }}</label>
                <select
                    v-model="reportType"
                    class="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-sm text-gray-100 focus:outline-none focus:border-violet-400"
                >
                    <option value="quarterly">{{ t('earnings.upload.quarterly') }}</option>
                    <option value="annual">{{ t('earnings.upload.annual') }}</option>
                    <option value="other">{{ t('earnings.upload.other') }}</option>
                </select>
            </div>
        </div>

        <!-- Error message -->
        <p v-if="store.error" class="text-xs text-red-400">{{ store.error }}</p>

        <!-- Submit -->
        <button
            :disabled="!canSubmit"
            @click="submit"
            class="flex items-center justify-center gap-2 w-full py-2 rounded bg-violet-600 hover:bg-violet-500 disabled:opacity-40 disabled:cursor-not-allowed text-sm font-medium text-white transition-colors"
        >
            <Loader2 v-if="store.isUploading" :size="16" class="animate-spin" />
            {{ store.isUploading ? t('earnings.upload.uploading') : t('earnings.upload.submit') }}
        </button>
    </div>
</template>
