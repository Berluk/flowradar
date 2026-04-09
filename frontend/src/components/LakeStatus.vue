<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { Database } from 'lucide-vue-next'
import OdometerNumber from './OdometerNumber.vue'

const { t } = useI18n()

defineProps<{
  mainSessions: number
}>()
</script>

<template>
  <div class="panel panel-holo p-4 flex items-center gap-3">
    <div class="w-10 h-10 rounded-lg bg-accent-cyan/10 flex items-center justify-center shrink-0">
      <Database class="w-5 h-5 text-accent-cyan" />
    </div>
    <div>
      <p class="text-xs text-gray-500 uppercase tracking-wider">{{ t('lakeStatus.mainLake') }}</p>
      <p class="text-xl text-white">
        <OdometerNumber :value="mainSessions" />
      </p>
      <p class="text-xs text-gray-600">{{ t('lakeStatus.rowsDesc') }} <span class="font-mono">whale_pool_lake.parquet</span></p>
    </div>
  </div>
</template>
