<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Save, Check } from 'lucide-vue-next'
import { useMarginStore } from '../../stores/marginStore'

const { t } = useI18n()
const store = useMarginStore()

const name = ref(store.account?.name ?? 'My Portfolio')
const elv = ref(store.account?.elv ?? '0')
const cash = ref(store.account?.cash ?? '0')
const saved = ref(false)
const saveError = ref<string | null>(null)

// Sync refs when account loads from backend (async fetch completes after mount)
watch(
  () => store.account,
  (account) => {
    if (account) {
      name.value = account.name
      elv.value = account.elv
      cash.value = account.cash
    }
  },
)

// Live summary computed from local elv + positions in store.
// Does NOT depend on stress test — always up to date.
function calcSummary(allPositions: { quantity: string; current_price: string; fx_rate: string; mm_rate: string; position_type: string }[], elvNum: number) {
  let totalStockValue = 0
  let totalLeapsValue = 0
  let totalMM = 0
  for (const pos of allPositions) {
    const qty = Number(pos.quantity)
    const price = Number(pos.current_price)
    const fx = Number(pos.fx_rate) || 1
    const value = qty * price * fx
    if (pos.position_type === 'STOCK') {
      totalStockValue += value
      totalMM += value * Number(pos.mm_rate)
    } else {
      totalLeapsValue += value
    }
  }
  const currentExLiq = elvNum - totalMM
  const blendedMmRate = totalStockValue > 0 ? (totalMM / totalStockValue) * 100 : 0
  let riskLevel: string
  if (currentExLiq <= 0) riskLevel = 'DANGER'
  else if (totalMM > 0 && currentExLiq / totalMM < 0.5) riskLevel = 'WARNING'
  else riskLevel = 'SAFE'
  return { totalStockValue, totalLeapsValue, totalMM, blendedMmRate, currentExLiq, riskLevel }
}

const liveSummary = computed(() => {
  const elvNum = Number(elv.value) || 0
  return calcSummary(store.positions, elvNum)
})

const projectedSummary = computed(() => {
  if (store.simulatedPositions.length === 0) return null
  const elvNum = Number(elv.value) || 0
  return calcSummary([...store.positions, ...store.simulatedPositions], elvNum)
})

const riskBadgeClass = computed(() => {
  const level = (projectedSummary.value ?? liveSummary.value).riskLevel
  switch (level) {
    case 'SAFE':    return 'text-emerald-400 bg-emerald-400/10 border border-emerald-400/20'
    case 'WARNING': return 'text-amber-400 bg-amber-400/10 border border-amber-400/20'
    case 'DANGER':  return 'text-red-400 bg-red-400/10 border border-red-400/20'
    default:        return 'text-zinc-400 bg-zinc-800 border border-zinc-700'
  }
})

const riskLabel = computed(() => {
  const level = (projectedSummary.value ?? liveSummary.value).riskLevel
  switch (level) {
    case 'SAFE':    return t('margin.riskLevel.safe')
    case 'WARNING': return t('margin.riskLevel.warning')
    case 'DANGER':  return t('margin.riskLevel.danger')
    default:        return '—'
  }
})

async function save() {
  saveError.value = null
  const ok = await store.updateAccount({ name: name.value, elv: elv.value, cash: cash.value })
  if (ok) {
    saved.value = true
    setTimeout(() => { saved.value = false }, 2000)
  } else {
    saveError.value = t('margin.account.saveError')
  }
}

function fmt(n: number): string {
  return n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
</script>

<template>
  <div class="panel space-y-4">
    <!-- Inputs -->
    <div class="grid grid-cols-1 gap-3">
      <div>
        <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.account.name') }}</label>
        <input
          v-model="name"
          type="text"
          class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-zinc-500"
        />
      </div>
      <div class="grid grid-cols-2 gap-3">
        <div>
          <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.account.elv') }}</label>
          <input
            v-model="elv"
            type="number"
            step="0.01"
            class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-zinc-500"
          />
          <p class="text-xs text-zinc-600 mt-1">{{ t('margin.account.elvHint') }}</p>
        </div>
        <div>
          <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.account.cash') }}</label>
          <input
            v-model="cash"
            type="number"
            step="0.01"
            class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-zinc-500"
          />
          <p class="text-xs text-zinc-600 mt-1">{{ t('margin.account.cashHint') }}</p>
        </div>
      </div>
    </div>

    <!-- Save button -->
    <button
      class="btn-primary flex items-center gap-2 text-sm"
      :disabled="store.loading.account"
      @click="save"
    >
      <Check v-if="saved" class="w-4 h-4" />
      <Save v-else class="w-4 h-4" />
      {{ saved ? t('margin.account.saved') : t('margin.account.save') }}
    </button>
    <p v-if="saveError" class="text-xs text-red-400">{{ saveError }}</p>

    <!-- Summary — live, always shown when positions exist -->
    <div v-if="store.positions.length > 0" class="border-t border-zinc-800 pt-4 space-y-2 text-sm">
      <!-- Projected header when simulation is active -->
      <div v-if="projectedSummary" class="flex items-center gap-2 mb-3">
        <span class="text-xs font-semibold text-zinc-400">{{ t('margin.summary.current') }}</span>
        <span class="text-xs text-zinc-600">→</span>
        <span class="text-xs font-semibold text-amber-400">{{ t('margin.summary.projected') }}</span>
      </div>

      <div class="flex justify-between text-zinc-400">
        <span>{{ t('margin.summary.totalStockValue') }}</span>
        <div class="flex items-center gap-2">
          <span class="text-zinc-100">${{ fmt(liveSummary.totalStockValue) }}</span>
          <template v-if="projectedSummary">
            <span class="text-zinc-600">→</span>
            <span class="text-amber-300">${{ fmt(projectedSummary.totalStockValue) }}</span>
          </template>
        </div>
      </div>
      <div v-if="liveSummary.totalLeapsValue > 0" class="flex justify-between text-zinc-400">
        <span>{{ t('margin.summary.totalLeaps') }}</span>
        <div class="flex items-center gap-2">
          <span class="text-zinc-100">${{ fmt(liveSummary.totalLeapsValue) }}</span>
          <template v-if="projectedSummary">
            <span class="text-zinc-600">→</span>
            <span class="text-amber-300">${{ fmt(projectedSummary.totalLeapsValue) }}</span>
          </template>
        </div>
      </div>
      <div class="flex justify-between text-zinc-400">
        <span>{{ t('margin.summary.totalMM') }}</span>
        <div class="flex items-center gap-2">
          <span class="text-zinc-100">${{ fmt(liveSummary.totalMM) }}</span>
          <span class="text-xs text-zinc-600">({{ liveSummary.blendedMmRate.toFixed(1) }}%)</span>
          <template v-if="projectedSummary">
            <span class="text-zinc-600">→</span>
            <span class="text-amber-300">${{ fmt(projectedSummary.totalMM) }}</span>
            <span class="text-xs text-zinc-600">({{ projectedSummary.blendedMmRate.toFixed(1) }}%)</span>
          </template>
        </div>
      </div>
      <div class="flex justify-between items-center text-zinc-400">
        <span>{{ t('margin.summary.currentExLiq') }}</span>
        <div class="flex items-center gap-2">
          <span :class="liveSummary.currentExLiq < 0 ? 'text-red-400' : 'text-zinc-100'">${{ fmt(liveSummary.currentExLiq) }}</span>
          <template v-if="projectedSummary">
            <span class="text-zinc-600">→</span>
            <span :class="projectedSummary.currentExLiq < 0 ? 'text-red-400' : 'text-amber-300'">${{ fmt(projectedSummary.currentExLiq) }}</span>
            <span class="text-xs text-zinc-500">({{ projectedSummary.currentExLiq - liveSummary.currentExLiq >= 0 ? '+' : '' }}${{ fmt(projectedSummary.currentExLiq - liveSummary.currentExLiq) }})</span>
          </template>
          <span v-else :class="['text-xs px-2 py-0.5 rounded font-semibold', riskBadgeClass]">{{ riskLabel }}</span>
        </div>
      </div>
      <!-- Risk badge for projected (when simulation active) -->
      <div v-if="projectedSummary" class="flex justify-end">
        <span :class="['text-xs px-2 py-0.5 rounded font-semibold', riskBadgeClass]">{{ riskLabel }}</span>
      </div>
    </div>
  </div>
</template>
