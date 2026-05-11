<script setup lang="ts">
import { ref, computed, watch, nextTick } from 'vue'
import { useI18n } from 'vue-i18n'
import { Star, Plus, Pencil, Check, X, AlertCircle } from 'lucide-vue-next'
import { useWatchlistStore } from '../stores/watchlistStore'
import { searchTickers, resolveToTicker } from '../data/tickers'

const { t } = useI18n()
const store = useWatchlistStore()

const emit = defineEmits<{
  (e: 'run', ticker: string): void
}>()

// ── UI State ──────────────────────────────────────────────
type Mode = 'view' | 'add' | 'edit'
const mode = ref<Mode>('view')

// ── Add mode state ────────────────────────────────────────
const addInput = ref('')
const addError = ref<string | null>(null)
const showDropdown = ref(false)
const highlightedIdx = ref(-1)
const addInputRef = ref<HTMLInputElement | null>(null)

const suggestions = computed(() => {
  return searchTickers(addInput.value, 8).filter(t => !store.hasTicker(t.sym))
})

watch(suggestions, () => { highlightedIdx.value = -1 })
watch(addInput, () => { addError.value = null })

function openAddMode() {
  mode.value = 'add'
  addInput.value = ''
  addError.value = null
  showDropdown.value = true
  highlightedIdx.value = -1
  nextTick(() => { addInputRef.value?.focus() })
}

function openEditMode() {
  mode.value = 'edit'
}

function closeExtra() {
  mode.value = 'view'
  addInput.value = ''
  addError.value = null
  showDropdown.value = false
}

// ── Add logic ─────────────────────────────────────────────
async function confirmAdd(sym?: string) {
  const raw = sym ?? addInput.value
  const target = sym ? sym.trim().toUpperCase() : resolveToTicker(raw)
  if (!target) return

  const result = await store.addTicker(target)
  if (result === 'ok') {
    addInput.value = ''
    addError.value = null
    showDropdown.value = false
    mode.value = 'view'
  } else if (result === 'duplicate') {
    addError.value = t('watchlist.errorDuplicate', { sym: target })
  } else if (result === 'invalid') {
    addError.value = t('watchlist.errorInvalid')
  } else if (result === 'max_reached') {
    addError.value = t('watchlist.errorMax', { max: store.MAX_ITEMS })
  }
}

function pickSuggestion(sym: string) {
  confirmAdd(sym)
}

function onAddKeydown(e: KeyboardEvent) {
  if (!showDropdown.value || !suggestions.value.length) {
    if (e.key === 'ArrowDown') { showDropdown.value = true; e.preventDefault() }
    if (e.key === 'Enter') { e.preventDefault(); confirmAdd() }
    if (e.key === 'Escape') { e.preventDefault(); closeExtra() }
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
      confirmAdd()
    }
  } else if (e.key === 'Escape') {
    e.preventDefault()
    closeExtra()
  }
}

function onAddBlur() {
  window.setTimeout(() => { showDropdown.value = false; highlightedIdx.value = -1 }, 150)
}

// ── Run ticker ────────────────────────────────────────────
function runTicker(sym: string) {
  if (mode.value === 'edit') return
  emit('run', sym)
}
</script>

<template>
  <div class="panel-glass-cyan rounded-xl overflow-visible relative z-10">
    <!-- Header -->
    <div class="flex items-center justify-between px-5 pt-4 pb-3 border-b border-border-muted">
      <div class="flex items-center gap-2">
        <div class="w-7 h-7 rounded-lg bg-accent-cyan/10 flex items-center justify-center">
          <Star class="w-3.5 h-3.5 text-accent-cyan" />
        </div>
        <span class="text-sm font-semibold text-white">{{ t('watchlist.title') }}</span>
        <span class="text-xs text-gray-600 font-mono">({{ store.items.length }}/{{ store.MAX_ITEMS }})</span>
      </div>

      <div class="flex items-center gap-2">
        <!-- Add button (view mode) -->
        <button
          v-if="mode === 'view'"
          class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all duration-150
                 bg-accent-cyan/10 text-accent-cyan hover:bg-accent-cyan/20 active:scale-95
                 disabled:opacity-40 disabled:cursor-not-allowed"
          :disabled="store.isFull()"
          :title="store.isFull() ? t('watchlist.errorMax', { max: store.MAX_ITEMS }) : ''"
          @click="openAddMode"
        >
          <Plus class="w-3.5 h-3.5" />
          {{ t('watchlist.add') }}
        </button>

        <!-- Edit / Done button -->
        <button
          v-if="mode === 'view' && store.items.length > 0"
          class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all duration-150
                 bg-surface-500 text-gray-400 hover:bg-surface-400 hover:text-white active:scale-95"
          @click="openEditMode"
        >
          <Pencil class="w-3 h-3" />
          {{ t('watchlist.edit') }}
        </button>

        <!-- Close button (add / edit mode) -->
        <button
          v-if="mode !== 'view'"
          class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all duration-150
                 bg-emerald-500/10 text-emerald-400 hover:bg-emerald-500/20 active:scale-95"
          @click="closeExtra"
        >
          <Check class="w-3.5 h-3.5" />
          {{ mode === 'edit' ? t('watchlist.done') : t('watchlist.cancel') }}
        </button>
      </div>
    </div>

    <!-- Body -->
    <div class="px-5 py-4 overflow-visible">

      <!-- ── ADD MODE ──────────────────────────────────── -->
      <div v-if="mode === 'add'" class="space-y-3">
        <div class="relative overflow-visible">
          <div class="flex gap-2">
            <input
              ref="addInputRef"
              v-model="addInput"
              type="text"
              class="input-field uppercase flex-1"
              :placeholder="t('watchlist.addPlaceholder')"
              maxlength="40"
              autocomplete="off"
              @click="showDropdown = true"
              @focus="showDropdown = true"
              @blur="onAddBlur"
              @keydown="onAddKeydown"
            />
            <button
              class="btn-primary px-4 py-2 text-sm"
              :disabled="!addInput.trim()"
              @click="confirmAdd()"
            >
              <Plus class="w-4 h-4" />
            </button>
          </div>

          <!-- Error message -->
          <div v-if="addError" class="flex items-center gap-1.5 mt-1.5 text-xs text-red-400">
            <AlertCircle class="w-3.5 h-3.5 flex-shrink-0" />
            {{ addError }}
          </div>

          <!-- Suggestions dropdown -->
          <div
            v-if="showDropdown && suggestions.length"
            class="absolute top-full left-0 right-0 mt-1 z-[200] rounded-xl border border-border-muted overflow-hidden shadow-2xl"
            style="background: rgba(15,22,41,0.98); backdrop-filter: blur(12px);"
          >
            <div class="px-3 py-1.5 border-b border-border-muted">
              <span class="text-xs text-gray-600">{{ t('watchlist.suggestionsLabel') }}</span>
            </div>
            <button
              v-for="(s, i) in suggestions"
              :key="s.sym"
              class="w-full flex items-center gap-3 px-3 py-2.5 transition-colors text-left"
              :class="i === highlightedIdx ? 'bg-surface-500' : 'hover:bg-surface-600'"
              @mousedown.prevent="pickSuggestion(s.sym)"
              @mousemove="highlightedIdx = i"
            >
              <span class="text-base leading-none">{{ s.emoji }}</span>
              <span class="font-mono font-bold text-white text-sm w-14 shrink-0">{{ s.sym }}</span>
              <span class="text-xs text-gray-400 flex-1 truncate">{{ s.name }}</span>
              <span class="text-xs text-gray-600 shrink-0">{{ s.sector }}</span>
              <span v-if="i === highlightedIdx" class="ml-2 text-xs text-gray-600 font-mono shrink-0">↵</span>
            </button>
          </div>
        </div>

        <p class="text-xs text-gray-600">💡 {{ t('watchlist.addTip') }}</p>
      </div>

      <!-- ── EMPTY STATE ───────────────────────────────── -->
      <div
        v-else-if="store.items.length === 0"
        class="py-6 text-center"
      >
        <Star class="w-8 h-8 text-gray-700 mx-auto mb-2" />
        <p class="text-sm text-gray-500">{{ t('watchlist.empty') }}</p>
        <button
          class="mt-3 inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium
                 bg-accent-cyan/10 text-accent-cyan hover:bg-accent-cyan/20 active:scale-95 transition-all"
          @click="openAddMode"
        >
          <Plus class="w-3.5 h-3.5" />
          {{ t('watchlist.addFirst') }}
        </button>
      </div>

      <!-- ── VIEW / EDIT MODE TAGS ─────────────────────── -->
      <div
        v-else
        class="flex flex-wrap gap-2"
      >
        <button
          v-for="item in store.items"
          :key="item.sym"
          class="group relative inline-flex items-center gap-2 px-3 py-2 rounded-lg border transition-all duration-150 select-none"
          :class="mode === 'edit'
            ? 'border-red-500/30 bg-red-500/5 cursor-default'
            : 'border-border-muted bg-surface-600 hover:border-accent-cyan/50 hover:bg-accent-cyan/5 hover:shadow-[0_0_12px_rgba(0,212,255,0.12)] active:scale-95 cursor-pointer'"
          :title="mode === 'edit' ? '' : t('watchlist.runHint', { sym: item.sym })"
          @click="runTicker(item.sym)"
        >
          <span class="text-sm leading-none">{{ item.emoji }}</span>
          <span class="font-mono font-bold text-white text-sm">{{ item.sym }}</span>
          <span class="text-xs text-gray-500">{{ item.sector }}</span>

          <!-- Remove button in edit mode -->
          <button
            v-if="mode === 'edit'"
            class="ml-1 w-4 h-4 rounded-full bg-red-500/20 text-red-400 hover:bg-red-500/40 hover:text-red-300
                   flex items-center justify-center transition-all active:scale-90"
            :title="t('watchlist.remove', { sym: item.sym })"
            @click.stop="store.removeTicker(item.sym)"
          >
            <X class="w-2.5 h-2.5" />
          </button>
        </button>
      </div>

      <!-- Edit mode hint -->
      <p v-if="mode === 'edit' && store.items.length > 0" class="mt-3 text-xs text-gray-600">
        {{ t('watchlist.editHint') }}
      </p>

    </div>
  </div>
</template>
