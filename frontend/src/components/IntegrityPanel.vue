<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ShieldCheck, ShieldAlert, Loader2, ChevronDown, ChevronUp } from 'lucide-vue-next'

const { t } = useI18n()

const props = defineProps<{
  passed: boolean | null
  messages: string[]
  mode: 'main' | 'legacy'
}>()

const expanded = ref(false)

// Auto-expand on failure so errors are immediately visible
watch(() => props.passed, (val) => {
  if (val === false) expanded.value = true
})

const borderClass = computed(() =>
  props.passed === null
    ? 'border-gray-700/50'
    : props.passed
      ? 'border-emerald-500/40'
      : 'border-red-500/40'
)
const bgClass = computed(() =>
  props.passed === null
    ? 'bg-surface-800/60'
    : props.passed
      ? 'bg-emerald-900/20'
      : 'bg-red-900/20'
)

// Hide the "Running post-ingest integrity checks…" kickoff line — not useful to display
const displayMessages = computed(() =>
  props.messages.filter(m => !m.includes('Running post-ingest'))
)

function lineColor(line: string): string {
  if (line.includes('✅')) return 'text-emerald-400'
  if (line.includes('❌') || line.includes('FAILED') || line.includes('ERROR')) return 'text-red-400'
  if (line.includes('⚠️')) return 'text-amber-400'
  if (line.includes('•')) return 'text-gray-400'
  return 'text-gray-500'
}

function toggleExpanded() {
  if (displayMessages.value.length > 0) expanded.value = !expanded.value
}
</script>

<template>
  <div
    class="rounded-xl border transition-all duration-300 overflow-hidden"
    :class="[borderClass, bgClass]"
  >
    <!-- Header — click entire row to expand/collapse -->
    <div
      class="flex items-center justify-between px-4 py-3 select-none"
      :class="displayMessages.length > 0 ? 'cursor-pointer' : 'cursor-default'"
      @click="toggleExpanded"
    >
      <div class="flex items-center gap-2.5">
        <Loader2 v-if="passed === null" class="w-4 h-4 text-gray-400 animate-spin" />
        <ShieldCheck v-else-if="passed" class="w-4 h-4 text-emerald-400" />
        <ShieldAlert v-else class="w-4 h-4 text-red-400" />

        <span
          class="text-sm font-semibold"
          :class="passed === null ? 'text-gray-400' : passed ? 'text-emerald-300' : 'text-red-300'"
        >
          {{ passed === null ? t('integrity.running') : passed ? t('integrity.passed') : t('integrity.failed') }}
        </span>

        <span
          v-if="passed !== null && displayMessages.length > 0"
          class="text-xs px-2 py-0.5 rounded-full font-mono"
          :class="passed ? 'bg-emerald-500/10 text-emerald-400' : 'bg-red-500/10 text-red-400'"
        >
          {{ displayMessages.length }} {{ t('integrity.checks') }}
        </span>
      </div>

      <span v-if="displayMessages.length > 0" class="text-gray-500">
        <ChevronUp v-if="expanded" class="w-4 h-4" />
        <ChevronDown v-else class="w-4 h-4" />
      </span>
    </div>

    <!-- Expandable detail log -->
    <Transition
      enter-active-class="transition-all duration-200 ease-out"
      enter-from-class="opacity-0 max-h-0"
      enter-to-class="opacity-100 max-h-96"
      leave-active-class="transition-all duration-150 ease-in"
      leave-from-class="opacity-100 max-h-96"
      leave-to-class="opacity-0 max-h-0"
    >
      <div v-if="expanded && displayMessages.length > 0" class="border-t border-gray-700/40">
        <div class="px-4 py-3 space-y-1 max-h-64 overflow-y-auto font-mono text-xs">
          <div
            v-for="(msg, i) in displayMessages"
            :key="i"
            class="leading-5"
            :class="lineColor(msg)"
          >
            {{ msg || '\u00a0' }}
          </div>
        </div>
      </div>
    </Transition>

    <!-- Last live message while still running -->
    <div v-if="passed === null && messages.length > 0" class="px-4 pb-3">
      <p class="text-xs text-gray-500 font-mono">{{ messages[messages.length - 1] }}</p>
    </div>
  </div>
</template>
