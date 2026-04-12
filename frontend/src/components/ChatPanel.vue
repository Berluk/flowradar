<script setup lang="ts">
/**
 * ChatPanel.vue — Conversational AI interface for the portfolio assistant.
 *
 * Features:
 *   - Real-time SSE streaming of Claude responses (token by token)
 *   - Model toggle: Quick (Sonnet) / Deep (Opus) — per-message, mid-session
 *   - Locale toggle: EN / PL — forwards to backend so Claude responds in Polish
 *   - Model badge on each assistant message showing which model generated it
 *   - Session history sidebar — load or delete previous conversations
 *   - Markdown rendering via marked
 *   - Auto-scroll to latest message
 *   - Abort in-flight stream with Escape or ✕ button
 */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { marked } from 'marked'
import {
  Bot,
  ChevronRight,
  Loader2,
  MessageSquare,
  Paperclip,
  Plus,
  Send,
  Square,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  User,
  X,
} from 'lucide-vue-next'
import { useAssistantStore, ALLOWED_ATTACHMENT_TYPES, MAX_ATTACHMENTS } from '../stores/assistantStore'
import type { Attachment } from '../stores/assistantStore'

const { t, locale } = useI18n()
const store = useAssistantStore()

// ── Refs ──────────────────────────────────────────────────────────────────────
const inputText = ref('')
const messagesEndRef = ref<HTMLElement | null>(null)
const textareaRef = ref<HTMLTextAreaElement | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)
const fileError = ref<string | null>(null)
const isDragOver = ref(false)

// ── Accepted MIME types for the file input ────────────────────────────────────
const ACCEPTED_TYPES = ALLOWED_ATTACHMENT_TYPES.join(',')

// ── Read a File as base64 ─────────────────────────────────────────────────────
function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const result = reader.result as string
      // Strip the data-URL prefix ("data:<mime>;base64,") — keep only the base64 part.
      const base64 = result.split(',')[1] ?? ''
      resolve(base64)
    }
    reader.onerror = () => reject(new Error('Failed to read file'))
    reader.readAsDataURL(file)
  })
}

// ── Shared file processing logic ──────────────────────────────────────────────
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

// ── Handle file input change ──────────────────────────────────────────────────
async function handleFileSelect(e: Event): Promise<void> {
  const input = e.target as HTMLInputElement
  if (!input.files?.length) return
  await processFiles(Array.from(input.files))
  // Reset so the same file can be re-selected after removal.
  input.value = ''
}

// ── Drag and drop ─────────────────────────────────────────────────────────────
function handleDragOver(e: DragEvent): void {
  e.preventDefault()
  isDragOver.value = true
}

function handleDragLeave(e: DragEvent): void {
  // Only clear when leaving the root element — not when moving over children.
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

// ── Clipboard paste (images from screenshot or copy) ─────────────────────────
async function handlePaste(e: ClipboardEvent): Promise<void> {
  if (!e.clipboardData?.items.length) return
  const imageItems = Array.from(e.clipboardData.items).filter(
    (item) => (ALLOWED_ATTACHMENT_TYPES as readonly string[]).includes(item.type),
  )
  if (!imageItems.length) return
  // Only intercept when clipboard contains files — let normal text paste through.
  e.preventDefault()
  const files = imageItems
    .map((item) => item.getAsFile())
    .filter((f): f is File => f !== null)
  await processFiles(files)
}

// ── Markdown renderer ─────────────────────────────────────────────────────────
function renderMarkdown(content: string): string {
  return marked(content, { breaks: true, gfm: true }) as string
}

// ── Auto-scroll on new messages / streaming chunks ────────────────────────────
watch(
  () => store.messages,
  async () => {
    await nextTick()
    messagesEndRef.value?.scrollIntoView({ behavior: 'smooth' })
  },
  { deep: true },
)

// ── Send message ──────────────────────────────────────────────────────────────
async function handleSend(): Promise<void> {
  const text = inputText.value.trim()
  if ((!text && store.pendingAttachments.length === 0) || store.isStreaming) return
  fileError.value = null
  inputText.value = ''
  await store.sendMessage(text || t('assistant.chat.fileOnlyMessage'), locale.value)
}

function handleKeydown(e: KeyboardEvent): void {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    handleSend()
  }
  if (e.key === 'Escape' && store.isStreaming) {
    store.abortStream()
  }
}

// ── Model toggle ──────────────────────────────────────────────────────────────
function setModel(key: 'sonnet' | 'opus'): void {
  store.selectedModel = key
}

// ── Session management ────────────────────────────────────────────────────────
const showSidebar = ref(false)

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
  store.extraTickers = store.extraTickers.filter((t) => t !== ticker)
}

function handleExtraTickerKeydown(e: KeyboardEvent): void {
  if (e.key === 'Enter' || e.key === ',') {
    e.preventDefault()
    addExtraTicker()
  }
}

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
}

// ── Computed ──────────────────────────────────────────────────────────────────
const canSend = computed(
  () => (inputText.value.trim().length > 0 || store.pendingAttachments.length > 0) && !store.isStreaming,
)

const modelLabel = computed(() =>
  store.selectedModel === 'opus'
    ? t('assistant.chat.modelOpus')
    : t('assistant.chat.modelSonnet'),
)

// ── Load sessions on mount ────────────────────────────────────────────────────
onMounted(async () => {
  await store.fetchSessions()
  await store.fetchPositions()
})
</script>

<template>
  <div class="flex h-[calc(100vh-11rem)] gap-4">

    <!-- Sidebar — session history (collapsible on mobile) -->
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

    <!-- Main chat area — drag-and-drop target -->
    <div
      class="flex-1 flex flex-col gap-3 min-w-0 relative"
      @dragover="handleDragOver"
      @dragleave="handleDragLeave"
      @drop="handleDrop"
    >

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

      <!-- Toolbar -->
      <div class="flex items-center gap-2">

        <!-- Sidebar toggle -->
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

        <!-- New chat -->
        <button
          class="flex items-center gap-1 text-xs text-gray-500 hover:text-accent-cyan transition-colors"
          @click="handleNewChat"
        >
          <Plus class="w-3.5 h-3.5" />
          {{ t('assistant.chat.newChat') }}
        </button>

        <div class="flex-1" />

        <!-- Locale toggle (EN / PL) -->
        <div class="flex rounded-md overflow-hidden border border-border-subtle text-xs">
          <button
            :class="locale === 'en' ? 'bg-accent-cyan/15 text-accent-cyan' : 'text-gray-500 hover:text-gray-300'"
            class="px-2.5 py-1 transition-colors"
            @click="locale = 'en'"
          >
            EN
          </button>
          <button
            :class="locale === 'pl' ? 'bg-accent-cyan/15 text-accent-cyan' : 'text-gray-500 hover:text-gray-300'"
            class="px-2.5 py-1 transition-colors"
            @click="locale = 'pl'"
          >
            PL
          </button>
        </div>

        <!-- Model toggle -->
        <div class="flex rounded-md overflow-hidden border border-border-subtle text-xs">
          <button
            :class="store.selectedModel === 'sonnet' ? 'bg-accent-cyan/15 text-accent-cyan' : 'text-gray-500 hover:text-gray-300'"
            class="px-2.5 py-1 transition-colors"
            :title="t('assistant.chat.sonnetHint')"
            @click="setModel('sonnet')"
          >
            {{ t('assistant.chat.quick') }}
          </button>
          <button
            :class="store.selectedModel === 'opus' ? 'bg-purple-500/20 text-purple-300' : 'text-gray-500 hover:text-gray-300'"
            class="px-2.5 py-1 transition-colors"
            :title="t('assistant.chat.opusHint')"
            @click="setModel('opus')"
          >
            {{ t('assistant.chat.deep') }}
          </button>
        </div>
      </div>

      <!-- Messages area -->
      <div class="flex-1 overflow-y-auto space-y-4 pr-1 scroll-smooth">

        <!-- Empty state -->
        <div
          v-if="store.messages.length === 0"
          class="flex flex-col items-center justify-center h-full text-center gap-3 text-gray-600"
        >
          <Bot class="w-10 h-10 opacity-30" />
          <div>
            <p class="text-sm font-medium text-gray-500">{{ t('assistant.chat.emptyTitle') }}</p>
            <p class="text-xs mt-1">{{ t('assistant.chat.emptyHint') }}</p>
          </div>
        </div>

        <!-- Message list -->
        <div
          v-for="(msg, idx) in store.messages"
          :key="idx"
          class="flex gap-3"
          :class="msg.role === 'user' ? 'justify-end' : 'justify-start'"
        >
          <!-- Assistant avatar -->
          <div
            v-if="msg.role === 'assistant'"
            class="w-7 h-7 rounded-full bg-purple-500/20 flex items-center justify-center shrink-0 mt-0.5"
          >
            <Bot class="w-4 h-4 text-purple-400" />
          </div>

          <!-- Message bubble -->
          <div
            class="max-w-[80%] space-y-1"
            :class="msg.role === 'user' ? 'items-end' : 'items-start'"
          >
            <!-- Model badge (assistant only) -->
            <div
              v-if="msg.role === 'assistant' && msg.model_used"
              class="flex items-center gap-1"
            >
              <span
                class="text-[10px] px-1.5 py-0.5 rounded font-mono"
                :class="
                  msg.model_used === 'opus'
                    ? 'bg-purple-500/15 text-purple-400'
                    : 'bg-accent-cyan/10 text-accent-cyan/70'
                "
              >
                {{ msg.model_used === 'opus' ? t('assistant.chat.modelOpus') : t('assistant.chat.modelSonnet') }}
              </span>
            </div>

            <!-- Bubble body -->
            <div
              :class="
                msg.role === 'user'
                  ? 'bg-accent-cyan/10 text-gray-200 rounded-2xl rounded-tr-sm px-4 py-2.5 text-sm'
                  : 'bg-surface-700/60 text-gray-200 rounded-2xl rounded-tl-sm px-4 py-2.5 text-sm prose prose-invert prose-sm max-w-none'
              "
            >
              <!-- User messages: plain text -->
              <p v-if="msg.role === 'user'" class="whitespace-pre-wrap">{{ msg.content }}</p>

              <!-- Assistant messages: rendered Markdown -->
              <!-- eslint-disable-next-line vue/no-v-html -->
              <div
                v-else
                v-html="renderMarkdown(msg.content)"
              />

              <!-- Streaming cursor -->
              <span
                v-if="msg.role === 'assistant' && store.isStreaming && idx === store.messages.length - 1"
                class="inline-block w-2 h-4 bg-accent-cyan animate-pulse ml-0.5 align-text-bottom"
              />
            </div>

            <!-- Thumbs up/down rating (assistant messages only, after stream is done) -->
            <div
              v-if="msg.role === 'assistant' && msg.id && !(store.isStreaming && idx === store.messages.length - 1)"
              class="flex items-center gap-1 mt-0.5"
            >
              <button
                class="p-0.5 rounded transition-colors"
                :class="msg.user_rating === 1 ? 'text-green-400' : 'text-gray-600 hover:text-green-400'"
                :title="t('assistant.chat.rateUp')"
                @click="store.rateMessage(msg.id!, 1)"
              >
                <ThumbsUp class="w-3 h-3" />
              </button>
              <button
                class="p-0.5 rounded transition-colors"
                :class="msg.user_rating === -1 ? 'text-red-400' : 'text-gray-600 hover:text-red-400'"
                :title="t('assistant.chat.rateDown')"
                @click="store.rateMessage(msg.id!, -1)"
              >
                <ThumbsDown class="w-3 h-3" />
              </button>
            </div>
          </div>

          <!-- User avatar -->
          <div
            v-if="msg.role === 'user'"
            class="w-7 h-7 rounded-full bg-accent-cyan/10 flex items-center justify-center shrink-0 mt-0.5"
          >
            <User class="w-4 h-4 text-accent-cyan" />
          </div>
        </div>

        <!-- Error state -->
        <p v-if="store.streamError" class="text-xs text-red-400 text-center px-4">
          ⚠ {{ store.streamError }}
        </p>

        <!-- Scroll anchor -->
        <div ref="messagesEndRef" />
      </div>

      <!-- Extra tickers bar -->
      <div class="flex items-center gap-2 rounded-lg border border-violet-500/30 bg-violet-500/5 px-3 py-1.5">
        <!-- Label -->
        <span class="shrink-0 text-[10px] font-medium text-violet-400 uppercase tracking-wide">
          {{ t('assistant.chat.extraTickerHint') }}
        </span>

        <div class="w-px h-3 bg-violet-500/30 shrink-0" />

        <!-- Existing chips -->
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

        <!-- Add ticker input -->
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

      <!-- Input bar -->
      <div class="flex flex-col gap-1.5">

        <!-- Attachment chips (shown when files are attached) -->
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

        <!-- File error -->
        <p v-if="fileError" class="text-[11px] text-red-400 px-1">⚠ {{ fileError }}</p>

        <!-- Hidden file input -->
        <input
          ref="fileInputRef"
          type="file"
          class="hidden"
          :accept="ACCEPTED_TYPES"
          multiple
          @change="handleFileSelect"
        />

        <div class="flex gap-2 items-end">
          <!-- Attach file button -->
          <button
            :disabled="store.isStreaming || store.pendingAttachments.length >= MAX_ATTACHMENTS"
            class="w-10 h-10 rounded-xl bg-surface-700 hover:bg-surface-600 text-gray-400 hover:text-gray-200 flex items-center justify-center transition-colors disabled:opacity-30 disabled:cursor-not-allowed shrink-0"
            :title="t('assistant.chat.attachBtn')"
            @click="fileInputRef?.click()"
          >
            <Paperclip class="w-4 h-4" />
          </button>

          <div class="flex-1 relative">
            <textarea
              ref="textareaRef"
              v-model="inputText"
              rows="2"
              :placeholder="t('assistant.chat.placeholder')"
              :disabled="store.isStreaming"
              class="w-full bg-surface-700 border border-border-subtle rounded-xl px-4 py-2.5 text-sm text-gray-200 placeholder-gray-600 resize-none focus:outline-none focus:border-accent-cyan disabled:opacity-50 transition-colors"
              @keydown="handleKeydown"
              @paste="handlePaste"
            />
          </div>

          <!-- Send / Stop button -->
          <button
            v-if="!store.isStreaming"
            :disabled="!canSend"
            class="w-10 h-10 rounded-xl bg-accent-cyan/10 hover:bg-accent-cyan/20 text-accent-cyan flex items-center justify-center transition-colors disabled:opacity-30 disabled:cursor-not-allowed shrink-0"
            :title="t('assistant.chat.sendBtn')"
            @click="handleSend"
          >
            <Send class="w-4 h-4" />
          </button>
          <button
            v-else
            class="w-10 h-10 rounded-xl bg-red-500/10 hover:bg-red-500/20 text-red-400 flex items-center justify-center transition-colors shrink-0 animate-pulse"
            :title="t('assistant.chat.stopBtn')"
            @click="store.abortStream()"
          >
            <Square class="w-4 h-4" />
          </button>
        </div>
      </div>

      <!-- Active model indicator -->
      <p class="text-center text-[10px] text-gray-600 -mt-1">
        {{ t('assistant.chat.using') }}: <span class="font-mono">{{ modelLabel }}</span>
        · {{ t('assistant.chat.enterToSend') }}
      </p>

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
