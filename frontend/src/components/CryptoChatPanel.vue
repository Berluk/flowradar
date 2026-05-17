<script setup lang="ts">
/**
 * CryptoChatPanel.vue — Multi-turn chat interface for the RWA tokenization assistant.
 *
 * Features:
 *  - Message history with Markdown rendering
 *  - Textarea + Send (Enter / Shift+Enter for newline)
 *  - Model toggle (Sonnet / Opus)
 *  - "Refresh market data" button with timestamp
 *  - File upload (PDF, TXT, DOCX, MD) — paperclip icon
 */
import { computed, nextTick, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { marked } from 'marked'
import { Send, Loader2, RefreshCw, Paperclip } from 'lucide-vue-next'
import { useCryptoStore } from '../stores/cryptoStore'
import type { ModelKey } from '../stores/cryptoStore'

const { t, locale } = useI18n()
const store = useCryptoStore()

const inputText = ref('')
const messagesEnd = ref<HTMLElement | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)

const sessionId = computed(() => store.activeSession?.id ?? null)

// Auto-scroll on new messages or streaming content
watch(
    [() => store.messages.length, () => store.streamingContent],
    async () => {
        await nextTick()
        messagesEnd.value?.scrollIntoView({ behavior: 'smooth' })
    },
)

async function send(): Promise<void> {
    const text = inputText.value.trim()
    if (!text || store.isStreaming || !sessionId.value) return
    inputText.value = ''
    await store.sendMessage(sessionId.value, text, locale.value)
}

function onKeydown(e: KeyboardEvent): void {
    if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault()
        send()
    }
}

async function refreshMarket(): Promise<void> {
    await store.fetchMarketContext()
}

function triggerFileInput(): void {
    fileInputRef.value?.click()
}

async function onFileSelected(e: Event): Promise<void> {
    const input = e.target as HTMLInputElement
    const file = input.files?.[0]
    if (!file || !sessionId.value) return
    input.value = ''
    await store.uploadFile(sessionId.value, file)
}

function renderMd(text: string): string {
    return marked.parse(text) as string
}

const models: { key: ModelKey; label: string }[] = [
    { key: 'sonnet', label: 'Sonnet' },
    { key: 'opus', label: 'Opus' },
]
</script>

<template>
    <div class="flex flex-col h-full">

        <!-- Toolbar -->
        <div class="flex items-center gap-2 px-3 py-2 border-b border-gray-700 shrink-0">
            <!-- Model toggle -->
            <span class="text-xs text-gray-400">{{ t('crypto.modelToggle') }}:</span>
            <div class="flex gap-1">
                <button
                    v-for="m in models"
                    :key="m.key"
                    :class="[
                        'px-2 py-0.5 rounded text-xs font-medium transition-colors',
                        store.selectedModel === m.key
                            ? 'bg-yellow-500/20 text-yellow-300 border border-yellow-500/40'
                            : 'text-gray-500 hover:text-gray-300 border border-transparent',
                    ]"
                    @click="store.selectedModel = m.key"
                >
                    {{ m.label }}
                </button>
            </div>

            <div class="flex-1" />

            <!-- Market context refresh -->
            <button
                class="flex items-center gap-1 text-xs text-gray-400 hover:text-yellow-300 transition-colors"
                :disabled="store.isLoadingMarket"
                @click="refreshMarket"
            >
                <RefreshCw
                    :size="13"
                    :class="store.isLoadingMarket ? 'animate-spin' : ''"
                />
                <span v-if="store.marketContextUpdatedAt" class="hidden sm:inline">
                    {{ t('crypto.contextUpdated', { time: store.marketContextUpdatedAt }) }}
                </span>
                <span v-else class="hidden sm:inline">{{ t('crypto.refreshMarket') }}</span>
            </button>
        </div>

        <!-- Message list -->
        <div class="flex-1 overflow-y-auto p-3 flex flex-col gap-3">
            <!-- Empty state -->
            <p
                v-if="store.messages.length === 0 && !store.isStreaming"
                class="text-center text-xs text-gray-500 mt-8"
            >
                {{ t('crypto.placeholder') }}
            </p>

            <!-- Messages -->
            <div
                v-for="msg in store.messages"
                :key="msg.id"
                :class="[
                    'max-w-[85%] rounded-lg px-3 py-2 text-sm',
                    msg.role === 'user'
                        ? 'self-end bg-yellow-500/10 text-gray-100 border border-yellow-500/20'
                        : 'self-start bg-gray-800 text-gray-100 border border-gray-700',
                ]"
            >
                <!-- User messages: plain text -->
                <p v-if="msg.role === 'user'" class="whitespace-pre-wrap break-words">{{ msg.content }}</p>
                <!-- Assistant messages: Markdown rendered -->
                <!-- eslint-disable-next-line vue/no-v-html -->
                <div v-else class="prose-crypto leading-relaxed" v-html="renderMd(msg.content)" />
                <!-- Model badge for assistant turns -->
                <span
                    v-if="msg.role === 'assistant' && msg.model_used"
                    class="block mt-1.5 text-[10px] text-gray-600"
                >
                    {{ msg.model_used }}
                </span>
            </div>

            <!-- Streaming bubble -->
            <div
                v-if="store.isStreaming && store.streamingContent"
                class="self-start max-w-[85%] rounded-lg px-3 py-2 text-sm bg-gray-800 text-gray-100 border border-gray-700"
            >
                <!-- eslint-disable-next-line vue/no-v-html -->
                <div class="prose-crypto leading-relaxed" v-html="renderMd(store.streamingContent)" />
            </div>

            <!-- Typing indicator (before first chunk arrives) -->
            <div
                v-if="store.isStreaming && !store.streamingContent"
                class="self-start flex items-center gap-1 text-gray-500 text-xs"
            >
                <Loader2 :size="13" class="animate-spin" />
                <span>…</span>
            </div>

            <div ref="messagesEnd" />
        </div>

        <!-- Error banner -->
        <div
            v-if="store.error"
            class="mx-3 mb-2 px-3 py-2 rounded bg-red-900/40 border border-red-700/50 text-red-300 text-xs"
        >
            {{ store.error }}
        </div>

        <!-- Input bar -->
        <div class="flex items-end gap-2 px-3 py-2 border-t border-gray-700 shrink-0">
            <!-- File upload -->
            <input
                ref="fileInputRef"
                type="file"
                accept=".pdf,.txt,.docx,.md"
                class="hidden"
                @change="onFileSelected"
            />
            <button
                class="text-gray-500 hover:text-yellow-300 transition-colors p-1 shrink-0"
                :title="t('crypto.uploadFile')"
                @click="triggerFileInput"
            >
                <Paperclip :size="16" />
            </button>

            <!-- Text input -->
            <textarea
                v-model="inputText"
                rows="1"
                :placeholder="t('crypto.placeholder')"
                :disabled="store.isStreaming || !sessionId"
                class="flex-1 bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm
                       text-gray-100 placeholder-gray-600 resize-none focus:outline-none
                       focus:border-yellow-500/50 disabled:opacity-40 transition-colors"
                style="max-height: 7rem; overflow-y: auto"
                @keydown="onKeydown"
                @input="($el as HTMLTextAreaElement).style.height = 'auto'; ($el as HTMLTextAreaElement).style.height = ($el as HTMLTextAreaElement).scrollHeight + 'px'"
            />

            <!-- Send -->
            <button
                :disabled="!inputText.trim() || store.isStreaming || !sessionId"
                class="shrink-0 p-2 rounded-lg bg-yellow-500/20 text-yellow-300
                       hover:bg-yellow-500/30 disabled:opacity-30 disabled:cursor-not-allowed
                       transition-colors"
                @click="send"
            >
                <Loader2 v-if="store.isStreaming" :size="16" class="animate-spin" />
                <Send v-else :size="16" />
            </button>
        </div>
    </div>
</template>
