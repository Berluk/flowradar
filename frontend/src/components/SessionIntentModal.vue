<script setup lang="ts">
import { ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import type { SessionIntentData, SessionIntentGoal, SessionIntentHorizon } from '@/stores/assistantStore'

const props = defineProps<{
  portfolioTickers: string[]
}>()

const emit = defineEmits<{
  submit: [intent: SessionIntentData]
  skip: []
}>()

const { t } = useI18n()

// ── Form state ────────────────────────────────────────────────────────────────

const selectedGoal = ref<SessionIntentGoal>('free_analysis')
const focusTicker = ref<string>('')
const userContext = ref<string>('')
const selectedHorizon = ref<SessionIntentHorizon>('positional')
const riskFlag = ref<boolean>(false)

const goals: SessionIntentGoal[] = [
  'ticker_entry',
  'ticker_exit',
  'portfolio_review',
  'hedge',
  'thesis_check',
  'free_analysis',
]

const horizons: SessionIntentHorizon[] = ['swing', 'positional', 'long_term']

// Goal → icon mapping
const goalIcons: Record<SessionIntentGoal, string> = {
  ticker_entry: '📈',
  ticker_exit: '📉',
  portfolio_review: '🗂️',
  hedge: '🛡️',
  thesis_check: '🔍',
  free_analysis: '💬',
}

// Autocomplete for focus ticker
const tickerInput = ref<HTMLInputElement | null>(null)
const showSuggestions = ref(false)
const suggestions = computed<string[]>(() => {
  const q = focusTicker.value.trim().toUpperCase()
  if (!q) return []
  return props.portfolioTickers
    .filter((t) => t.startsWith(q) && t !== q)
    .slice(0, 5)
})

function selectSuggestion(ticker: string): void {
  focusTicker.value = ticker
  showSuggestions.value = false
}

function handleTickerBlur(): void {
  // Delay so click on suggestion registers first
  setTimeout(() => {
    showSuggestions.value = false
  }, 150)
}

// ── Submit / skip ─────────────────────────────────────────────────────────────

function handleSubmit(): void {
  const intent: SessionIntentData = {
    goal: selectedGoal.value,
    focus_ticker: focusTicker.value.trim().toUpperCase(),
    user_context: userContext.value.trim(),
    horizon: selectedHorizon.value,
    risk_flag: riskFlag.value,
  }
  emit('submit', intent)
}

function handleSkip(): void {
  emit('skip')
}

// Close on backdrop click
function handleBackdropClick(e: MouseEvent): void {
  if ((e.target as HTMLElement).classList.contains('modal-backdrop')) {
    emit('skip')
  }
}
</script>

<template>
  <!-- Backdrop -->
  <div
    class="modal-backdrop fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
    @click="handleBackdropClick"
  >
    <!-- Panel -->
    <div
      class="relative w-full max-w-2xl bg-gray-900 border border-gray-700 rounded-2xl shadow-2xl overflow-hidden flex flex-col max-h-[90vh]"
      role="dialog"
      aria-modal="true"
    >
      <!-- Header -->
      <div class="px-6 pt-6 pb-4 border-b border-gray-800 flex-shrink-0">
        <h2 class="text-xl font-semibold text-white">{{ t('assistant.intent.title') }}</h2>
        <p class="mt-1 text-sm text-gray-400">{{ t('assistant.intent.subtitle') }}</p>
      </div>

      <!-- Body (scrollable) -->
      <div class="overflow-y-auto flex-1 px-6 py-5 space-y-6">

        <!-- Goal cards -->
        <div>
          <p class="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-3">
            {{ t('assistant.intent.goalLabel') }}
          </p>
          <div class="grid grid-cols-2 sm:grid-cols-3 gap-2">
            <button
              v-for="goal in goals"
              :key="goal"
              type="button"
              class="flex items-start gap-2 px-3 py-3 rounded-xl border text-left transition-all duration-150"
              :class="
                selectedGoal === goal
                  ? 'bg-blue-600/20 border-blue-500 text-white'
                  : 'bg-gray-800/60 border-gray-700 text-gray-400 hover:border-gray-500 hover:text-gray-200'
              "
              @click="selectedGoal = goal"
            >
              <span class="text-lg leading-none mt-0.5 flex-shrink-0">{{ goalIcons[goal] }}</span>
              <span class="text-sm leading-snug font-medium">{{ t(`assistant.intent.goals.${goal}`) }}</span>
            </button>
          </div>
        </div>

        <!-- Focus ticker -->
        <div>
          <label class="block text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
            {{ t('assistant.intent.focusTickerLabel') }}
          </label>
          <div class="relative">
            <input
              ref="tickerInput"
              v-model="focusTicker"
              type="text"
              class="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white placeholder-gray-500 focus:outline-none focus:border-blue-500 transition-colors uppercase"
              :placeholder="t('assistant.intent.focusTickerPlaceholder')"
              maxlength="10"
              autocomplete="off"
              @input="showSuggestions = true"
              @focus="showSuggestions = true"
              @blur="handleTickerBlur"
            />
            <!-- Autocomplete dropdown -->
            <ul
              v-if="showSuggestions && suggestions.length > 0"
              class="absolute z-10 mt-1 w-full bg-gray-800 border border-gray-700 rounded-lg overflow-hidden shadow-lg"
            >
              <li
                v-for="ticker in suggestions"
                :key="ticker"
                class="px-3 py-2 text-sm text-gray-200 hover:bg-gray-700 cursor-pointer transition-colors"
                @mousedown.prevent="selectSuggestion(ticker)"
              >
                {{ ticker }}
              </li>
            </ul>
          </div>
        </div>

        <!-- User context -->
        <div>
          <label class="block text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
            {{ t('assistant.intent.contextLabel') }}
          </label>
          <textarea
            v-model="userContext"
            class="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white placeholder-gray-500 focus:outline-none focus:border-blue-500 resize-none transition-colors"
            :placeholder="t('assistant.intent.contextPlaceholder')"
            rows="3"
            maxlength="500"
          />
          <p class="mt-1 text-right text-xs text-gray-600">{{ userContext.length }}/500</p>
        </div>

        <!-- Horizon pills -->
        <div>
          <p class="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-3">
            {{ t('assistant.intent.horizonLabel') }}
          </p>
          <div class="flex gap-2 flex-wrap">
            <button
              v-for="horizon in horizons"
              :key="horizon"
              type="button"
              class="px-4 py-2 rounded-full text-sm font-medium border transition-all duration-150"
              :class="
                selectedHorizon === horizon
                  ? 'bg-blue-600 border-blue-600 text-white'
                  : 'bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500 hover:text-gray-200'
              "
              @click="selectedHorizon = horizon"
            >
              {{ t(`assistant.intent.horizons.${horizon}`) }}
            </button>
          </div>
        </div>

        <!-- Risk flag -->
        <div>
          <label class="flex items-center gap-3 cursor-pointer group">
            <div class="relative">
              <input
                v-model="riskFlag"
                type="checkbox"
                class="sr-only"
              />
              <div
                class="w-10 h-6 rounded-full transition-colors duration-200"
                :class="riskFlag ? 'bg-amber-500' : 'bg-gray-700'"
              >
                <div
                  class="absolute top-1 w-4 h-4 bg-white rounded-full shadow transition-transform duration-200"
                  :class="riskFlag ? 'translate-x-5' : 'translate-x-1'"
                />
              </div>
            </div>
            <span
              class="text-sm transition-colors"
              :class="riskFlag ? 'text-amber-400 font-medium' : 'text-gray-400 group-hover:text-gray-300'"
            >
              {{ t('assistant.intent.riskFlagLabel') }}
            </span>
          </label>
        </div>

      </div>

      <!-- Footer -->
      <div class="px-6 py-4 border-t border-gray-800 flex justify-between items-center flex-shrink-0">
        <button
          type="button"
          class="text-sm text-gray-500 hover:text-gray-300 transition-colors"
          @click="handleSkip"
        >
          {{ t('assistant.intent.skipBtn') }}
        </button>
        <button
          type="button"
          class="px-5 py-2 bg-blue-600 hover:bg-blue-500 text-white text-sm font-semibold rounded-lg transition-colors"
          @click="handleSubmit"
        >
          {{ t('assistant.intent.startBtn') }}
        </button>
      </div>
    </div>
  </div>
</template>
