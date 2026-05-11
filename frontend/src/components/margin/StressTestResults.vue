<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { useMarginStore } from '../../stores/marginStore'
import type { ScenarioRow } from '../../stores/marginStore'

const { t } = useI18n()
const store = useMarginStore()

const result = computed(() => store.stressResult)

function rowClass(row: ScenarioRow, mm: number): string {
  if (row.new_exliq <= 0) return 'bg-red-400/10 text-red-400 font-semibold border-l-2 border-red-500'
  if (mm > 0 && row.new_exliq <= mm * 0.5) return 'bg-amber-400/5 text-amber-300'
  return ''
}

function isFirstMarginCall(row: ScenarioRow, index: number): boolean {
  const scenarios = result.value?.scenarios ?? []
  if (row.new_exliq > 0) return false
  const prevOk = index === 0 || (scenarios[index - 1]?.new_exliq ?? 1) > 0
  return prevOk
}

function fmt(n: number): string {
  return n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function fmtChange(n: number): string {
  const abs = Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return n >= 0 ? `+$${abs}` : `-$${abs}`
}
</script>

<template>
  <div v-if="result" class="space-y-4">
    <!-- Critical threshold card -->
    <div class="panel">
      <p class="text-xs text-zinc-500 mb-1">{{ t('margin.results.criticalAt') }}</p>
      <div v-if="result.critical_shock_pct !== null && result.critical_shock_pct >= -100" class="flex items-baseline gap-2">
        <span class="text-3xl font-bold text-red-400">{{ result.critical_shock_pct.toFixed(1) }}%</span>
        <span class="text-sm text-zinc-400">price drop</span>
      </div>
      <div v-else-if="result.critical_shock_pct !== null && result.critical_shock_pct < -100" class="flex items-baseline gap-2">
        <span class="text-3xl font-bold text-emerald-400">{{ t('margin.results.noRisk') }}</span>
      </div>
      <p v-else class="text-sm text-emerald-400">{{ t('margin.results.noCritical') }}</p>

      <!-- Per-position breakdown -->
      <div class="mt-3">
        <p class="text-xs text-zinc-500 mb-2">{{ t('margin.results.perPosition') }}</p>
        <div v-if="result.critical_price_per_position.length > 0" class="space-y-1">
          <div
            v-for="pos in result.critical_price_per_position"
            :key="pos.ticker"
            class="flex justify-between text-xs text-zinc-400"
          >
            <span class="font-mono text-zinc-300">{{ pos.ticker }}</span>
            <span>${{ pos.critical_price.toFixed(2) }} ({{ pos.shock_pct.toFixed(1) }}%)</span>
          </div>
        </div>
        <p v-else class="text-xs text-emerald-500">{{ t('margin.results.perPositionSafe') }}</p>
      </div>
    </div>

    <!-- Scenario table -->
    <div class="panel overflow-x-auto">
      <table class="w-full text-sm">
        <thead>
          <tr class="text-xs text-zinc-500 border-b border-zinc-800">
            <th class="text-left py-2 pr-3">Shock %</th>
            <th class="text-right py-2 pr-3">New ELV</th>
            <th class="text-right py-2 pr-3">New MM</th>
            <th class="text-right py-2 pr-3">{{ t('margin.summary.currentExLiq') }}</th>
            <th class="text-right py-2">Δ ExLiq</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="(row, idx) in result.scenarios"
            :key="row.shock_pct"
            :class="['border-b border-zinc-800/40 transition-colors', rowClass(row, result.summary.total_mm)]"
          >
            <td class="py-2 pr-3 font-mono">
              <span>{{ row.shock_pct }}%</span>
              <span
                v-if="isFirstMarginCall(row, idx)"
                class="ml-2 text-xs bg-red-500/20 text-red-400 border border-red-500/30 px-1.5 py-0.5 rounded"
              >
                MARGIN CALL
              </span>
            </td>
            <td class="py-2 pr-3 text-right">${{ fmt(row.new_elv) }}</td>
            <td class="py-2 pr-3 text-right">${{ fmt(row.new_mm) }}</td>
            <td class="py-2 pr-3 text-right">${{ fmt(row.new_exliq) }}</td>
            <td class="py-2 text-right" :class="row.exliq_change >= 0 ? 'text-emerald-400' : 'text-red-400'">
              {{ fmtChange(row.exliq_change) }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>

  <!-- Empty state -->
  <div v-else class="panel text-sm text-zinc-500 text-center py-6">
    {{ t('margin.results.noData') }}
  </div>
</template>
