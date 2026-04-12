<script setup lang="ts">
/**
 * PortfolioManager.vue — Add, edit and remove portfolio positions.
 *
 * Displays a table of current positions with inline edit/delete actions.
 * A collapsible form at the bottom allows adding new positions.
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Edit2, Plus, Trash2, X, Check, Loader2, ChevronDown, ChevronUp } from 'lucide-vue-next'
import { useAssistantStore, type PortfolioPosition, type PortfolioPositionInput, type PortfolioOptionLegInput } from '../stores/assistantStore'

const { t } = useI18n()
const store = useAssistantStore()

// ── Add form ──────────────────────────────────────────────────────────────────
const showAddForm = ref(false)
const addError = ref<string | null>(null)
const addLoading = ref(false)

const emptyForm = (): PortfolioPositionInput => ({
  ticker: '',
  quantity: '',
  avg_cost: '',
  position_type: 'long',
  opened_at: new Date().toISOString().slice(0, 10),
  notes: '',
})
const form = ref<PortfolioPositionInput>(emptyForm())

async function handleAdd(): Promise<void> {
  addError.value = null
  addLoading.value = true
  const ok = await store.addPosition(form.value)
  addLoading.value = false
  if (ok) {
    form.value = emptyForm()
    showAddForm.value = false
  } else {
    addError.value = t('assistant.portfolio.addError')
  }
}

function cancelAdd(): void {
  form.value = emptyForm()
  addError.value = null
  showAddForm.value = false
}

// ── Inline edit ───────────────────────────────────────────────────────────────
const editingId = ref<number | null>(null)
const editForm = ref<Partial<PortfolioPositionInput>>({})
const editLoading = ref(false)

function startEdit(pos: PortfolioPosition): void {
  editingId.value = pos.id
  editForm.value = {
    quantity: pos.quantity,
    avg_cost: pos.avg_cost,
    notes: pos.notes,
  }
}

function cancelEdit(): void {
  editingId.value = null
  editForm.value = {}
}

async function saveEdit(id: number): Promise<void> {
  editLoading.value = true
  await store.updatePosition(id, editForm.value)
  editLoading.value = false
  editingId.value = null
}

// ── Delete ────────────────────────────────────────────────────────────────────
const deletingId = ref<number | null>(null)

async function handleDelete(id: number): Promise<void> {
  deletingId.value = id
  await store.removePosition(id)
  deletingId.value = null
}

// ── Option legs ───────────────────────────────────────────────────────────────
const expandedLegs = ref<Set<number>>(new Set())
const legFormByPos = ref<Record<number, PortfolioOptionLegInput>>({})
const legDirectionByPos = ref<Record<number, 'long' | 'short'>>({})
const legLoadingByPos = ref<Record<number, boolean>>({})

function toggleLegs(posId: number): void {
  if (expandedLegs.value.has(posId)) {
    expandedLegs.value.delete(posId)
  } else {
    expandedLegs.value.add(posId)
    if (!legFormByPos.value[posId]) {
      legFormByPos.value[posId] = { option_type: 'call', quantity: '', strike: '', expiry: '' }
    }
    if (!legDirectionByPos.value[posId]) {
      legDirectionByPos.value[posId] = 'long'
    }
  }
}

function emptyLegForm(): PortfolioOptionLegInput {
  return { option_type: 'call', quantity: '', strike: '', expiry: '' }
}

async function handleAddLeg(posId: number): Promise<void> {
  const form = legFormByPos.value[posId]
  if (!form || !form.quantity || !form.strike || !form.expiry) return
  const direction = legDirectionByPos.value[posId] ?? 'long'
  const signedQty = direction === 'short'
    ? String(-Math.abs(Number(form.quantity)))
    : String(Math.abs(Number(form.quantity)))
  legLoadingByPos.value[posId] = true
  const ok = await store.addLeg(posId, { ...form, quantity: signedQty })
  legLoadingByPos.value[posId] = false
  if (ok) {
    legFormByPos.value[posId] = emptyLegForm()
  }
}

async function handleRemoveLeg(posId: number, legId: number): Promise<void> {
  await store.removeLeg(posId, legId)
}

const hasPositions = computed(() => store.positions.length > 0)
</script>

<template>
  <div class="space-y-3">
    <!-- Header -->
    <div class="flex items-center justify-between">
      <h3 class="text-sm font-semibold text-gray-300">
        {{ t('assistant.portfolio.title') }}
      </h3>
      <button
        class="flex items-center gap-1 text-xs text-accent-cyan hover:text-cyan-300 transition-colors"
        @click="showAddForm = !showAddForm"
      >
        <Plus class="w-3.5 h-3.5" />
        {{ t('assistant.portfolio.addBtn') }}
      </button>
    </div>

    <!-- Positions table -->
    <div v-if="store.positionsLoading" class="text-center py-4 text-gray-500 text-xs">
      <Loader2 class="w-4 h-4 animate-spin inline mr-1" />
      {{ t('common.refreshing') }}
    </div>

    <div v-else-if="hasPositions" class="overflow-x-auto">
      <table class="w-full text-xs">
        <thead>
          <tr class="text-gray-500 border-b border-border-subtle">
            <th class="text-left pb-1.5 pr-3 font-medium">{{ t('assistant.portfolio.colTicker') }}</th>
            <th class="text-left pb-1.5 pr-3 font-medium">{{ t('assistant.portfolio.colType') }}</th>
            <th class="text-right pb-1.5 pr-3 font-medium">{{ t('assistant.portfolio.colQty') }}</th>
            <th class="text-right pb-1.5 pr-3 font-medium">{{ t('assistant.portfolio.colCost') }}</th>
            <th class="text-left pb-1.5 pr-3 font-medium">{{ t('assistant.portfolio.colOpened') }}</th>
            <th class="pb-1.5 font-medium"></th>
          </tr>
        </thead>
        <tbody>
          <template
            v-for="pos in store.positions"
            :key="pos.id"
          >
          <tr
            class="border-b border-border-subtle/40 hover:bg-surface-700/30 transition-colors"
          >
            <template v-if="editingId === pos.id">
              <!-- Edit row -->
              <td class="py-1.5 pr-3 font-mono font-semibold text-accent-cyan">{{ pos.ticker }}</td>
              <td class="py-1.5 pr-3 text-gray-400">{{ pos.position_type }}</td>
              <td class="py-1.5 pr-3">
                <input
                  v-model="editForm.quantity"
                  type="number"
                  step="0.01"
                  class="w-20 bg-surface-700 border border-border-subtle rounded px-1.5 py-0.5 text-right text-gray-200 focus:outline-none focus:border-accent-cyan"
                />
              </td>
              <td class="py-1.5 pr-3">
                <input
                  v-model="editForm.avg_cost"
                  type="number"
                  step="0.01"
                  class="w-24 bg-surface-700 border border-border-subtle rounded px-1.5 py-0.5 text-right text-gray-200 focus:outline-none focus:border-accent-cyan"
                />
              </td>
              <td class="py-1.5 pr-3 text-gray-500">{{ pos.opened_at }}</td>
              <td class="py-1.5">
                <div class="flex gap-1.5">
                  <button
                    class="text-emerald-400 hover:text-emerald-300 disabled:opacity-40"
                    :disabled="editLoading"
                    @click="saveEdit(pos.id)"
                  >
                    <Check class="w-3.5 h-3.5" />
                  </button>
                  <button class="text-gray-500 hover:text-gray-300" @click="cancelEdit">
                    <X class="w-3.5 h-3.5" />
                  </button>
                </div>
              </td>
            </template>

            <template v-else>
              <!-- Display row -->
              <td class="py-1.5 pr-3 font-mono font-semibold text-accent-cyan">
                <div class="flex items-center gap-1">
                  {{ pos.ticker }}
                  <!-- option leg toggle badge -->
                  <button
                    class="flex items-center gap-0.5 text-[9px] font-bold px-1 py-0.5 rounded transition-colors"
                    :class="pos.option_legs.length > 0
                      ? 'bg-violet-500/20 text-violet-300 hover:bg-violet-500/30'
                      : 'bg-surface-700 text-gray-600 hover:text-gray-400'"
                    :title="t('assistant.portfolio.legsToggle')"
                    @click.stop="toggleLegs(pos.id)"
                  >
                    <span v-if="pos.option_legs.length > 0">{{ pos.option_legs.length }}×OPT</span>
                    <span v-else>+OPT</span>
                    <ChevronDown v-if="!expandedLegs.has(pos.id)" class="w-2.5 h-2.5" />
                    <ChevronUp v-else class="w-2.5 h-2.5" />
                  </button>
                </div>
              </td>
              <td class="py-1.5 pr-3">
                <span
                  :class="pos.position_type === 'long' ? 'text-emerald-400' : 'text-red-400'"
                  class="font-mono text-xs"
                >
                  {{ pos.position_type.toUpperCase() }}
                </span>
              </td>
              <td class="py-1.5 pr-3 text-right text-gray-300 font-mono">{{ pos.quantity }}</td>
              <td class="py-1.5 pr-3 text-right text-gray-300 font-mono">${{ pos.avg_cost }}</td>
              <td class="py-1.5 pr-3 text-gray-500">{{ pos.opened_at }}</td>
              <td class="py-1.5">
                <div class="flex gap-1.5">
                  <button
                    class="text-gray-500 hover:text-accent-cyan transition-colors"
                    @click="startEdit(pos)"
                  >
                    <Edit2 class="w-3 h-3" />
                  </button>
                  <button
                    class="text-gray-500 hover:text-red-400 transition-colors disabled:opacity-40"
                    :disabled="deletingId === pos.id"
                    @click="handleDelete(pos.id)"
                  >
                    <Trash2 class="w-3 h-3" />
                  </button>
                </div>
              </td>
            </template>
          </tr>

          <!-- Option legs expanded panel -->
          <tr
            v-if="expandedLegs.has(pos.id)"
          >
            <td colspan="6" class="pb-2 pt-0 px-0">
              <div class="ml-2 mr-1 bg-surface-800/60 border border-violet-500/20 rounded-lg p-2 space-y-2">
                <!-- Existing legs list -->
                <div v-if="pos.option_legs.length > 0" class="space-y-1">
                  <div
                    v-for="leg in pos.option_legs"
                    :key="leg.id"
                    class="flex items-center gap-2 text-[11px] font-mono"
                  >
                    <span
                      class="font-bold px-1.5 py-0.5 rounded text-[10px]"
                      :class="leg.option_type === 'call' ? 'bg-emerald-500/15 text-emerald-400' : 'bg-red-500/15 text-red-400'"
                    >{{ leg.option_type.toUpperCase() }}</span>
                    <span class="text-gray-300">
                      <span :class="parseFloat(leg.quantity) > 0 ? 'text-emerald-400' : 'text-red-400'" class="font-bold text-[10px]">
                        {{ parseFloat(leg.quantity) > 0 ? 'LONG' : 'SHORT' }}
                      </span>
                      {{ Math.abs(parseFloat(leg.quantity)) }}x
                    </span>
                    <span class="text-gray-400">${{ parseFloat(leg.strike).toFixed(2) }}</span>
                    <span class="text-gray-600">exp {{ leg.expiry }}</span>
                    <button
                      class="ml-auto text-gray-600 hover:text-red-400 transition-colors"
                      @click="handleRemoveLeg(pos.id, leg.id)"
                    >
                      <X class="w-3 h-3" />
                    </button>
                  </div>
                </div>

                <!-- Add leg form -->
                <div class="grid grid-cols-5 gap-1.5 items-end">
                  <div>
                    <label class="block text-[10px] text-gray-600 mb-0.5">{{ t('assistant.portfolio.optionDir') }}</label>
                    <div class="flex rounded overflow-hidden border border-border-subtle">
                      <button
                        class="flex-1 py-0.5 text-xs font-bold transition-colors"
                        :class="(legDirectionByPos[pos.id] ?? 'long') === 'long'
                          ? 'bg-emerald-500/20 text-emerald-400'
                          : 'bg-surface-700 text-gray-600 hover:text-gray-400'"
                        @click="legDirectionByPos[pos.id] = 'long'"
                      >LONG</button>
                      <button
                        class="flex-1 py-0.5 text-xs font-bold transition-colors"
                        :class="(legDirectionByPos[pos.id] ?? 'long') === 'short'
                          ? 'bg-red-500/20 text-red-400'
                          : 'bg-surface-700 text-gray-600 hover:text-gray-400'"
                        @click="legDirectionByPos[pos.id] = 'short'"
                      >SHORT</button>
                    </div>
                  </div>
                  <div>
                    <label class="block text-[10px] text-gray-600 mb-0.5">{{ t('assistant.portfolio.optionType') }}</label>
                    <select
                      v-model="legFormByPos[pos.id].option_type"
                      class="w-full bg-surface-700 border border-border-subtle rounded px-1.5 py-0.5 text-xs text-gray-200 focus:outline-none focus:border-violet-400"
                    >
                      <option value="call">CALL</option>
                      <option value="put">PUT</option>
                    </select>
                  </div>
                  <div>
                    <label class="block text-[10px] text-gray-600 mb-0.5">{{ t('assistant.portfolio.optionQty') }}</label>
                    <input
                      v-model="legFormByPos[pos.id].quantity"
                      type="number"
                      step="1"
                      min="1"
                      placeholder="10"
                      class="w-full bg-surface-700 border border-border-subtle rounded px-1.5 py-0.5 text-xs text-gray-200 focus:outline-none focus:border-violet-400"
                    />
                  </div>
                  <div>
                    <label class="block text-[10px] text-gray-600 mb-0.5">{{ t('assistant.portfolio.optionStrike') }}</label>
                    <input
                      v-model="legFormByPos[pos.id].strike"
                      type="number"
                      step="0.5"
                      placeholder="180"
                      class="w-full bg-surface-700 border border-border-subtle rounded px-1.5 py-0.5 text-xs text-gray-200 focus:outline-none focus:border-violet-400"
                    />
                  </div>
                  <div>
                    <label class="block text-[10px] text-gray-600 mb-0.5">{{ t('assistant.portfolio.optionExpiry') }}</label>
                    <input
                      v-model="legFormByPos[pos.id].expiry"
                      type="date"
                      class="w-full bg-surface-700 border border-border-subtle rounded px-1.5 py-0.5 text-xs text-gray-200 focus:outline-none focus:border-violet-400"
                    />
                  </div>
                </div>
                <button
                  class="flex items-center gap-1 text-[10px] text-violet-400 hover:text-violet-200 transition-colors disabled:opacity-40"
                  :disabled="legLoadingByPos[pos.id] || !legFormByPos[pos.id]?.quantity || !legFormByPos[pos.id]?.strike || !legFormByPos[pos.id]?.expiry"
                  @click="handleAddLeg(pos.id)"
                >
                  <Loader2 v-if="legLoadingByPos[pos.id]" class="w-3 h-3 animate-spin" />
                  <Plus v-else class="w-3 h-3" />
                  {{ t('assistant.portfolio.addLegBtn') }}
                </button>
              </div>
            </td>
          </tr>
          </template>
        </tbody>
      </table>
    </div>

    <p v-else class="text-xs text-gray-600 italic">
      {{ t('assistant.portfolio.empty') }}
    </p>

    <!-- Add form -->
    <div
      v-if="showAddForm"
      class="border border-border-subtle rounded-lg p-3 bg-surface-800/60 space-y-2.5"
    >
      <p class="text-xs font-semibold text-gray-400">{{ t('assistant.portfolio.addTitle') }}</p>

      <div class="grid grid-cols-2 gap-2">
        <div>
          <label class="block text-xs text-gray-500 mb-0.5">{{ t('assistant.portfolio.colTicker') }}</label>
          <input
            v-model="form.ticker"
            type="text"
            placeholder="AAPL"
            maxlength="10"
            class="w-full bg-surface-700 border border-border-subtle rounded px-2 py-1 text-sm text-gray-200 uppercase focus:outline-none focus:border-accent-cyan"
          />
        </div>
        <div>
          <label class="block text-xs text-gray-500 mb-0.5">{{ t('assistant.portfolio.colType') }}</label>
          <select
            v-model="form.position_type"
            class="w-full bg-surface-700 border border-border-subtle rounded px-2 py-1 text-sm text-gray-200 focus:outline-none focus:border-accent-cyan"
          >
            <option value="long">LONG</option>
            <option value="short">SHORT</option>
          </select>
        </div>
        <div>
          <label class="block text-xs text-gray-500 mb-0.5">{{ t('assistant.portfolio.colQty') }}</label>
          <input
            v-model="form.quantity"
            type="number"
            step="0.01"
            placeholder="100"
            class="w-full bg-surface-700 border border-border-subtle rounded px-2 py-1 text-sm text-gray-200 focus:outline-none focus:border-accent-cyan"
          />
        </div>
        <div>
          <label class="block text-xs text-gray-500 mb-0.5">{{ t('assistant.portfolio.colCost') }}</label>
          <input
            v-model="form.avg_cost"
            type="number"
            step="0.01"
            placeholder="150.00"
            class="w-full bg-surface-700 border border-border-subtle rounded px-2 py-1 text-sm text-gray-200 focus:outline-none focus:border-accent-cyan"
          />
        </div>
        <div>
          <label class="block text-xs text-gray-500 mb-0.5">{{ t('assistant.portfolio.colOpened') }}</label>
          <input
            v-model="form.opened_at"
            type="date"
            class="w-full bg-surface-700 border border-border-subtle rounded px-2 py-1 text-sm text-gray-200 focus:outline-none focus:border-accent-cyan"
          />
        </div>
        <div>
          <label class="block text-xs text-gray-500 mb-0.5">{{ t('assistant.portfolio.colNotes') }}</label>
          <input
            v-model="form.notes"
            type="text"
            placeholder="optional"
            maxlength="200"
            class="w-full bg-surface-700 border border-border-subtle rounded px-2 py-1 text-sm text-gray-200 focus:outline-none focus:border-accent-cyan"
          />
        </div>
      </div>

      <!-- Options hint -->
      <div class="flex items-center gap-2 rounded border border-violet-500/20 bg-violet-500/5 px-2.5 py-1.5">
        <span class="text-violet-400/70 text-xs">⚡</span>
        <p class="text-[11px] text-gray-500">
          {{ t('assistant.portfolio.legsAfterSave') }}
        </p>
      </div>

      <p v-if="addError" class="text-xs text-red-400">{{ addError }}</p>

      <div class="flex gap-2 pt-1">
        <button
          class="flex-1 bg-accent-cyan/10 hover:bg-accent-cyan/20 text-accent-cyan text-xs font-semibold py-1.5 rounded transition-colors disabled:opacity-40 flex items-center justify-center gap-1"
          :disabled="addLoading || !form.ticker || !form.quantity || !form.avg_cost"
          @click="handleAdd"
        >
          <Loader2 v-if="addLoading" class="w-3.5 h-3.5 animate-spin" />
          <Plus v-else class="w-3.5 h-3.5" />
          {{ t('assistant.portfolio.saveBtn') }}
        </button>
        <button
          class="px-3 text-xs text-gray-500 hover:text-gray-300 transition-colors"
          @click="cancelAdd"
        >
          {{ t('assistant.portfolio.cancelBtn') }}
        </button>
      </div>
    </div>
  </div>
</template>
