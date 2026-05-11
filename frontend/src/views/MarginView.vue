<script setup lang="ts">
import { onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { ShieldAlert } from 'lucide-vue-next'
import { useMarginStore } from '../stores/marginStore'
import AccountPanel from '../components/margin/AccountPanel.vue'
import PositionForm from '../components/margin/PositionForm.vue'
import PositionList from '../components/margin/PositionList.vue'
import SimulationPanel from '../components/margin/SimulationPanel.vue'
import StressTestControls from '../components/margin/StressTestControls.vue'
import StressTestResults from '../components/margin/StressTestResults.vue'

const { t } = useI18n()
const store = useMarginStore()

onMounted(async () => {
  await store.fetchAccount()
  await store.fetchPositions()
})
</script>

<template>
  <div class="space-y-6">
    <!-- Header -->
    <div class="flex items-start gap-3">
      <div class="w-9 h-9 rounded-lg bg-red-400/10 flex items-center justify-center shrink-0 mt-0.5">
        <ShieldAlert class="w-5 h-5 text-red-400" />
      </div>
      <div>
        <h1 class="text-lg font-bold text-white">{{ t('margin.title') }}</h1>
        <p class="text-xs text-zinc-500 mt-0.5">{{ t('margin.subtitle') }}</p>
      </div>
    </div>

    <!-- Two-column grid -->
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
      <!-- Left column -->
      <div class="space-y-4">
        <AccountPanel />
        <PositionForm />
        <PositionList />
      </div>

      <!-- Right column -->
      <div class="space-y-4">
        <SimulationPanel />
        <StressTestControls />
        <StressTestResults />
      </div>
    </div>
  </div>
</template>
