<script setup lang="ts">
import { ref, computed, useTemplateRef } from 'vue'
import { useI18n } from 'vue-i18n'
import { Upload, FileText, X } from 'lucide-vue-next'

const { t } = useI18n()

const props = defineProps<{
  loading?: boolean
  mode: 'main' | 'legacy' | 'beta'
}>()

const emit = defineEmits<{
  (e: 'upload', file: File): void
}>()

const dragOver = ref(false)
const selectedFile = ref<File | null>(null)
const fileInput = useTemplateRef<HTMLInputElement>('fileInput')

function onDrop(e: DragEvent) {
  dragOver.value = false
  const file = e.dataTransfer?.files[0]
  if (file && file.name.endsWith('.csv')) selectedFile.value = file
}

function onFileChange(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (file) selectedFile.value = file
}

function clearFile() {
  selectedFile.value = null
  if (fileInput.value) fileInput.value.value = ''
}

function openPicker() {
  fileInput.value?.click()
}

function upload() {
  if (selectedFile.value) emit('upload', selectedFile.value)
}

const lakeLabel = computed(() => props.mode === 'main'
  ? 'Main Lake (whale_pool_lake.parquet)'
  : props.mode === 'beta'
    ? 'Beta Lake (whale_pool_lake_beta.parquet)'
    : 'Legacy Lake (whale_pool_lake_legacy.parquet)'
)
const accentColor = computed(() =>
  props.mode === 'main' ? 'border-accent-cyan/40'
  : props.mode === 'beta' ? 'border-orange-500/40'
  : 'border-purple-500/40'
)
</script>

<template>
  <div class="panel p-4 space-y-3">
    <div class="flex items-center justify-between">
      <h3 class="text-sm font-semibold text-gray-300 flex items-center gap-2">
        <Upload class="w-4 h-4" :class="mode === 'main' ? 'text-accent-cyan' : mode === 'beta' ? 'text-orange-400' : 'text-purple-400'" />
        {{ t('upload.title') }} {{ lakeLabel }}
      </h3>
    </div>

    <!--
      Input is NOT display:none (blocks programmatic .click() in some browsers).
      Instead it's position:absolute with 0x0 size — invisible, doesn't take space,
      but browser accepts .click() calls on it.
    -->
    <input
      ref="fileInput"
      type="file"
      accept=".csv"
      style="position:absolute;width:1px;height:1px;opacity:0;overflow:hidden;pointer-events:none"
      tabindex="-1"
      aria-hidden="true"
      @change="onFileChange"
    />

    <!-- Drop zone — plain div, click calls openPicker() directly -->
    <div
      class="border-2 border-dashed rounded-lg px-6 py-8 text-center transition-all duration-200 cursor-pointer"
      :class="[dragOver ? 'border-accent-cyan/80 bg-accent-cyan/5' : accentColor, 'hover:bg-surface-700/30']"
      @click="openPicker"
      @dragover.prevent="dragOver = true"
      @dragleave="dragOver = false"
      @drop.prevent="onDrop"
    >
      <div v-if="!selectedFile">
        <FileText class="w-8 h-8 mx-auto mb-2 text-gray-600 pointer-events-none" />
        <p class="text-sm text-gray-400 pointer-events-none">
          {{ t('upload.dropText') }} <span class="font-mono text-gray-300">.csv</span> {{ t('upload.dropText2') }}
        </p>
        <p class="text-xs text-gray-600 mt-1 pointer-events-none">{{ t('upload.dropHint') }}</p>
      </div>
      <div v-else class="flex items-center justify-center gap-3 pointer-events-none">
        <FileText class="w-5 h-5 text-accent-cyan shrink-0" />
        <span class="text-sm font-mono text-gray-200 truncate max-w-xs">{{ selectedFile.name }}</span>
        <span class="text-xs text-gray-500">{{ (selectedFile.size / 1024).toFixed(1) }} KB</span>
      </div>
    </div>

    <!-- Buttons — completely separate from drop zone, no overlap possible -->
    <div class="flex gap-2">
      <button
        type="button"
        class="btn-primary flex-1"
        :disabled="!selectedFile || loading"
        @click.stop="upload"
      >
        <Upload class="w-4 h-4" />
        {{ loading ? t('upload.ingestingButton') : t('upload.ingestButton') }}
      </button>
      <button
        v-if="selectedFile"
        type="button"
        class="btn-secondary px-3"
        @click.stop="clearFile"
      >
        <X class="w-4 h-4" />
      </button>
    </div>
  </div>
</template>
