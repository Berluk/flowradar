<script setup lang="ts">
/**
 * EarningsChatPanel.vue — Earnings report chat wrapper.
 *
 * Delegates all chat core UI to BaseChatPanel.
 * Retains: hasAnalysis guard, clear session button, file attachment (base64).
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Paperclip, Trash2, X } from 'lucide-vue-next'
import { UploadCloud } from 'lucide-vue-next'
import { useEarningsStore } from '../stores/earningsStore'
import type { EarningsReport } from '../stores/earningsStore'
import { ALLOWED_ATTACHMENT_TYPES, MAX_ATTACHMENTS } from '../stores/assistantStore'
import type { Attachment } from '../stores/assistantStore'
import BaseChatPanel from './BaseChatPanel.vue'
import type { BaseChatMessage } from '../types/chat'

const { t, locale } = useI18n()
const store = useEarningsStore()

const props = defineProps<{ report: EarningsReport }>()

const hasAnalysis = computed(() => !!props.report.analysis?.ai_summary)

// ── File handling ─────────────────────────────────────────────────────────────
const fileInputRef = ref<HTMLInputElement | null>(null)
const pendingAttachments = ref<Attachment[]>([])
const fileError = ref<string | null>(null)
const ACCEPTED_TYPES = ALLOWED_ATTACHMENT_TYPES.join(',')

function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const result = reader.result as string
      const base64 = result.split(',')[1] ?? ''
      resolve(base64)
    }
    reader.onerror = () => reject(new Error('Failed to read file'))
    reader.readAsDataURL(file)
  })
}

async function processFiles(files: File[]): Promise<void> {
  fileError.value = null
  const remaining = MAX_ATTACHMENTS - pendingAttachments.value.length
  for (const file of files.slice(0, remaining)) {
    const mediaType = file.type as string
    if (!(ALLOWED_ATTACHMENT_TYPES as readonly string[]).includes(mediaType)) {
      fileError.value = t('assistant.chat.fileTypeError')
      continue
    }
    if (file.size > 20 * 1024 * 1024) {
      fileError.value = t('assistant.chat.fileSizeError')
      continue
    }
    try {
      const base64 = await readFileAsBase64(file)
      pendingAttachments.value = [...pendingAttachments.value, { name: file.name, media_type: mediaType, data: base64 }]
    } catch {
      fileError.value = t('assistant.chat.fileReadError')
    }
  }
}

async function handleFileSelect(e: Event): Promise<void> {
  const input = e.target as HTMLInputElement
  if (!input.files?.length) return
  await processFiles(Array.from(input.files))
  input.value = ''
}

function removeAttachment(idx: number): void {
  pendingAttachments.value = pendingAttachments.value.filter((_, i) => i !== idx)
}

// ── Drag-and-drop ─────────────────────────────────────────────────────────────
const isDragOver = ref(false)

function handleDragOver(e: DragEvent): void {
  e.preventDefault()
  isDragOver.value = true
}

function handleDragLeave(e: DragEvent): void {
  if (!(e.currentTarget as HTMLElement).contains(e.relatedTarget as Node | null)) {
    isDragOver.value = false
  }
}

async function handleDrop(e: DragEvent): Promise<void> {
  e.preventDefault()
  isDragOver.value = false
  if (!e.dataTransfer?.files.length) return
  await processFiles(Array.from(e.dataTransfer.files))
}

// ── Clipboard paste ───────────────────────────────────────────────────────────
async function handlePaste(e: ClipboardEvent): Promise<void> {
  if (!e.clipboardData?.items.length) return
  const imageItems = Array.from(e.clipboardData.items).filter(
    (item) => (ALLOWED_ATTACHMENT_TYPES as readonly string[]).includes(item.type),
  )
  if (!imageItems.length) return
  e.preventDefault()
  const files = imageItems
    .map((item) => item.getAsFile())
    .filter((f): f is File => f !== null)
  await processFiles(files)
}

// ── Mapped messages ───────────────────────────────────────────────────────────
const mappedMessages = computed<BaseChatMessage[]>(() =>
  store.chatMessages.map((msg) => ({
    id: msg.id,
    role: msg.role,
    content: msg.content,
  })),
)

// ── Send ──────────────────────────────────────────────────────────────────────
async function handleBaseSend(text: string): Promise<void> {
  const files = pendingAttachments.value.length > 0 ? [...pendingAttachments.value] : undefined
  pendingAttachments.value = []
  fileError.value = null
  await store.sendChatMessage(props.report.id, text, locale.value, files)
}

// ── Clear session ─────────────────────────────────────────────────────────────
async function clearSession(): Promise<void> {
  if (!store.currentSession) return
  if (!confirm(t('earnings.chat.deleteConfirm'))) return
  await store.deleteSession(store.currentSession.id)
}

// ── Load sessions on mount / report change ────────────────────────────────────
onMounted(async () => {
  if (hasAnalysis.value) {
    await store.fetchChatSessions(props.report.id)
  }
})

watch(() => props.report.id, async (newId) => {
  if (hasAnalysis.value) {
    await store.fetchChatSessions(newId)
  }
})
</script>

<template>
  <div
    class="flex flex-col h-full relative"
    @dragover="handleDragOver"
    @dragleave="handleDragLeave"
    @drop="handleDrop"
  >
    <!-- Drag overlay -->
    <Transition name="fade">
      <div
        v-if="isDragOver"
        class="absolute inset-0 z-20 rounded-xl border-2 border-dashed border-violet-500/60 bg-surface-800/90 flex flex-col items-center justify-center gap-2 pointer-events-none"
      >
        <UploadCloud class="w-8 h-8 text-violet-400/60" />
        <p class="text-sm text-violet-300/80 font-medium">{{ t('assistant.chat.dropHint') }}</p>
      </div>
    </Transition>

    <!-- Hidden file input -->
    <input
      ref="fileInputRef"
      type="file"
      class="hidden"
      :accept="ACCEPTED_TYPES"
      multiple
      @change="handleFileSelect"
    />

    <BaseChatPanel
      :messages="mappedMessages"
      :streaming-buffer="store.chatBuffer"
      :is-streaming="store.isChatStreaming"
      :error="store.error"
      :can-send="true"
      :extra-can-send="pendingAttachments.length > 0"
      :placeholder="t('earnings.chat.placeholder')"
      accent-color="violet"
      :empty-title="t('earnings.chat.empty')"
      :disabled="!hasAnalysis"
      :disabled-message="t('earnings.chat.noAnalysis')"
      @send="handleBaseSend"
      @abort="store.abortChatStream()"
      @textarea-paste="handlePaste"
    >
      <!-- Toolbar: clear session button -->
      <template #toolbar>
        <div class="flex-1" />
        <button
          v-if="store.currentSession"
          class="flex items-center gap-1 text-xs text-gray-500 hover:text-red-400 transition-colors p-1"
          :title="t('earnings.chat.deleteSession')"
          @click="clearSession"
        >
          <Trash2 :size="13" />
          {{ t('earnings.chat.deleteSession') }}
        </button>
      </template>

      <!-- Input prefix: attachment chips + file error -->
      <template #input-prefix>
        <div
          v-if="pendingAttachments.length > 0"
          class="flex flex-wrap items-center gap-1.5 px-1"
        >
          <span
            v-for="(att, idx) in pendingAttachments"
            :key="idx"
            class="inline-flex items-center gap-1 bg-surface-700 border border-border-subtle text-gray-300 text-[11px] rounded-md px-2 py-1 max-w-[180px]"
          >
            <span class="truncate">{{ att.name }}</span>
            <button
              class="text-gray-500 hover:text-red-400 transition-colors shrink-0"
              @click="removeAttachment(idx)"
            >
              <X class="w-3 h-3" />
            </button>
          </span>
        </div>
        <p v-if="fileError" class="text-[11px] text-red-400 px-1">⚠ {{ fileError }}</p>
      </template>

      <!-- Input actions: paperclip -->
      <template #input-actions>
        <button
          :disabled="store.isChatStreaming || pendingAttachments.length >= MAX_ATTACHMENTS"
          class="w-10 h-10 rounded-xl bg-surface-700 hover:bg-surface-600 text-gray-400 hover:text-gray-200 flex items-center justify-center transition-colors disabled:opacity-30 disabled:cursor-not-allowed shrink-0"
          :title="t('assistant.chat.attachBtn')"
          @click="fileInputRef?.click()"
        >
          <Paperclip class="w-4 h-4" />
        </button>
      </template>

    </BaseChatPanel>
  </div>
</template>
