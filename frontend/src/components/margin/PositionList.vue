<script setup lang="ts">
import { ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { Pencil, Trash2, Check, X } from 'lucide-vue-next'
import { useMarginStore } from '../../stores/marginStore'
import type { MarginPosition } from '../../stores/marginStore'

const { t } = useI18n()
const store = useMarginStore()

const editingId = ref<number | null>(null)
const editPrice = ref('')
const editQuantity = ref('')
const editMmRate = ref('')
const editFxRate = ref('')
const editNotes = ref('')

const positions = computed(() => store.positions)

function positionValue(pos: MarginPosition): number {
  return Number(pos.quantity) * Number(pos.current_price) * Number(pos.fx_rate)
}

function positionMM(pos: MarginPosition): number {
  if (pos.position_type !== 'STOCK') return 0
  return positionValue(pos) * Number(pos.mm_rate)
}

function formatPrice(pos: MarginPosition): string {
  const price = Number(pos.current_price)
  if (pos.currency === 'USD') return '$' + fmt(price)
  return price.toLocaleString('en-US', { maximumFractionDigits: 2 }) + '\u00a0' + pos.currency
}

const totalValue = computed(() =>
  positions.value.reduce((sum, p) => sum + positionValue(p), 0),
)
const totalMM = computed(() =>
  positions.value.reduce((sum, p) => sum + positionMM(p), 0),
)

function startEdit(pos: MarginPosition) {
  editingId.value = pos.id
  editPrice.value = pos.current_price
  editQuantity.value = pos.quantity
  editMmRate.value = pos.mm_rate
  editFxRate.value = pos.fx_rate
  editNotes.value = pos.notes
}

function cancelEdit() {
  editingId.value = null
}

async function saveEdit(id: number) {
  const ok = await store.updatePosition(id, {
    current_price: editPrice.value,
    quantity: editQuantity.value,
    mm_rate: editMmRate.value,
    fx_rate: editFxRate.value,
    notes: editNotes.value,
  })
  if (ok) editingId.value = null
}

async function remove(id: number) {
  if (!window.confirm(t('margin.position.confirmRemove'))) return
  await store.removePosition(id)
}

function fmt(n: number): string {
  return n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
</script>

<template>
  <div class="panel">
    <div v-if="positions.length === 0" class="text-sm text-zinc-500 text-center py-4">
      {{ t('margin.position.empty') }}
    </div>

    <div v-else class="overflow-x-auto">
      <table class="w-full text-sm">
        <thead>
          <tr class="text-xs text-zinc-500 border-b border-zinc-800">
            <th class="text-left py-2 pr-3">{{ t('margin.position.ticker') }}</th>
            <th class="text-left py-2 pr-3">{{ t('margin.position.type') }}</th>
            <th class="text-right py-2 pr-3">{{ t('margin.position.quantity') }}</th>
            <th class="text-right py-2 pr-3">{{ t('margin.position.price') }}</th>
            <th class="text-right py-2 pr-3">Value</th>
            <th class="text-right py-2 pr-3">MM Req</th>
            <th class="text-right py-2">Actions</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="pos in positions" :key="pos.id">
            <!-- Normal row -->
            <tr v-if="editingId !== pos.id" class="border-b border-zinc-800/50 hover:bg-zinc-800/30">
              <td class="py-2 pr-3 font-mono text-zinc-100">{{ pos.ticker }}</td>
              <td class="py-2 pr-3">
                <span :class="['text-xs px-1.5 py-0.5 rounded', pos.position_type === 'STOCK' ? 'bg-blue-400/10 text-blue-300' : 'bg-purple-400/10 text-purple-300']">
                  {{ pos.position_type }}
                </span>
              </td>
              <td class="py-2 pr-3 text-right text-zinc-300">{{ Number(pos.quantity).toLocaleString() }}</td>
              <td class="py-2 pr-3 text-right text-zinc-300">
                {{ formatPrice(pos) }}
                <span v-if="pos.currency !== 'USD'" class="block text-xs text-zinc-600">FX {{ Number(pos.fx_rate).toFixed(4) }}</span>
              </td>
              <td class="py-2 pr-3 text-right text-zinc-100">${{ fmt(positionValue(pos)) }}</td>
              <td class="py-2 pr-3 text-right text-zinc-300">
                <template v-if="pos.position_type === 'STOCK'">
                  <span>${{ fmt(positionMM(pos)) }}</span>
                  <span class="block text-xs text-zinc-600">{{ (Number(pos.mm_rate) * 100).toFixed(0) }}%</span>
                </template>
                <span v-else>—</span>
              </td>
              <td class="py-2 text-right">
                <div class="flex justify-end gap-2">
                  <button class="text-zinc-500 hover:text-zinc-200 transition-colors" @click="startEdit(pos)">
                    <Pencil class="w-3.5 h-3.5" />
                  </button>
                  <button class="text-zinc-500 hover:text-red-400 transition-colors" @click="remove(pos.id)">
                    <Trash2 class="w-3.5 h-3.5" />
                  </button>
                </div>
              </td>
            </tr>

            <!-- Inline edit row -->
            <tr v-else class="border-b border-zinc-700 bg-zinc-800/50">
              <td class="py-2 pr-3 font-mono text-zinc-100">{{ pos.ticker }}</td>
              <td class="py-2 pr-3 text-xs text-zinc-400">{{ pos.position_type }}</td>
              <td class="py-2 pr-3">
                <input v-model="editQuantity" type="number" step="1" class="w-20 bg-zinc-700 rounded px-2 py-1 text-sm text-zinc-100 text-right focus:outline-none" />
              </td>
              <td class="py-2 pr-3">
                <div class="flex flex-col gap-1">
                  <input v-model="editPrice" type="number" step="0.01" class="w-24 bg-zinc-700 rounded px-2 py-1 text-sm text-zinc-100 text-right focus:outline-none" />
                  <input v-if="pos.currency !== 'USD'" v-model="editFxRate" type="number" step="0.0001" min="0.000001" placeholder="FX rate" class="w-24 bg-zinc-700 rounded px-2 py-1 text-xs text-zinc-300 text-right focus:outline-none" />
                </div>
              </td>
              <td class="py-2 pr-3 text-right text-zinc-400">—</td>
              <td class="py-2 pr-3">
                <input v-if="pos.position_type === 'STOCK'" v-model="editMmRate" type="number" step="0.01" min="0" max="1" class="w-16 bg-zinc-700 rounded px-2 py-1 text-sm text-zinc-100 text-right focus:outline-none" />
                <span v-else class="text-zinc-500">—</span>
              </td>
              <td class="py-2 text-right">
                <div class="flex justify-end gap-2">
                  <button class="text-emerald-400 hover:text-emerald-300 transition-colors" @click="saveEdit(pos.id)">
                    <Check class="w-3.5 h-3.5" />
                  </button>
                  <button class="text-zinc-500 hover:text-zinc-200 transition-colors" @click="cancelEdit">
                    <X class="w-3.5 h-3.5" />
                  </button>
                </div>
              </td>
            </tr>
          </template>

          <!-- Footer totals -->
          <tr class="text-xs text-zinc-400 border-t border-zinc-700 font-semibold">
            <td colspan="4" class="pt-2">Total</td>
            <td class="pt-2 text-right text-zinc-100">${{ fmt(totalValue) }}</td>
            <td class="pt-2 text-right text-zinc-100">${{ fmt(totalMM) }}</td>
            <td></td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
