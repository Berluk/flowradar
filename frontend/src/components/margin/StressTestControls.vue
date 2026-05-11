<script setup lang="ts">
import { ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { Play } from 'lucide-vue-next'
import { useMarginStore } from '../../stores/marginStore'

const { t } = useI18n()
const store = useMarginStore()

// Max shock slider: -5 to -70 (in steps of 1)
const maxShock = ref(50)

const scenarioSteps = computed<number[]>(() => {
  const steps: number[] = []
  for (let s = 5; s <= maxShock.value; s += 5) {
    steps.push(-s)
  }
  return steps
})

async function run() {
  await store.runStressTest(scenarioSteps.value)
}
</script>

<template>
  <div class="panel space-y-4">
    <h3 class="text-sm font-semibold text-zinc-300">{{ t('margin.stressTest.title') }}</h3>

    <div class="space-y-2">
      <div class="flex justify-between text-xs text-zinc-400">
        <span>{{ t('margin.stressTest.priceShock') }}</span>
        <span class="text-amber-400 font-semibold">−{{ maxShock }}%</span>
      </div>
      <input
        v-model.number="maxShock"
        type="range"
        min="5"
        max="70"
        step="1"
        class="w-full accent-amber-400"
      />
      <div class="flex justify-between text-xs text-zinc-600">
        <span>−5%</span>
        <span>−70%</span>
      </div>
    </div>

    <p class="text-xs text-zinc-500">
      Scenarios: {{ scenarioSteps.map(s => s + '%').join(', ') }}
    </p>

    <button
      class="btn-primary flex items-center gap-2 text-sm w-full justify-center"
      :disabled="store.loading.stressTest"
      @click="run"
    >
      <Play class="w-4 h-4" />
      {{ store.loading.stressTest ? t('margin.stressTest.running') : t('margin.stressTest.run') }}
    </button>

    <p v-if="store.error" class="text-xs text-red-400">{{ store.error }}</p>
  </div>
</template>
