<script setup lang="ts">
/**
 * BaseChatPanel.vue — Shared chat core for all FlowRadar assistant panels.
 *
 * Handles:
 *   - Message list with Markdown rendering (marked.parse, breaks, gfm)
 *   - Two streaming modes:
 *       Buffer mode  — streamingBuffer !== '' — live bubble below committed messages
 *       Inline mode  — streamingBuffer === '' — animated cursor on the last message
 *   - Typing indicator (isStreaming + no buffer yet)
 *   - Auto-scroll on messages / streaming changes
 *   - Auto-resize textarea on input (scrollHeight)
 *   - Enter/Shift+Enter/Escape keyboard shortcuts
 *   - Send / Stop button
 *   - Optional thumbs rating on assistant messages
 *   - Empty state, error banner, disabled guard
 *   - Named slots: toolbar, below-messages, input-prefix, input-actions
 */
import { computed, nextTick, ref, watch } from 'vue'
import { marked } from 'marked'
import { Bot, Loader2, Send, Square, ThumbsDown, ThumbsUp, User } from 'lucide-vue-next'
import type { BaseChatMessage } from '../types/chat'

// ── Props ─────────────────────────────────────────────────────────────────────
interface Props {
  // Data
  messages: BaseChatMessage[]
  /** '' = inline cursor mode; non-empty = live streaming bubble below messages */
  streamingBuffer: string
  isStreaming: boolean
  error: string | null

  // Config
  /** Required AND guard — e.g. session must exist (Crypto). True for panels without external guards. */
  canSend: boolean
  /** Extra OR condition — enables send even when textarea is empty (e.g. pending attachments). */
  extraCanSend?: boolean
  placeholder: string
  accentColor?: 'cyan' | 'yellow' | 'violet'
  showRating?: boolean
  emptyTitle: string
  emptyHint?: string

  // Disabled guard (e.g. earnings: analysis not yet run)
  disabled?: boolean
  disabledMessage?: string
}

const props = withDefaults(defineProps<Props>(), {
  accentColor: 'cyan',
  showRating: false,
  disabled: false,
})

// ── Emits ─────────────────────────────────────────────────────────────────────
const emit = defineEmits<{
  (e: 'send', text: string): void
  (e: 'abort'): void
  (e: 'rate', messageId: number, rating: -1 | 1): void
  /** Forwarded from the textarea — lets wrappers handle clipboard paste (portfolio assistant). */
  (e: 'textarea-paste', event: ClipboardEvent): void
}>()

// ── Refs ──────────────────────────────────────────────────────────────────────
const inputText = ref('')
const textareaRef = ref<HTMLTextAreaElement | null>(null)
const messagesEndRef = ref<HTMLElement | null>(null)

// ── Markdown ──────────────────────────────────────────────────────────────────
function renderMd(content: string): string {
  return marked.parse(content, { breaks: true, gfm: true }) as string
}

// ── Auto-scroll ───────────────────────────────────────────────────────────────
watch(
  [() => props.messages, () => props.streamingBuffer],
  async () => {
    await nextTick()
    messagesEndRef.value?.scrollIntoView({ behavior: 'smooth' })
  },
  { deep: true },
)

// ── Auto-resize textarea ──────────────────────────────────────────────────────
function resizeTextarea(): void {
  const el = textareaRef.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${el.scrollHeight}px`
}

// ── Effective send gate ───────────────────────────────────────────────────────
// canSend = required AND guard (e.g. session must exist)
// extraCanSend = OR condition (e.g. has attachments even with no text)
const effectiveCanSend = computed(() =>
  props.canSend && (inputText.value.trim().length > 0 || (props.extraCanSend ?? false)),
)

// ── Send / Abort ──────────────────────────────────────────────────────────────
function handleSend(): void {
  if (!effectiveCanSend.value) return
  const text = inputText.value.trim()
  inputText.value = ''
  if (textareaRef.value) {
    textareaRef.value.style.height = 'auto'
  }
  emit('send', text)
}

function handleKeydown(e: KeyboardEvent): void {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    handleSend()
  }
  if (e.key === 'Escape' && props.isStreaming) {
    emit('abort')
  }
}

// ── Accent colour helpers ─────────────────────────────────────────────────────
const userBubbleClass = computed(() => {
  switch (props.accentColor) {
    case 'yellow': return 'bg-yellow-500/10 border border-yellow-500/20 text-gray-100'
    case 'violet': return 'bg-violet-600/30 border border-violet-500/30 text-gray-100'
    default:       return 'bg-accent-cyan/10 border border-accent-cyan/15 text-gray-100'
  }
})

const sendBtnClass = computed(() => {
  switch (props.accentColor) {
    case 'yellow': return 'bg-yellow-500/20 text-yellow-300 hover:bg-yellow-500/30'
    case 'violet': return 'bg-violet-600 text-white hover:bg-violet-500'
    default:       return 'bg-accent-cyan/10 text-accent-cyan hover:bg-accent-cyan/20'
  }
})

const focusRingClass = computed(() => {
  switch (props.accentColor) {
    case 'yellow': return 'focus:border-yellow-500/50'
    case 'violet': return 'focus:border-violet-400'
    default:       return 'focus:border-accent-cyan'
  }
})

const streamingCursorClass = computed(() => {
  switch (props.accentColor) {
    case 'yellow': return 'bg-yellow-400'
    case 'violet': return 'bg-violet-400'
    default:       return 'bg-accent-cyan'
  }
})

const avatarAssistantClass = computed(() => {
  switch (props.accentColor) {
    case 'yellow': return 'bg-yellow-500/20'
    case 'violet': return 'bg-purple-500/20'
    default:       return 'bg-purple-500/20'
  }
})

const avatarIconClass = computed(() => {
  switch (props.accentColor) {
    case 'yellow': return 'text-yellow-400'
    case 'violet': return 'text-violet-400'
    default:       return 'text-purple-400'
  }
})

const avatarUserClass = computed(() => {
  switch (props.accentColor) {
    case 'yellow': return 'bg-yellow-500/10'
    case 'violet': return 'bg-violet-600/20'
    default:       return 'bg-accent-cyan/10'
  }
})

const avatarUserIconClass = computed(() => {
  switch (props.accentColor) {
    case 'yellow': return 'text-yellow-300'
    case 'violet': return 'text-violet-400'
    default:       return 'text-accent-cyan'
  }
})

// Inline-mode: show cursor on the last assistant message while streaming
const lastMsgIdx = computed(() => props.messages.length - 1)
function isLastStreaming(idx: number): boolean {
  return props.isStreaming && props.streamingBuffer === '' && idx === lastMsgIdx.value
}
</script>

<template>
  <div class="flex flex-col h-full gap-3">

    <!-- Toolbar slot (model toggle, market refresh, etc.) -->
    <div
      v-if="$slots.toolbar"
      class="flex items-center gap-2 shrink-0"
    >
      <slot name="toolbar" />
    </div>

    <!-- Disabled guard -->
    <div
      v-if="disabled"
      class="flex-1 flex items-center justify-center text-gray-500 text-sm"
    >
      {{ disabledMessage }}
    </div>

    <template v-else>

      <!-- ── Message list ──────────────────────────────────────────────────── -->
      <div class="flex-1 overflow-y-auto space-y-4 pr-1 scroll-smooth">

        <!-- Empty state -->
        <div
          v-if="messages.length === 0 && !isStreaming"
          class="flex flex-col items-center justify-center h-full text-center gap-3 text-gray-600"
        >
          <Bot class="w-10 h-10 opacity-30" />
          <div>
            <p class="text-sm font-medium text-gray-500">{{ emptyTitle }}</p>
            <p v-if="emptyHint" class="text-xs mt-1">{{ emptyHint }}</p>
          </div>
        </div>

        <!-- Committed messages -->
        <div
          v-for="(msg, idx) in messages"
          :key="idx"
          class="flex gap-3"
          :class="msg.role === 'user' ? 'justify-end' : 'justify-start'"
        >
          <!-- Assistant avatar -->
          <div
            v-if="msg.role === 'assistant'"
            class="w-7 h-7 rounded-full flex items-center justify-center shrink-0 mt-0.5"
            :class="avatarAssistantClass"
          >
            <Bot class="w-4 h-4" :class="avatarIconClass" />
          </div>

          <!-- Bubble + meta -->
          <div class="max-w-[80%] space-y-1">

            <!-- Model badge (assistant only) -->
            <div
              v-if="msg.role === 'assistant' && msg.modelUsed"
              class="flex items-center gap-1"
            >
              <span class="text-[10px] px-1.5 py-0.5 rounded font-mono bg-purple-500/15 text-purple-400">
                {{ msg.modelUsed }}
              </span>
            </div>

            <!-- Bubble body -->
            <div
              :class="
                msg.role === 'user'
                  ? [userBubbleClass, 'rounded-2xl rounded-tr-sm px-4 py-2.5 text-sm']
                  : 'bg-surface-700/60 text-gray-200 rounded-2xl rounded-tl-sm px-4 py-2.5 text-sm prose prose-invert prose-sm max-w-none'
              "
            >
              <p v-if="msg.role === 'user'" class="whitespace-pre-wrap">{{ msg.content }}</p>
              <!-- eslint-disable-next-line vue/no-v-html -->
              <div v-else v-html="renderMd(msg.content)" />

              <!-- Inline streaming cursor (inline mode only — streamingBuffer is empty) -->
              <span
                v-if="isLastStreaming(idx) && msg.role === 'assistant'"
                class="inline-block w-2 h-4 animate-pulse ml-0.5 align-text-bottom"
                :class="streamingCursorClass"
              />
            </div>

            <!-- Thumbs rating (assistant only, after streaming done) -->
            <div
              v-if="
                showRating &&
                msg.role === 'assistant' &&
                msg.id &&
                !isLastStreaming(idx)
              "
              class="flex items-center gap-1 mt-0.5"
            >
              <button
                class="p-0.5 rounded transition-colors"
                :class="msg.userRating === 1 ? 'text-green-400' : 'text-gray-600 hover:text-green-400'"
                @click="emit('rate', msg.id!, 1)"
              >
                <ThumbsUp class="w-3 h-3" />
              </button>
              <button
                class="p-0.5 rounded transition-colors"
                :class="msg.userRating === -1 ? 'text-red-400' : 'text-gray-600 hover:text-red-400'"
                @click="emit('rate', msg.id!, -1)"
              >
                <ThumbsDown class="w-3 h-3" />
              </button>
            </div>
          </div>

          <!-- User avatar -->
          <div
            v-if="msg.role === 'user'"
            class="w-7 h-7 rounded-full flex items-center justify-center shrink-0 mt-0.5"
            :class="avatarUserClass"
          >
            <User class="w-4 h-4" :class="avatarUserIconClass" />
          </div>
        </div>

        <!-- Buffer mode: live streaming bubble -->
        <div
          v-if="isStreaming && streamingBuffer"
          class="flex gap-3 justify-start"
        >
          <div
            class="w-7 h-7 rounded-full flex items-center justify-center shrink-0 mt-0.5"
            :class="avatarAssistantClass"
          >
            <Bot class="w-4 h-4" :class="avatarIconClass" />
          </div>
          <div class="max-w-[80%] bg-surface-700/60 text-gray-200 rounded-2xl rounded-tl-sm px-4 py-2.5 text-sm prose prose-invert prose-sm max-w-none">
            <!-- eslint-disable-next-line vue/no-v-html -->
            <div v-html="renderMd(streamingBuffer)" />
            <span
              class="inline-block w-2 h-4 animate-pulse ml-0.5 align-text-bottom"
              :class="streamingCursorClass"
            />
          </div>
        </div>

        <!-- Typing indicator: streaming started but no chunks yet -->
        <div
          v-if="isStreaming && !streamingBuffer && messages.length === 0"
          class="flex items-center gap-1 text-gray-500 text-xs"
        >
          <Loader2 class="w-3.5 h-3.5 animate-spin" />
          <span>…</span>
        </div>

        <!-- Error banner -->
        <p v-if="error" class="text-xs text-red-400 text-center px-4">⚠ {{ error }}</p>

        <!-- Scroll anchor -->
        <div ref="messagesEndRef" />
      </div>

      <!-- Below-messages slot (extra tickers bar in portfolio assistant) -->
      <slot name="below-messages" />

      <!-- ── Input bar ─────────────────────────────────────────────────────── -->
      <div class="flex flex-col gap-1.5 shrink-0">

        <!-- input-prefix slot (attachment chips, file error) -->
        <slot name="input-prefix" />

        <div class="flex gap-2 items-end">

          <!-- input-actions slot (paperclip button, etc.) -->
          <slot name="input-actions" />

          <!-- Textarea -->
          <div class="flex-1 relative">
            <textarea
              ref="textareaRef"
              v-model="inputText"
              rows="2"
              :placeholder="placeholder"
              :disabled="isStreaming"
              class="w-full resize-none rounded-xl border border-border-subtle bg-surface-700 px-4 py-2.5 text-sm text-gray-200 placeholder-gray-600 focus:outline-none disabled:opacity-40 transition-colors"
              :class="focusRingClass"
              style="max-height: 9rem; overflow-y: auto"
              @input="resizeTextarea"
              @keydown="handleKeydown"
              @paste="emit('textarea-paste', $event)"
            />
          </div>

          <!-- Send / Stop button -->
          <button
            v-if="!isStreaming"
            :disabled="!effectiveCanSend"
            class="w-10 h-10 rounded-xl flex items-center justify-center transition-colors disabled:opacity-30 disabled:cursor-not-allowed shrink-0"
            :class="sendBtnClass"
            @click="handleSend"
          >
            <Send class="w-4 h-4" />
          </button>
          <button
            v-else
            class="w-10 h-10 rounded-xl bg-red-500/20 text-red-400 hover:bg-red-500/30 flex items-center justify-center transition-colors shrink-0"
            @click="emit('abort')"
          >
            <Square class="w-4 h-4" />
          </button>

        </div>
      </div>

    </template>
  </div>
</template>
