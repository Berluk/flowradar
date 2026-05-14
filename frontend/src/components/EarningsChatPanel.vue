<script setup lang="ts">
/**
 * EarningsChatPanel.vue — Multi-turn chat interface for earnings report discussion.
 *
 * Requires an existing EarningsAnalysis — shows a guard message if not yet run.
 * Streams Claude replies token-by-token via the store.
 */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { marked } from 'marked'
import { Send, Loader2, Trash2 } from 'lucide-vue-next'
import { useEarningsStore } from '../stores/earningsStore'
import type { EarningsReport } from '../stores/earningsStore'

const { t, locale } = useI18n()
const store = useEarningsStore()

const props = defineProps<{ report: EarningsReport }>()

const inputText = ref('')
const messagesEnd = ref<HTMLElement | null>(null)

const hasAnalysis = computed(() => !!props.report.analysis?.ai_summary)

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

watch(
    [() => store.chatMessages.length, () => store.chatBuffer],
    async () => {
        await nextTick()
        messagesEnd.value?.scrollIntoView({ behavior: 'smooth' })
    }
)

async function send(): Promise<void> {
    const text = inputText.value.trim()
    if (!text || store.isChatStreaming) return
    inputText.value = ''
    await store.sendChatMessage(props.report.id, text, locale.value)
}

function onKeydown(e: KeyboardEvent): void {
    if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault()
        send()
    }
}

async function clearSession(): Promise<void> {
    if (!store.currentSession) return
    if (!confirm(t('earnings.chat.deleteConfirm'))) return
    await store.deleteSession(store.currentSession.id)
}

function renderMd(text: string): string {
    return marked.parse(text) as string
}
</script>

<template>
    <div class="flex flex-col h-full">
        <!-- Guard: analysis not yet run -->
        <div
            v-if="!hasAnalysis"
            class="flex-1 flex items-center justify-center text-gray-500 text-sm"
        >
            {{ t('earnings.chat.noAnalysis') }}
        </div>

        <template v-else>
            <!-- Toolbar -->
            <div class="flex items-center justify-between px-2 py-1.5 border-b border-gray-700">
                <span class="text-xs text-gray-400">{{ t('earnings.chat.deleteSession') }}</span>
                <button
                    v-if="store.currentSession"
                    @click="clearSession"
                    class="text-gray-500 hover:text-red-400 transition-colors p-1"
                >
                    <Trash2 :size="14" />
                </button>
            </div>

            <!-- Message list -->
            <div class="flex-1 overflow-y-auto p-3 flex flex-col gap-3">
                <!-- Empty state -->
                <p v-if="store.chatMessages.length === 0 && !store.isChatStreaming" class="text-center text-xs text-gray-500 mt-6">
                    {{ t('earnings.chat.empty') }}
                </p>

                <div
                    v-for="msg in store.chatMessages"
                    :key="msg.id"
                    :class="[
                        'max-w-[85%] rounded-lg px-3 py-2 text-sm',
                        msg.role === 'user'
                            ? 'self-end bg-violet-600/30 text-gray-100'
                            : 'self-start bg-gray-800 text-gray-200'
                    ]"
                >
                    <div
                        v-if="msg.role === 'assistant'"
                        class="prose-earnings leading-relaxed"
                        v-html="renderMd(msg.content)"
                    />
                    <p v-else class="leading-relaxed">{{ msg.content }}</p>
                </div>

                <!-- Live streaming assistant message -->
                <div
                    v-if="store.isChatStreaming && store.chatBuffer"
                    class="max-w-[85%] self-start bg-gray-800 rounded-lg px-3 py-2 text-sm text-gray-200"
                >
                    <div class="prose-earnings leading-relaxed" v-html="renderMd(store.chatBuffer)" />
                    <span class="inline-block w-1.5 h-4 bg-violet-400 ml-1 animate-pulse" />
                </div>

                <div ref="messagesEnd" />
            </div>

            <!-- Error -->
            <p v-if="store.error" class="text-xs text-red-400 px-3 pb-1">{{ store.error }}</p>

            <!-- Input row -->
            <div class="flex gap-2 p-3 border-t border-gray-700">
                <textarea
                    v-model="inputText"
                    :placeholder="t('earnings.chat.placeholder')"
                    :disabled="store.isChatStreaming"
                    rows="2"
                    class="flex-1 bg-gray-800 border border-gray-600 rounded px-3 py-2 text-sm text-gray-100 placeholder-gray-500 resize-none focus:outline-none focus:border-violet-400 disabled:opacity-50"
                    @keydown="onKeydown"
                />
                <button
                    :disabled="!inputText.trim() || store.isChatStreaming"
                    @click="send"
                    class="flex items-center gap-1 px-3 py-2 rounded bg-violet-600 hover:bg-violet-500 disabled:opacity-40 disabled:cursor-not-allowed text-sm font-medium text-white transition-colors self-end"
                >
                    <Loader2 v-if="store.isChatStreaming" :size="14" class="animate-spin" />
                    <Send v-else :size="14" />
                    {{ t('earnings.chat.send') }}
                </button>
            </div>
        </template>
    </div>
</template>
