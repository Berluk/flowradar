<script setup lang="ts">
import { ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { FlaskConical, Plus, Trash2 } from 'lucide-vue-next'
import { useMarginStore } from '../../stores/marginStore'
import type { MarginPositionInput } from '../../stores/marginStore'

const { t } = useI18n()
const store = useMarginStore()

const ticker = ref('')
const positionType = ref<'STOCK' | 'LEAPS'>('STOCK')
const quantity = ref('')
const currentPrice = ref('')
const mmRate = ref('0.25')
const currency = ref('USD')
const fxRate = ref('1.0')
const formError = ref<string | null>(null)

const isStock = computed(() => positionType.value === 'STOCK')
const isNonUsd = computed(() => currency.value !== 'USD')
const CURRENCIES = ['USD', 'EUR', 'GBP', 'JPY', 'CHF', 'CAD', 'AUD', 'HKD', 'SGD', 'SEK']

function resetForm() {
  ticker.value = ''
  positionType.value = 'STOCK'
  quantity.value = ''
  currentPrice.value = ''
  mmRate.value = '0.25'
  currency.value = 'USD'
  fxRate.value = '1.0'
  formError.value = null
}

function addToSimulation() {
  formError.value = null
  if (!ticker.value.trim()) { formError.value = 'Ticker is required'; return }
  if (!quantity.value || Number(quantity.value) <= 0) { formError.value = 'Quantity must be > 0'; return }
  if (!currentPrice.value || Number(currentPrice.value) <= 0) { formError.value = 'Price must be > 0'; return }

  const data: MarginPositionInput = {
    ticker: ticker.value.trim().toUpperCase(),
    position_type: positionType.value,
    quantity: quantity.value,
    current_price: currentPrice.value,
    mm_rate: isStock.value ? mmRate.value : '0.25',
    currency: currency.value,
    fx_rate: isNonUsd.value ? fxRate.value : '1.0',
  }
  store.addSimulatedPosition(data)
  resetForm()
}

function fmt(n: number): string {
  return n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function positionValue(pos: MarginPositionInput): number {
  return Number(pos.quantity) * Number(pos.current_price) * (Number(pos.fx_rate) || 1)
}
</script>

<template>
  <div class="panel space-y-4 border border-amber-500/20 bg-amber-500/5">
    <!-- Header -->
    <div class="flex items-center justify-between">
      <div class="flex items-center gap-2">
        <FlaskConical class="w-4 h-4 text-amber-400" />
        <h3 class="text-sm font-semibold text-amber-300">{{ t('margin.simulation.title') }}</h3>
      </div>
      <button
        v-if="store.simulatedPositions.length > 0"
        class="text-xs text-zinc-500 hover:text-red-400 transition-colors"
        @click="store.clearSimulatedPositions()"
      >
        {{ t('margin.simulation.clearAll') }}
      </button>
    </div>
    <p class="text-xs text-zinc-500">{{ t('margin.simulation.description') }}</p>

    <!-- Simulated positions list -->
    <div v-if="store.simulatedPositions.length > 0" class="space-y-1">
      <div
        v-for="pos in store.simulatedPositions"
        :key="pos.sim_id"
        class="flex items-center justify-between text-xs bg-amber-500/10 border border-amber-500/20 rounded px-3 py-2"
      >
        <div class="flex items-center gap-3">
          <span class="font-mono text-amber-200 font-semibold">{{ pos.ticker }}</span>
          <span class="text-zinc-400">{{ pos.position_type }}</span>
          <span class="text-zinc-400">{{ Number(pos.quantity).toLocaleString() }} × ${{ fmt(Number(pos.current_price)) }}</span>
          <span v-if="pos.currency !== 'USD'" class="text-zinc-500">{{ pos.currency }}</span>
          <span class="text-amber-300 font-semibold">= ${{ fmt(positionValue(pos)) }}</span>
        </div>
        <button class="text-zinc-500 hover:text-red-400 transition-colors" @click="store.removeSimulatedPosition(pos.sim_id)">
          <Trash2 class="w-3.5 h-3.5" />
        </button>
      </div>
    </div>

    <!-- Form -->
    <div class="grid grid-cols-2 gap-3">
      <!-- Type toggle -->
      <div class="col-span-2 flex gap-1 p-1 bg-zinc-800 rounded w-fit">
        <button
          v-for="type in (['STOCK', 'LEAPS'] as const)"
          :key="type"
          :class="['px-3 py-1 text-xs rounded transition-colors', positionType === type ? 'bg-zinc-600 text-zinc-100 font-semibold' : 'text-zinc-400 hover:text-zinc-200']"
          @click="positionType = type"
        >{{ type === 'STOCK' ? t('margin.position.stock') : t('margin.position.leaps') }}</button>
      </div>

      <div>
        <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.position.ticker') }}</label>
        <input v-model="ticker" type="text" class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 uppercase focus:outline-none focus:border-amber-500/50" @input="ticker = ticker.toUpperCase()" />
      </div>
      <div>
        <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.position.quantity') }}</label>
        <input v-model="quantity" type="number" min="0" step="1" class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-amber-500/50" />
      </div>
      <div>
        <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.position.currency') }}</label>
        <select v-model="currency" class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-amber-500/50">
          <option v-for="c in CURRENCIES" :key="c" :value="c">{{ c }}</option>
        </select>
      </div>
      <div>
        <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.position.price') }} <span v-if="isNonUsd" class="text-zinc-500">({{ currency }})</span></label>
        <input v-model="currentPrice" type="number" min="0" step="0.01" class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-amber-500/50" />
      </div>
      <div v-if="isNonUsd" class="col-span-2">
        <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.position.fxRate') }}</label>
        <input v-model="fxRate" type="number" min="0.000001" step="0.0001" class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-amber-500/50" />
      </div>
      <div v-if="isStock">
        <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.position.mmRate') }}</label>
        <input v-model="mmRate" type="number" min="0" max="1" step="0.01" class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-amber-500/50" />
      </div>
    </div>

    <p v-if="formError" class="text-xs text-red-400">{{ formError }}</p>

    <button class="flex items-center gap-2 text-sm px-4 py-2 bg-amber-500/20 border border-amber-500/30 text-amber-300 rounded hover:bg-amber-500/30 transition-colors" @click="addToSimulation">
      <Plus class="w-4 h-4" />
      {{ t('margin.simulation.add') }}
    </button>
  </div>
</template>
