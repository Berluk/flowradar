<script setup lang="ts">
/**
 * DataTicker.vue — Horizontally scrolling data strip (Wall Street style).
 * Shows last analyses, lake sessions, market status.
 */
import { computed } from 'vue'
import { useAnalysisStore } from '../stores/analysisStore'
import { useMarketQuotesStore } from '../stores/marketQuotesStore'

const store = useAnalysisStore()
const marketStore = useMarketQuotesStore()

const items = computed(() => {
  const base = [
    { label: 'MAIN LAKE',   value: store.lakeStatus?.main.sessions.toLocaleString()   ?? '—', color: 'text-accent-cyan' },
    { label: 'LEGACY LAKE', value: store.lakeStatus?.legacy.sessions.toLocaleString() ?? '—', color: 'text-purple-400' },
  ]

  // Real-time market quotes — exclude forex pairs (=X)
  const quotes = marketStore.quotes
    .filter(q => !q.sym.endsWith('=X'))
    .map(q => {
      const decimals = q.price != null && q.price >= 1000 ? 0 : 2
      const price = q.price != null ? q.price.toFixed(decimals) : '—'
      const chg = q.change_pct != null ? (q.change_pct >= 0 ? `+${q.change_pct.toFixed(2)}%` : `${q.change_pct.toFixed(2)}%`) : ''
      const value = chg ? `${price} ${chg}` : price
      const color = q.change_pct == null ? 'text-gray-500' : q.change_pct >= 0 ? 'text-emerald-400' : 'text-red-400'
      return { label: q.label, value, color }
    })

  // Last 5 history entries
  const recent = store.history.slice(0, 5).map(r => {
    let regime = '—'
    try {
      const s = JSON.parse(r.summary_json ?? '{}')
      regime = s.regime?.replace(' (Swing Bottom)', '')?.replace(' (Distribution)', '') ?? '—'
    } catch { /* empty */ }
    return { label: r.ticker, value: regime, color: regimeColor(regime) }
  })

  return [...base, ...quotes, ...recent]
})

// Duplicate for seamless loop
const doubled = computed(() => [...items.value, ...items.value])

function regimeColor(regime: string): string {
  if (regime.includes('ACCUMULATION') || regime.includes('AKUMULACJA')) return 'text-emerald-400'
  if (regime.includes('DISTRIBUTION') || regime.includes('DYSTRYBUCJA')) return 'text-red-400'
  if (regime.includes('TOP') || regime.includes('SZCZYT')) return 'text-amber-400'
  if (regime.includes('STEALTH') || regime.includes('UKRYTA')) return 'text-blue-400'
  return 'text-gray-500'
}
</script>

<template>
  <div class="relative overflow-hidden border-y border-border-subtle bg-surface-800/60 backdrop-blur-sm">
    <!-- Fade edges -->
    <div class="absolute left-0 top-0 bottom-0 w-12 z-10 pointer-events-none"
         style="background: linear-gradient(to right, #0f1629, transparent)"></div>
    <div class="absolute right-0 top-0 bottom-0 w-12 z-10 pointer-events-none"
         style="background: linear-gradient(to left, #0f1629, transparent)"></div>

    <div class="ticker-track py-2">
      <div
        v-for="(item, i) in doubled"
        :key="i"
        class="flex items-center gap-2 px-5 shrink-0"
      >
        <span class="text-xs text-gray-600 uppercase tracking-widest font-mono">{{ item.label }}</span>
        <span class="text-xs font-mono font-bold" :class="item.color">{{ item.value }}</span>
        <span class="text-gray-700 text-xs mx-1">·</span>
      </div>
    </div>
  </div>
</template>

