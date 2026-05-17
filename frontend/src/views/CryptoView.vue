<script setup lang="ts">
/**
 * CryptoView.vue — Main view for the RWA tokenization assistant.
 *
 * Two-panel layout:
 *   Left (1/3): Session list + "New Session" button
 *   Right (2/3): CryptoChatPanel (when a session is active)
 */
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Plus, Trash2, MessageSquare } from 'lucide-vue-next'
import { useCryptoStore } from '../stores/cryptoStore'
import type { CryptoSession } from '../stores/cryptoStore'
import CryptoChatPanel from '../components/CryptoChatPanel.vue'

const { t } = useI18n()
const store = useCryptoStore()

const isCreating = ref(false)
const deletingId = ref<number | null>(null)

onMounted(async () => {
    await store.fetchSessions()
})

async function handleNewSession(): Promise<void> {
    isCreating.value = true
    const session = await store.createSession()
    if (session) {
        await store.selectSession(session)
    }
    isCreating.value = false
}

async function handleSelectSession(session: CryptoSession): Promise<void> {
    if (store.activeSession?.id === session.id) return
    await store.selectSession(session)
}

async function handleDelete(session: CryptoSession, e: MouseEvent): Promise<void> {
    e.stopPropagation()
    if (!confirm(`Delete session "${session.title}"?`)) return
    deletingId.value = session.id
    await store.deleteSession(session.id)
    deletingId.value = null
}

function formatDate(iso: string): string {
    return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}
</script>

<template>
    <div class="flex h-[calc(100vh-11rem)] gap-4 p-4 bg-gray-900 text-gray-100 min-h-0">

        <!-- Left panel — session list -->
        <div class="w-1/3 flex flex-col gap-3 min-h-0">
            <!-- Header + New button -->
            <div class="flex items-center justify-between shrink-0">
                <h2 class="text-sm font-semibold text-gray-300">
                    {{ t('crypto.sessionList') }}
                </h2>
                <button
                    :disabled="isCreating"
                    class="flex items-center gap-1 px-2 py-1 rounded bg-yellow-500/20
                           text-yellow-300 hover:bg-yellow-500/30 text-xs font-medium
                           disabled:opacity-40 transition-colors"
                    @click="handleNewSession"
                >
                    <Plus :size="13" />
                    {{ t('crypto.newSession') }}
                </button>
            </div>

            <!-- Session list -->
            <div class="flex-1 overflow-y-auto flex flex-col gap-1">
                <div
                    v-if="store.sessions.length === 0"
                    class="text-xs text-gray-500 text-center mt-8"
                >
                    {{ t('crypto.emptyState') }}
                </div>

                <button
                    v-for="session in store.sessions"
                    :key="session.id"
                    :class="[
                        'group flex items-start gap-2 w-full text-left px-3 py-2.5 rounded-lg',
                        'transition-colors text-sm',
                        store.activeSession?.id === session.id
                            ? 'bg-yellow-500/10 border border-yellow-500/30 text-gray-100'
                            : 'text-gray-400 hover:bg-gray-800 hover:text-gray-200 border border-transparent',
                    ]"
                    @click="handleSelectSession(session)"
                >
                    <MessageSquare
                        :size="14"
                        class="shrink-0 mt-0.5"
                        :class="store.activeSession?.id === session.id ? 'text-yellow-400' : 'text-gray-600'"
                    />
                    <div class="flex-1 min-w-0">
                        <p class="truncate text-xs font-medium leading-snug">{{ session.title }}</p>
                        <p class="text-[10px] text-gray-600 mt-0.5">{{ formatDate(session.updated_at) }}</p>
                    </div>
                    <button
                        :disabled="deletingId === session.id"
                        class="shrink-0 opacity-0 group-hover:opacity-100 text-gray-600
                               hover:text-red-400 transition-all p-0.5"
                        @click="handleDelete(session, $event)"
                    >
                        <Trash2 :size="12" />
                    </button>
                </button>
            </div>
        </div>

        <!-- Right panel — chat -->
        <div class="flex-1 flex flex-col min-h-0 bg-gray-850 rounded-lg overflow-hidden border border-gray-800">
            <!-- Empty state -->
            <div
                v-if="!store.activeSession"
                class="flex-1 flex items-center justify-center text-gray-500 text-sm text-center px-6"
            >
                {{ t('crypto.emptyState') }}
            </div>

            <!-- Chat panel -->
            <CryptoChatPanel v-else />
        </div>
    </div>
</template>
