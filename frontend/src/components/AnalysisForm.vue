<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Search, SlidersHorizontal } from 'lucide-vue-next'

const { t } = useI18n()

const props = defineProps<{
  loading: boolean
  mode: 'main' | 'legacy' | 'beta'
}>()

const emit = defineEmits<{
  (e: 'run', ticker: string, minDom: number): void
}>()

const ticker = ref('')
const minDom = ref(15.0)
const showSuggestions = ref(false)
const highlightedIdx = ref(-1)

// Popular tickers with sector info
const POPULAR = [
  { sym: 'NVDA',  sector: 'Semi',      emoji: '🟢' },
  { sym: 'AAPL',  sector: 'Tech',      emoji: '🍎' },
  { sym: 'MSFT',  sector: 'Tech',      emoji: '💙' },
  { sym: 'TSLA',  sector: 'EV',        emoji: '⚡' },
  { sym: 'SPY',   sector: 'ETF',       emoji: '📈' },
  { sym: 'QQQ',   sector: 'ETF',       emoji: '📊' },
  { sym: 'META',  sector: 'Social',    emoji: '👁' },
  { sym: 'AMZN',  sector: 'Consumer',  emoji: '📦' },
  { sym: 'GOOGL', sector: 'Tech',      emoji: '🔍' },
  { sym: 'AMD',   sector: 'Semi',      emoji: '🔴' },
  { sym: 'PLTR',  sector: 'AI/Data',   emoji: '🛡' },
  { sym: 'COIN',  sector: 'Crypto',    emoji: '🪙' },
  { sym: 'SMCI',  sector: 'Semi',      emoji: '🖥' },
  { sym: 'MSTR',  sector: 'Crypto',    emoji: '₿' },
  { sym: 'NOW',   sector: 'SaaS',      emoji: '☁️' },
  { sym: 'GS',    sector: 'Finance',   emoji: '🏦' },
]

const suggestions = computed(() => {
  const q = ticker.value.trim().toUpperCase()
  if (!q) return POPULAR.slice(0, 8)
  return POPULAR.filter(s => s.sym.startsWith(q)).slice(0, 6)
})

// Reset highlight when list changes
watch(suggestions, () => { highlightedIdx.value = -1 })

function openDropdown() {
  showSuggestions.value = true
  highlightedIdx.value = -1
}

function toggleDropdown() {
  showSuggestions.value = !showSuggestions.value
  highlightedIdx.value = -1
}

function pickSuggestion(sym: string) {
  ticker.value = sym
  showSuggestions.value = false
  highlightedIdx.value = -1
  // Auto-run immediately after picking from list
  emit('run', sym, minDom.value)
}

function onKeydown(e: KeyboardEvent) {
  if (!showSuggestions.value) {
    if (e.key === 'ArrowDown') { openDropdown(); e.preventDefault() }
    if (e.key === 'Enter') {
      e.preventDefault()
      const tickerVal = ticker.value.trim().toUpperCase()
      if (tickerVal) emit('run', tickerVal, minDom.value)
    }
    return
  }
  const len = suggestions.value.length
  if (e.key === 'ArrowDown') {
    e.preventDefault()
    highlightedIdx.value = (highlightedIdx.value + 1) % len
  } else if (e.key === 'ArrowUp') {
    e.preventDefault()
    highlightedIdx.value = (highlightedIdx.value - 1 + len) % len
  } else if (e.key === 'Enter') {
    e.preventDefault()
    if (highlightedIdx.value >= 0) {
      pickSuggestion(suggestions.value[highlightedIdx.value].sym)
    } else {
      // Enter bez wyboru z listy — zamknij dropdown i uruchom od razu
      showSuggestions.value = false
      const tickerVal = ticker.value.trim().toUpperCase()
      if (tickerVal) emit('run', tickerVal, minDom.value)
    }
  } else if (e.key === 'Escape') {
    showSuggestions.value = false
    highlightedIdx.value = -1
  }
}

const isMain = computed(() => props.mode === 'main')
const isBeta = computed(() => props.mode === 'beta')
const accentClass = computed(() => isMain.value ? 'text-accent-cyan' : isBeta.value ? 'text-orange-400' : 'text-purple-400')
const btnClass = computed(() => isMain.value
  ? 'btn-primary'
  : isBeta.value
    ? 'inline-flex items-center gap-2 px-5 py-2.5 rounded-lg font-semibold text-sm bg-orange-600 text-white hover:bg-orange-500 active:scale-95 transition-all duration-150 disabled:opacity-40 disabled:cursor-not-allowed'
    : 'inline-flex items-center gap-2 px-5 py-2.5 rounded-lg font-semibold text-sm bg-purple-600 text-white hover:bg-purple-500 active:scale-95 transition-all duration-150 disabled:opacity-40 disabled:cursor-not-allowed'
)

function onBlur() {
  window.setTimeout(() => { showSuggestions.value = false; highlightedIdx.value = -1 }, 150)
}

function submit() {
  const tickerVal = ticker.value.trim().toUpperCase()
  if (!tickerVal) return
  showSuggestions.value = false
  emit('run', tickerVal, minDom.value)
}
</script>

<template>
  <div class="p-5 space-y-5">
    <div class="flex items-center gap-3">
      <div class="w-8 h-8 rounded-lg flex items-center justify-center"
           :class="isMain ? 'bg-accent-cyan/10' : 'bg-purple-500/10'">
        <Search class="w-4 h-4" :class="accentClass" />
      </div>
      <div>
        <h2 class="font-semibold text-white text-sm">
          {{ isMain ? t('analysis.title') : t('analysis.titleLegacy') }}
        </h2>
        <p class="text-xs text-gray-500 mt-0.5">
          {{ isMain ? t('analysis.subtitleMain') : t('analysis.subtitleLegacy') }}
        </p>
      </div>
    </div>

    <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
      <!-- Ticker with autocomplete -->
      <div class="space-y-1.5">
        <label class="text-xs font-medium text-gray-400 uppercase tracking-wider">{{ t('analysis.tickerLabel') }}</label>
        <div class="relative">
          <input
            v-model="ticker"
            type="text"
            class="input-field uppercase"
            :placeholder="t('analysis.tickerPlaceholder')"
            maxlength="8"
            autocomplete="off"
            @click="toggleDropdown"
            @blur="onBlur"
            @keydown="onKeydown"
          />
          <!-- Dropdown -->
          <div
            v-if="showSuggestions && suggestions.length"
            class="absolute top-full left-0 right-0 mt-1 z-30 rounded-xl border border-border-muted overflow-hidden shadow-2xl"
            style="background: rgba(15,22,41,0.97); backdrop-filter: blur(12px);"
          >
            <button
              v-for="(s, i) in suggestions"
              :key="s.sym"
              class="w-full flex items-center gap-3 px-3 py-2.5 transition-colors text-left"
              :class="i === highlightedIdx ? 'bg-surface-500' : 'hover:bg-surface-600'"
              @mousedown.prevent="pickSuggestion(s.sym)"
              @mousemove="highlightedIdx = i"
            >
              <span class="text-base leading-none">{{ s.emoji }}</span>
              <span class="font-mono font-bold text-white text-sm w-14">{{ s.sym }}</span>
              <span class="text-xs text-gray-500">{{ s.sector }}</span>
              <span v-if="i === highlightedIdx" class="ml-auto text-xs text-gray-600 font-mono">↵</span>
            </button>
          </div>
        </div>
      </div>

      <!-- Min Dominance slider -->
      <div class="space-y-1.5">
        <label class="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center gap-1.5">
          <SlidersHorizontal class="w-3 h-3" />
          {{ t('analysis.minDomLabel') }}
          <span class="font-mono" :class="accentClass">{{ minDom.toFixed(1) }}%</span>
        </label>
        <div class="flex items-center gap-3">
          <input
            v-model.number="minDom" type="range" min="0" max="60" step="0.5"
            class="flex-1 h-2 rounded-lg appearance-none cursor-pointer"
            :class="isMain ? 'accent-accent-cyan' : 'accent-purple-500'"
          />
          <input
            v-model.number="minDom" type="number" min="0" max="100" step="0.5"
            class="w-20 input-field text-center py-1.5"
          />
        </div>
        <p class="text-xs text-gray-600">{{ t('analysis.minDomDesc') }}</p>
      </div>
    </div>

    <button :class="btnClass" :disabled="loading || !ticker.trim()" @click="submit">
      <span v-if="loading" class="w-4 h-4 border-2 border-current border-t-transparent rounded-full animate-spin"></span>
      <Search v-else class="w-4 h-4" />
      {{ loading ? t('analysis.runningButton') : t('analysis.runButton') }}
    </button>
  </div>
</template>

