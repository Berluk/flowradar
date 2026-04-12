<script setup lang="ts">
/**
 * AssistantView.vue — Full-page view for the AI portfolio assistant.
 *
 * Layout:
 *   Left column  — ChatPanel (conversations)
 *   Right column — PortfolioManager (positions) collapsed into a side panel
 *
 * The portfolio panel is toggled by a button so it doesn't eat chat space
 * on smaller screens.
 */
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { BriefcaseBusiness, ChevronLeft, Clock } from 'lucide-vue-next'
import ChatPanel from '../components/ChatPanel.vue'
import PortfolioManager from '../components/PortfolioManager.vue'

const { t } = useI18n()
const router = useRouter()

const showPortfolio = ref(false)
</script>

<template>
  <div class="flex gap-6 items-start">

    <!-- Main chat area — takes all remaining width -->
    <div class="flex-1 min-w-0">
      <!-- Page header -->
      <div class="flex items-center justify-between mb-4">
        <div>
          <h1 class="text-lg font-bold text-white">{{ t('assistant.title') }}</h1>
          <p class="text-xs text-gray-500 mt-0.5">{{ t('assistant.subtitle') }}</p>
        </div>
        <div class="flex items-center gap-2">
          <button
            class="flex items-center gap-1.5 text-xs text-gray-400 hover:text-violet-400 border border-border-subtle rounded-lg px-3 py-1.5 transition-colors"
            @click="router.push('/chat-history')"
          >
            <Clock class="w-3.5 h-3.5" />
            {{ t('assistant.history.title') }}
          </button>
          <button
            class="flex items-center gap-1.5 text-xs text-gray-400 hover:text-accent-cyan border border-border-subtle rounded-lg px-3 py-1.5 transition-colors"
            @click="showPortfolio = !showPortfolio"
          >
            <BriefcaseBusiness class="w-3.5 h-3.5" />
            {{ t('assistant.portfolioBtn') }}
            <ChevronLeft
              class="w-3.5 h-3.5 transition-transform"
              :class="showPortfolio ? 'rotate-[-90deg]' : 'rotate-90'"
            />
          </button>
        </div>
      </div>

      <ChatPanel />
    </div>

    <!-- Portfolio side panel (slide in/out) -->
    <div
      :class="showPortfolio ? 'w-80 opacity-100' : 'w-0 opacity-0 overflow-hidden'"
      class="shrink-0 transition-all duration-200 bg-surface-800/60 border border-border-subtle rounded-xl p-4"
    >
      <PortfolioManager />
    </div>

  </div>
</template>
