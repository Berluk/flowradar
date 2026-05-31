<script setup lang="ts">
/**
 * ChatPanel.vue — Portfolio Assistant chat wrapper.
 *
 * Delegates all chat core UI to BaseChatPanel.
 * Retains: session sidebar, extra-tickers bar, drag-and-drop, clipboard paste,
 * file attachment (base64), model toggle, rating wiring.
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  ChevronRight,
  Loader2,
  MessageSquare,
  Paperclip,
  Plus,
  Trash2,
  X,
} from 'lucide-vue-next'
import { useAssistantStore, ALLOWED_ATTACHMENT_TYPES, MAX_ATTACHMENTS } from '../stores/assistantStore'
import type { Attachment, SessionIntentData } from '../stores/assistantStore'
import BaseChatPanel from './BaseChatPanel.vue'
import SessionIntentModal from './SessionIntentModal.vue'
import type { BaseChatMessage } from '../types/chat'

const { t, locale } = useI18n()
const store = useAssistantStore()

// ── File handling ─────────────────────────────────────────────────────────────
const fileInputRef = ref<HTMLInputElement | null>(null)
const fileError = ref<string | null>(null)
const isDragOver = ref(false)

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
  const remaining = MAX_ATTACHMENTS - store.pendingAttachments.length
  const filesToProcess = files.slice(0, remaining)

  for (const file of filesToProcess) {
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
      const att: Attachment = { name: file.name, media_type: mediaType, data: base64 }
      store.addAttachment(att)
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
  store.messages.map((msg) => ({
    id: msg.id ?? null,
    role: msg.role,
    content: msg.content,
    modelUsed: msg.model_used || undefined,
    userRating: msg.user_rating,
  })),
)

// ── Send ──────────────────────────────────────────────────────────────────────
async function handleBaseSend(text: string): Promise<void> {
  fileError.value = null
  await store.sendMessage(text || t('assistant.chat.fileOnlyMessage'), locale.value)
}

// ── Model toggle ──────────────────────────────────────────────────────────────
function setModel(key: 'sonnet' | 'opus'): void {
  store.selectedModel = key
}

// ── Session management ────────────────────────────────────────────────────────
const showSidebar = ref(false)
const showIntentModal = ref(false)

const portfolioTickers = computed<string[]>(() =>
  store.positions.map((p) => p.ticker),
)

async function handleLoadSession(id: number): Promise<void> {
  await store.loadSession(id)
  showSidebar.value = false
}

async function handleDeleteSession(id: number): Promise<void> {
  await store.deleteSession(id)
}

function handleNewChat(): void {
  store.startNewConversation()
  showSidebar.value = false
  showIntentModal.value = true
}

function handleIntentSubmit(intent: SessionIntentData): void {
  store.setPendingIntent(intent)
  showIntentModal.value = false
}

function handleIntentSkip(): void {
  store.setPendingIntent(null)
  showIntentModal.value = false
}

// ── Extra tickers ─────────────────────────────────────────────────────────────
const extraTickerInput = ref('')

function addExtraTicker(): void {
  const ticker = extraTickerInput.value.trim().toUpperCase()
  if (!ticker || store.extraTickers.includes(ticker)) {
    extraTickerInput.value = ''
    return
  }
  store.extraTickers = [...store.extraTickers, ticker]
  extraTickerInput.value = ''
  if (!store.isStreaming) {
    store.sendMessage(t('assistant.chat.autoAnalyzeMsg', { ticker }), locale.value)
  }
}

function analyzeExtraTicker(ticker: string): void {
  if (!store.isStreaming) {
    store.sendMessage(t('assistant.chat.autoAnalyzeMsg', { ticker }), locale.value)
  }
}

function removeExtraTicker(ticker: string): void {
  store.extraTickers = store.extraTickers.filter((tk) => tk !== ticker)
}

function handleExtraTickerKeydown(e: KeyboardEvent): void {
  if (e.key === 'Enter' || e.key === ',') {
    e.preventDefault()
    addExtraTicker()
  }
}

// ── onMounted ─────────────────────────────────────────────────────────────────
onMounted(async () => {
  await store.fetchSessions()
  await store.fetchPositions()
})
</script>

<template>
  <!-- Session Intent Modal — shown on New Chat before any message is sent -->
  <SessionIntentModal
    v-if="showIntentModal"
    :portfolio-tickers="portfolioTickers"
    @submit="handleIntentSubmit"
    @skip="handleIntentSkip"
  />

  <div
    class="flex h-[calc(100vh-11rem)] gap-4"
    @dragover="handleDragOver"
    @dragleave="handleDragLeave"
    @drop="handleDrop"
  >

    <!-- Sidebar — session history -->
    <aside
      :class="showSidebar ? 'w-64' : 'w-0 overflow-hidden'"
      class="shrink-0 transition-all duration-200 flex flex-col gap-2"
    >
      <div class="flex items-center justify-between px-1">
        <span class="text-xs font-semibold text-gray-400">{{ t('assistant.chat.sessions') }}</span>
        <button
          class="text-xs text-accent-cyan hover:text-cyan-300 flex items-center gap-0.5"
          @click="handleNewChat"
        >
          <Plus class="w-3.5 h-3.5" />
          {{ t('assistant.chat.newChat') }}
        </button>
      </div>

      <div class="flex-1 overflow-y-auto space-y-1 pr-1">
        <div
          v-if="store.sessionsLoading"
          class="text-xs text-gray-600 text-center py-4"
        >
          <Loader2 class="w-3.5 h-3.5 animate-spin inline" />
        </div>
        <div
          v-for="session in store.sessions"
          :key="session.id"
          class="group flex items-center gap-1 rounded-lg px-2 py-1.5 cursor-pointer transition-colors"
          :class="
            store.currentSessionId === session.id
              ? 'bg-accent-cyan/10 text-accent-cyan'
              : 'hover:bg-surface-700 text-gray-400'
          "
          @click="handleLoadSession(session.id)"
        >
          <MessageSquare class="w-3 h-3 shrink-0" />
          <span class="flex-1 truncate text-xs">{{ session.title || t('assistant.chat.untitled') }}</span>
          <button
            class="opacity-0 group-hover:opacity-100 text-gray-600 hover:text-red-400 transition-colors"
            @click.stop="handleDeleteSession(session.id)"
          >
            <Trash2 class="w-3 h-3" />
          </button>
        </div>
        <p v-if="!store.sessionsLoading && store.sessions.length === 0" class="text-xs text-gray-600 italic text-center py-4">
          {{ t('assistant.chat.noSessions') }}
        </p>
      </div>
    </aside>

    <!-- Main chat area -->
    <div class="flex-1 min-w-0 relative flex flex-col">

      <!-- Drag overlay -->
      <Transition name="fade">
        <div
          v-if="isDragOver"
          class="absolute inset-0 z-20 rounded-xl border-2 border-dashed border-accent-cyan/60 bg-surface-800/90 flex flex-col items-center justify-center gap-2 pointer-events-none"
        >
          <Paperclip class="w-8 h-8 text-accent-cyan/60" />
          <p class="text-sm text-accent-cyan/80 font-medium">{{ t('assistant.chat.dropHint') }}</p>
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
        streaming-buffer=""
        :is-streaming="store.isStreaming"
        :error="store.streamError"
        :can-send="true"
        :extra-can-send="store.pendingAttachments.length > 0"
        :placeholder="t('assistant.chat.placeholder')"
        accent-color="cyan"
        :show-rating="true"
        :empty-title="t('assistant.chat.emptyTitle')"
        :empty-hint="t('assistant.chat.emptyHint')"
        @send="handleBaseSend"
        @abort="store.abortStream()"
        @rate="(id, rating) => store.rateMessage(id, rating)"
        @textarea-paste="handlePaste"
      >
        <!-- Toolbar: sidebar toggle + new chat + locale + model -->
        <template #toolbar>
          <button
            class="text-gray-500 hover:text-gray-300 transition-colors"
            :title="t('assistant.chat.sessions')"
            @click="showSidebar = !showSidebar"
          >
            <ChevronRight
              class="w-4 h-4 transition-transform"
              :class="showSidebar ? 'rotate-180' : ''"
            />
          </button>

          <button
            class="flex items-center gap-1 text-xs text-gray-500 hover:text-accent-cyan transition-colors"
            @click="handleNewChat"
          >
            <Plus class="w-3.5 h-3.5" />
            {{ t('assistant.chat.newChat') }}
          </button>

          <div class="flex-1" />

          <!-- Locale toggle -->
          <div class="flex rounded-md overflow-hidden border border-border-subtle text-xs">
            <button
              :class="locale === 'en' ? 'bg-accent-cyan/15 text-accent-cyan' : 'text-gray-500 hover:text-gray-300'"
              class="px-2.5 py-1 transition-colors"
              @click="locale = 'en'"
            >EN</button>
            <button
              :class="locale === 'pl' ? 'bg-accent-cyan/15 text-accent-cyan' : 'text-gray-500 hover:text-gray-300'"
              class="px-2.5 py-1 transition-colors"
              @click="locale = 'pl'"
            >PL</button>
          </div>

          <!-- Model toggle -->
          <div class="flex rounded-md overflow-hidden border border-border-subtle text-xs">
            <button
              :class="store.selectedModel === 'sonnet' ? 'bg-accent-cyan/15 text-accent-cyan' : 'text-gray-500 hover:text-gray-300'"
              class="px-2.5 py-1 transition-colors"
              :title="t('assistant.chat.sonnetHint')"
              @click="setModel('sonnet')"
            >{{ t('assistant.chat.quick') }}</button>
            <button
              :class="store.selectedModel === 'opus' ? 'bg-purple-500/20 text-purple-300' : 'text-gray-500 hover:text-gray-300'"
              class="px-2.5 py-1 transition-colors"
              :title="t('assistant.chat.opusHint')"
              @click="setModel('opus')"
            >{{ t('assistant.chat.deep') }}</button>
          </div>
        </template>

        <!-- Below-messages: extra tickers bar -->
        <template #below-messages>
          <div class="flex items-center gap-2 rounded-lg border border-violet-500/30 bg-violet-500/5 px-3 py-1.5">
            <span class="shrink-0 text-[10px] font-medium text-violet-400 uppercase tracking-wide">
              {{ t('assistant.chat.extraTickerHint') }}
            </span>
            <div class="w-px h-3 bg-violet-500/30 shrink-0" />
            <div class="flex flex-wrap items-center gap-1">
              <span
                v-for="ticker in store.extraTickers"
                :key="ticker"
                class="inline-flex items-center gap-0.5 bg-violet-500/20 text-violet-200 text-[11px] font-mono font-bold px-2 py-0.5 rounded border border-violet-500/30"
              >
                <button
                  class="hover:text-white transition-colors cursor-pointer"
                  :title="t('assistant.chat.autoAnalyzeMsg', { ticker })"
                  @click="analyzeExtraTicker(ticker)"
                >{{ ticker }}</button>
                <button
                  class="ml-0.5 text-violet-400 hover:text-red-400 transition-colors"
                  @click="removeExtraTicker(ticker)"
                >
                  <X class="w-2.5 h-2.5" />
                </button>
              </span>
            </div>
            <div class="flex items-center gap-1 ml-auto">
              <input
                v-model="extraTickerInput"
                type="text"
                maxlength="10"
                :placeholder="t('assistant.chat.extraTickerPlaceholder')"
                class="h-6 w-28 rounded border border-violet-500/40 bg-surface-700 px-2 text-xs font-mono font-semibold text-gray-200 placeholder-violet-400/50 uppercase focus:outline-none focus:border-violet-400 focus:bg-surface-600 transition-all"
                @keydown="handleExtraTickerKeydown"
                @blur="addExtraTicker"
              />
              <button
                v-if="extraTickerInput.trim()"
                class="flex items-center justify-center w-6 h-6 rounded bg-violet-500/20 text-violet-300 hover:bg-violet-500/40 hover:text-violet-100 transition-colors"
                @click="addExtraTicker"
              >
                <Plus class="w-3 h-3" />
              </button>
            </div>
          </div>
        </template>

        <!-- Input prefix: intent badge + attachment chips + file error -->
        <template #input-prefix>
          <!-- Pending intent badge — visible until first message is sent -->
          <div
            v-if="store.pendingIntent && !store.currentSessionId"
            class="flex items-center gap-2 px-1 mb-1"
          >
            <div class="flex items-center gap-1.5 bg-blue-600/15 border border-blue-500/30 text-blue-300 text-[11px] rounded-lg px-2.5 py-1.5 max-w-full">
              <span class="text-blue-400 shrink-0">{{ t(`assistant.intent.goals.${store.pendingIntent.goal}`) }}</span>
              <span v-if="store.pendingIntent.focus_ticker" class="font-mono font-bold text-white border-l border-blue-500/30 pl-1.5">
                {{ store.pendingIntent.focus_ticker }}
              </span>
              <span v-if="store.pendingIntent.risk_flag" class="text-amber-400 shrink-0">⚠️</span>
              <span class="border-l border-blue-500/30 pl-1.5 text-blue-400/70 shrink-0">{{ t(`assistant.intent.horizons.${store.pendingIntent.horizon}`) }}</span>
              <button
                class="ml-1 text-blue-400/50 hover:text-blue-200 transition-colors shrink-0"
                :title="t('assistant.intent.editIntent')"
                @click="showIntentModal = true"
              >
                ✏️
              </button>
              <button
                class="text-blue-400/50 hover:text-red-400 transition-colors shrink-0"
                :title="t('assistant.intent.clearIntent')"
                @click="store.setPendingIntent(null)"
              >
                <X class="w-3 h-3" />
              </button>
            </div>
          </div>
          <div
            v-if="store.pendingAttachments.length > 0"
            class="flex flex-wrap items-center gap-1.5 px-1"
          >
            <span
              v-for="(att, idx) in store.pendingAttachments"
              :key="idx"
              class="inline-flex items-center gap-1 bg-surface-700 border border-border-subtle text-gray-300 text-[11px] rounded-md px-2 py-1 max-w-[180px]"
            >
              <span class="truncate">{{ att.name }}</span>
              <button
                class="text-gray-500 hover:text-red-400 transition-colors shrink-0"
                :title="t('assistant.chat.removeAttachment')"
                @click="store.removeAttachment(idx)"
              >
                <X class="w-3 h-3" />
              </button>
            </span>
          </div>
          <p v-if="fileError" class="text-[11px] text-red-400 px-1">⚠ {{ fileError }}</p>
        </template>

        <!-- Input actions: paperclip button -->
        <template #input-actions>
          <button
            :disabled="store.isStreaming || store.pendingAttachments.length >= MAX_ATTACHMENTS"
            class="w-10 h-10 rounded-xl bg-surface-700 hover:bg-surface-600 text-gray-400 hover:text-gray-200 flex items-center justify-center transition-colors disabled:opacity-30 disabled:cursor-not-allowed shrink-0"
            :title="t('assistant.chat.attachBtn')"
            @click="fileInputRef?.click()"
          >
            <Paperclip class="w-4 h-4" />
          </button>
        </template>

      </BaseChatPanel>
    </div>
  </div>
</template>

<style scoped>
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.15s ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
</style>
