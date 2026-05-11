<script setup lang="ts">
import { ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { Plus } from 'lucide-vue-next'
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
const notes = ref('')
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
  notes.value = ''
  formError.value = null
}

async function submit() {
  formError.value = null

  if (!ticker.value.trim()) {
    formError.value = t('margin.position.ticker') + ' is required'
    return
  }
  if (!quantity.value || Number(quantity.value) <= 0) {
    formError.value = t('margin.position.quantity') + ' must be > 0'
    return
  }
  if (!currentPrice.value || Number(currentPrice.value) <= 0) {
    formError.value = t('margin.position.price') + ' must be > 0'
    return
  }

  const data: MarginPositionInput = {
    ticker: ticker.value.trim().toUpperCase(),
    position_type: positionType.value,
    quantity: quantity.value,
    current_price: currentPrice.value,
    mm_rate: isStock.value ? mmRate.value : '0.25',
    currency: currency.value,
    fx_rate: isNonUsd.value ? fxRate.value : '1.0',
    notes: notes.value,
  }

  const ok = await store.addPosition(data)
  if (ok) {
    resetForm()
  } else {
    formError.value = 'Failed to add position. Please try again.'
  }
}
</script>

<template>
  <div class="panel space-y-4">
    <h3 class="text-sm font-semibold text-zinc-300">{{ t('margin.position.add') }}</h3>

    <!-- Type toggle -->
    <div class="flex gap-1 p-1 bg-zinc-800 rounded w-fit">
      <button
        v-for="type in (['STOCK', 'LEAPS'] as const)"
        :key="type"
        :class="[
          'px-3 py-1 text-xs rounded transition-colors',
          positionType === type
            ? 'bg-zinc-600 text-zinc-100 font-semibold'
            : 'text-zinc-400 hover:text-zinc-200'
        ]"
        @click="positionType = type"
      >
        {{ type === 'STOCK' ? t('margin.position.stock') : t('margin.position.leaps') }}
      </button>
    </div>

    <!-- Fields -->
    <div class="grid grid-cols-2 gap-3">
      <div>
        <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.position.ticker') }}</label>
        <input
          v-model="ticker"
          type="text"
          class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 uppercase focus:outline-none focus:border-zinc-500"
          @input="ticker = ticker.toUpperCase()"
        />
      </div>
      <div>
        <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.position.quantity') }}</label>
        <input
          v-model="quantity"
          type="number"
          min="0"
          step="1"
          class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-zinc-500"
        />
      </div>
      <!-- Currency selector -->
      <div>
        <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.position.currency') }}</label>
        <select
          v-model="currency"
          class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-zinc-500"
        >
          <option v-for="c in CURRENCIES" :key="c" :value="c">{{ c }}</option>
        </select>
      </div>
      <div>
        <label class="block text-xs text-zinc-400 mb-1">
          {{ t('margin.position.price') }}
          <span v-if="isNonUsd" class="text-zinc-500">({{ currency }})</span>
        </label>
        <input
          v-model="currentPrice"
          type="number"
          min="0"
          step="0.01"
          class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-zinc-500"
        />
      </div>
      <!-- FX rate — only shown for non-USD -->
      <div v-if="isNonUsd" class="col-span-2">
        <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.position.fxRate') }}</label>
        <input
          v-model="fxRate"
          type="number"
          min="0.000001"
          step="0.0001"
          class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-zinc-500"
        />
        <p class="text-xs text-zinc-600 mt-1">{{ t('margin.position.fxRateHint', { currency }) }}</p>
      </div>
      <div v-if="isStock">
        <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.position.mmRate') }}</label>
        <input
          v-model="mmRate"
          type="number"
          min="0"
          max="1"
          step="0.01"
          class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-zinc-500"
        />
        <p class="text-xs text-zinc-600 mt-1">{{ t('margin.position.mmRateHint') }}</p>
      </div>
      <div class="col-span-2">
        <label class="block text-xs text-zinc-400 mb-1">{{ t('margin.position.notes') }}</label>
        <input
          v-model="notes"
          type="text"
          class="w-full bg-zinc-800 border border-zinc-700 rounded px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-zinc-500"
        />
      </div>
    </div>

    <!-- Error -->
    <p v-if="formError" class="text-xs text-red-400">{{ formError }}</p>

    <!-- Submit -->
    <button class="btn-primary flex items-center gap-2 text-sm" @click="submit">
      <Plus class="w-4 h-4" />
      {{ t('margin.position.add') }}
    </button>
  </div>
</template>
