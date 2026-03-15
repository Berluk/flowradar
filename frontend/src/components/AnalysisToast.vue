<script setup lang="ts">
/**
 * AnalysisToast.vue — Slide-in notification after analysis completes.
 * Shows ticker, regime with glow color, key stats, and auto-dismisses.
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { X, TrendingUp, TrendingDown, Minus, Eye } from 'lucide-vue-next'

const { t } = useI18n()

const props = defineProps<{
  ticker: string
  mode: 'main' | 'legacy'
  summaryJson: string | null
  chartUrl: string | null
}>()

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'view-chart'): void
}>()

const leaving = ref(false)
const progress = ref(100)

const summary = computed(() => {
  try { return props.summaryJson ? JSON.parse(props.summaryJson) : null }
  catch { return null }
})

const regime = computed<string>(() => summary.value?.regime ?? '')

const regimeClass = computed(() => {
  const r = regime.value
  if (r.includes('ACCUMULATION')) return 'regime-accumulation'
  if (r.includes('DISTRIBUTION'))  return 'regime-distribution'
  if (r.includes('TOP PROXIMITY')) return 'regime-top'
  if (r.includes('STEALTH'))       return 'regime-stealth'
  return 'regime-neutral'
})

const regimeEmoji = computed(() => {
  const r = regime.value
  if (r.includes('ACCUMULATION')) return '🟢'
  if (r.includes('DISTRIBUTION'))  return '🔴'
  if (r.includes('TOP PROXIMITY')) return '🌋'
  if (r.includes('STEALTH'))       return '🕵️'
  return '⚖️'
})

const regimeIcon = computed(() => {
  const r = regime.value
  if (r.includes('ACCUMULATION')) return TrendingUp
  if (r.includes('DISTRIBUTION'))  return TrendingDown
  return Minus
})

const dpVol = computed(() => {
  const v = summary.value?.dp_total_vol
  if (!v) return null
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`
  if (v >= 1_000)     return `${(v / 1_000).toFixed(0)}K`
  return String(v)
})

const lastDate = computed(() => {
  const d = summary.value?.last_date
  if (!d) return null
  return d.slice(0, 10)
})

const DURATION = 7000

function close() {
  leaving.value = true
  setTimeout(() => emit('close'), 280)
}

onMounted(() => {
  // Progress bar countdown
  const step = 100 / (DURATION / 50)
  const interval = setInterval(() => {
    progress.value = Math.max(0, progress.value - step)
  }, 50)
  setTimeout(() => {
    clearInterval(interval)
    close()
  }, DURATION)
})
</script>

<template>
  <div
    class="fixed bottom-6 right-6 z-50 w-80 rounded-2xl overflow-hidden shadow-2xl"
    :class="[regimeClass, leaving ? 'toast-leave' : 'toast-enter']"
    style="backdrop-filter: blur(20px);"
  >
    <!-- Progress bar -->
    <div
      class="h-0.5 bg-current opacity-40 transition-all duration-50 origin-left"
      :style="{ width: `${progress}%` }"
    />

    <div class="p-4">
      <!-- Header row -->
      <div class="flex items-start justify-between gap-3">
        <div class="flex items-center gap-2">
          <div class="w-8 h-8 rounded-lg flex items-center justify-center bg-current/10">
            <component :is="regimeIcon" class="w-4 h-4" />
          </div>
          <div>
            <p class="text-xs opacity-60 uppercase tracking-widest font-mono">
              {{ mode === 'main' ? 'Whale Pool' : 'Legacy' }} · Done
            </p>
            <p class="text-lg font-bold font-mono leading-tight">{{ ticker }}</p>
          </div>
        </div>
        <button class="opacity-50 hover:opacity-100 transition-opacity mt-0.5" @click="close">
          <X class="w-4 h-4" />
        </button>
      </div>

      <!-- Regime badge -->
      <div
        v-if="regime"
        class="mt-3 px-3 py-2 rounded-xl bg-current/10 regime-pop"
      >
        <p class="text-sm font-bold tracking-wide">
          {{ regimeEmoji }} {{ regime }}
        </p>
      </div>

      <!-- Stats row -->
      <div v-if="dpVol || lastDate" class="mt-3 flex gap-3">
        <div v-if="dpVol" class="flex-1 bg-black/20 rounded-lg px-3 py-2">
          <p class="text-xs opacity-50 uppercase tracking-wider">DP Vol</p>
          <p class="text-sm font-mono font-semibold">{{ dpVol }}</p>
        </div>
        <div v-if="lastDate" class="flex-1 bg-black/20 rounded-lg px-3 py-2">
          <p class="text-xs opacity-50 uppercase tracking-wider">Last Date</p>
          <p class="text-sm font-mono font-semibold">{{ lastDate }}</p>
        </div>
      </div>

      <!-- View chart button -->
      <button
        v-if="chartUrl"
        class="mt-3 w-full flex items-center justify-center gap-2 py-2 rounded-xl
               bg-current/15 hover:bg-current/25 transition-colors text-sm font-semibold"
        @click="emit('view-chart'); close()"
      >
        <Eye class="w-3.5 h-3.5" />
        {{ t('chart.flowChart') }}
      </button>
    </div>
  </div>
</template>

