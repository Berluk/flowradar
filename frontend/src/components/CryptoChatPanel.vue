<script setup lang="ts">
/**
 * CryptoChatPanel.vue — RWA/Tokenization Assistant chat wrapper.
 *
 * Delegates all chat core UI to BaseChatPanel.
 * Retains: model toggle, market context refresh, single-file upload via store.uploadFile.
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Loader2, Paperclip, RefreshCw } from 'lucide-vue-next'
import { useCryptoStore } from '../stores/cryptoStore'
import type { ModelKey } from '../stores/cryptoStore'
import BaseChatPanel from './BaseChatPanel.vue'
import type { BaseChatMessage } from '../types/chat'

const { t, locale } = useI18n()
const store = useCryptoStore()

const fileInputRef = ref<HTMLInputElement | null>(null)
const sessionId = computed(() => store.activeSession?.id ?? null)

// ── Mapped messages ───────────────────────────────────────────────────────────
const mappedMessages = computed<BaseChatMessage[]>(() =>
  store.messages.map((msg) => ({
    id: msg.id,
    role: msg.role,
    content: msg.content,
    modelUsed: msg.model_used || undefined,
  })),
)

// ── Send ──────────────────────────────────────────────────────────────────────
async function handleBaseSend(text: string): Promise<void> {
  if (!sessionId.value) return
  await store.sendMessage(sessionId.value, text, locale.value)
}

// ── File upload ───────────────────────────────────────────────────────────────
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

// ── Market refresh ────────────────────────────────────────────────────────────
async function refreshMarket(): Promise<void> {
  await store.fetchMarketContext()
}

// ── Model toggle ──────────────────────────────────────────────────────────────
const models: { key: ModelKey; label: string }[] = [
  { key: 'sonnet', label: 'Sonnet' },
  { key: 'opus', label: 'Opus' },
]
</script>

<template>
  <div class="flex flex-col h-full">

    <!-- Hidden file input -->
    <input
      ref="fileInputRef"
      type="file"
      accept=".pdf,.txt,.docx,.md"
      class="hidden"
      @change="onFileSelected"
    />

    <BaseChatPanel
      :messages="mappedMessages"
      :streaming-buffer="store.streamingContent"
      :is-streaming="store.isStreaming"
      :error="store.error"
      :can-send="!!sessionId"
      :placeholder="t('crypto.placeholder')"
      accent-color="yellow"
      :empty-title="t('crypto.placeholder')"
      @send="handleBaseSend"
      @abort="store.abortChatStream()"
    >
      <!-- Toolbar: model toggle + market refresh -->
      <template #toolbar>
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
      </template>

      <!-- Input actions: paperclip -->
      <template #input-actions>
        <button
          class="text-gray-500 hover:text-yellow-300 transition-colors p-1 shrink-0 self-center"
          :title="t('crypto.uploadFile')"
          :disabled="store.isStreaming"
          @click="triggerFileInput"
        >
          <Loader2 v-if="store.isStreaming" :size="16" class="animate-spin" />
          <Paperclip v-else :size="16" />
        </button>
      </template>
    </BaseChatPanel>
  </div>
</template>
