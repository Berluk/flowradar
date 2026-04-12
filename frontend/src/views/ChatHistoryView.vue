<script setup lang="ts">
/**
 * ChatHistoryView.vue — Full-page chat history browser.
 *
 * Features:
 *   - Sessions grouped by date (Today / Yesterday / YYYY-MM-DD labels)
 *   - Click a session card to expand and read the full thread inline
 *   - "Continue" button loads the session in the ChatPanel and navigates to /assistant
 *   - "Delete" button removes the session (with confirmation)
 *   - Messages rendered as markdown, same styling as ChatPanel
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { marked } from 'marked'
import {
  ArrowLeft,
  Bot,
  ChevronDown,
  ChevronRight,
  Loader2,
  MessageSquare,
  Trash2,
  User,
} from 'lucide-vue-next'
import { useAssistantStore, type ChatMessage, type ChatSession } from '../stores/assistantStore'

const { t, locale } = useI18n()
const router = useRouter()
const store = useAssistantStore()

// ── Expanded sessions ─────────────────────────────────────────────────────────
// Set of session IDs that are currently expanded
const expandedIds = ref<Set<number>>(new Set())

// ── Helpers ───────────────────────────────────────────────────────────────────

function renderMarkdown(content: string): string {
  return marked(content, { breaks: true, gfm: true }) as string
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleTimeString(locale.value, {
    hour: '2-digit',
    minute: '2-digit',
  })
}

// ── Date grouping ─────────────────────────────────────────────────────────────

interface DateGroup {
  label: string
  sessions: ChatSession[]
}

function toDateString(iso: string): string {
  return new Date(iso).toDateString()
}

const groupedSessions = computed<DateGroup[]>(() => {
  const todayStr = new Date().toDateString()
  const yesterdayStr = new Date(Date.now() - 86_400_000).toDateString()

  const map = new Map<string, ChatSession[]>()

  for (const session of store.sessions) {
    const key = toDateString(session.created_at)
    if (!map.has(key)) map.set(key, [])
    map.get(key)!.push(session)
  }

  return Array.from(map.entries()).map(([key, sessions]) => {
    let label: string
    if (key === todayStr) label = t('assistant.history.today')
    else if (key === yesterdayStr) label = t('assistant.history.yesterday')
    else {
      const d = new Date(key)
      label = d.toLocaleDateString(locale.value, {
        weekday: 'long',
        year: 'numeric',
        month: 'long',
        day: 'numeric',
      })
    }
    return { label, sessions }
  })
})

// ── Toggle expand ─────────────────────────────────────────────────────────────

async function toggleSession(id: number): Promise<void> {
  if (expandedIds.value.has(id)) {
    expandedIds.value = new Set([...expandedIds.value].filter((x) => x !== id))
    return
  }
  expandedIds.value = new Set([...expandedIds.value, id])
  // Fetch messages if not cached
  if (!store.sessionCache[id]) {
    await store.fetchSessionDetail(id)
  }
}

// ── Open in chat ──────────────────────────────────────────────────────────────

async function openInChat(id: number): Promise<void> {
  await store.loadSession(id)
  router.push('/assistant')
}

// ── Delete ────────────────────────────────────────────────────────────────────

async function handleDelete(id: number, event: MouseEvent): Promise<void> {
  event.stopPropagation()
  await store.deleteSession(id)
  expandedIds.value = new Set([...expandedIds.value].filter((x) => x !== id))
}

// ── Messages for a session ────────────────────────────────────────────────────

function messagesFor(id: number): ChatMessage[] {
  return store.sessionCache[id] ?? []
}

function isLoadingMessages(id: number): boolean {
  return store.sessionCacheLoading[id] === true
}

// ── Mount ─────────────────────────────────────────────────────────────────────

onMounted(async () => {
  await store.fetchSessions()
})
</script>

<template>
  <div class="max-w-4xl mx-auto">

    <!-- Header -->
    <div class="flex items-center gap-4 mb-6">
      <button
        class="flex items-center gap-1.5 text-xs text-gray-400 hover:text-accent-cyan transition-colors"
        @click="router.push('/assistant')"
      >
        <ArrowLeft class="w-3.5 h-3.5" />
        {{ t('assistant.history.backBtn') }}
      </button>

      <div class="flex-1">
        <h1 class="text-lg font-bold text-white">{{ t('assistant.history.title') }}</h1>
        <p class="text-xs text-gray-500 mt-0.5">{{ t('assistant.history.subtitle') }}</p>
      </div>
    </div>

    <!-- Loading -->
    <div
      v-if="store.sessionsLoading"
      class="flex items-center justify-center py-20 text-gray-600 gap-2"
    >
      <Loader2 class="w-4 h-4 animate-spin" />
      <span class="text-sm">{{ t('assistant.history.loading') }}</span>
    </div>

    <!-- Empty state -->
    <div
      v-else-if="store.sessions.length === 0"
      class="flex flex-col items-center justify-center py-20 gap-3"
    >
      <MessageSquare class="w-10 h-10 text-gray-700" />
      <p class="text-sm text-gray-400 font-medium">{{ t('assistant.history.noHistory') }}</p>
      <p class="text-xs text-gray-600">{{ t('assistant.history.noHistoryHint') }}</p>
    </div>

    <!-- Date groups -->
    <div v-else class="space-y-6">
      <section v-for="group in groupedSessions" :key="group.label">

        <!-- Date label -->
        <div class="flex items-center gap-3 mb-2">
          <span class="text-xs font-semibold text-gray-500 uppercase tracking-wider">
            {{ group.label }}
          </span>
          <div class="flex-1 h-px bg-border-subtle" />
        </div>

        <!-- Session cards -->
        <div class="space-y-2">
          <div
            v-for="session in group.sessions"
            :key="session.id"
            class="rounded-xl border border-border-subtle bg-surface-800/50 overflow-hidden"
          >
            <!-- Session header row -->
            <button
              class="w-full flex items-center gap-3 px-4 py-3 hover:bg-surface-700/50 transition-colors text-left"
              @click="toggleSession(session.id)"
            >
              <component
                :is="expandedIds.has(session.id) ? ChevronDown : ChevronRight"
                class="w-3.5 h-3.5 shrink-0 text-gray-500 transition-transform"
              />

              <MessageSquare class="w-3.5 h-3.5 shrink-0 text-gray-600" />

              <span class="flex-1 truncate text-sm text-gray-300 font-medium">
                {{ session.title || t('assistant.chat.untitled') }}
              </span>

              <span class="text-xs text-gray-600 shrink-0">
                {{ formatDate(session.created_at) }}
              </span>

              <!-- Actions (visible on hover via group-hover) -->
              <div class="flex items-center gap-2 shrink-0 ml-1">
                <button
                  class="text-xs font-medium text-accent-cyan hover:text-cyan-300 px-2 py-0.5 rounded border border-accent-cyan/30 hover:border-cyan-300/50 transition-colors"
                  @click.stop="openInChat(session.id)"
                >
                  {{ t('assistant.history.openInChat') }}
                </button>
                <button
                  class="p-1 text-gray-600 hover:text-red-400 transition-colors rounded"
                  @click="handleDelete(session.id, $event)"
                >
                  <Trash2 class="w-3.5 h-3.5" />
                </button>
              </div>
            </button>

            <!-- Expanded thread -->
            <div v-if="expandedIds.has(session.id)">

              <!-- Loading spinner -->
              <div
                v-if="isLoadingMessages(session.id)"
                class="flex items-center justify-center gap-2 py-6 text-gray-600 text-xs"
              >
                <Loader2 class="w-3.5 h-3.5 animate-spin" />
                {{ t('assistant.history.expandLoading') }}
              </div>

              <!-- Messages thread -->
              <div
                v-else
                class="border-t border-border-subtle px-4 py-3 space-y-3 max-h-[36rem] overflow-y-auto"
              >
                <div
                  v-for="msg in messagesFor(session.id)"
                  :key="msg.id ?? msg.created_at"
                  class="flex gap-3"
                  :class="msg.role === 'user' ? 'flex-row-reverse' : 'flex-row'"
                >
                  <!-- Avatar -->
                  <div
                    class="w-6 h-6 rounded-full shrink-0 flex items-center justify-center mt-1"
                    :class="
                      msg.role === 'user'
                        ? 'bg-accent-cyan/10 text-accent-cyan'
                        : 'bg-violet-500/10 text-violet-400'
                    "
                  >
                    <User v-if="msg.role === 'user'" class="w-3 h-3" />
                    <Bot v-else class="w-3 h-3" />
                  </div>

                  <!-- Bubble -->
                  <div
                    class="max-w-[85%] rounded-xl px-3.5 py-2.5 text-sm leading-relaxed"
                    :class="
                      msg.role === 'user'
                        ? 'bg-accent-cyan/10 text-gray-200'
                        : 'bg-surface-700/60 text-gray-300'
                    "
                  >
                    <!-- User messages: plain text -->
                    <p v-if="msg.role === 'user'" class="whitespace-pre-wrap text-xs">
                      {{ msg.content }}
                    </p>
                    <!-- Assistant messages: markdown -->
                    <div
                      v-else
                      class="prose prose-invert prose-sm max-w-none text-xs [&_p]:my-1 [&_ul]:my-1 [&_li]:my-0.5 [&_h3]:text-sm [&_h3]:mt-3 [&_code]:text-accent-cyan [&_code]:bg-surface-800/80 [&_code]:px-1 [&_code]:rounded"
                      v-html="renderMarkdown(msg.content)"
                    />

                    <!-- Timestamp + model badge -->
                    <div class="flex items-center gap-2 mt-1.5">
                      <span class="text-[10px] text-gray-600">
                        {{ formatDate(msg.created_at) }}
                      </span>
                      <span
                        v-if="msg.model_used"
                        class="text-[10px] text-gray-700 font-mono"
                      >
                        {{ msg.model_used }}
                      </span>
                    </div>
                  </div>
                </div>

                <!-- Empty session guard -->
                <p
                  v-if="messagesFor(session.id).length === 0"
                  class="text-xs text-gray-600 italic text-center py-4"
                >
                  {{ t('assistant.chat.noSessions') }}
                </p>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>
