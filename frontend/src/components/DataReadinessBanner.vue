<script setup lang="ts">
/**
 * DataReadinessBanner.vue — NYSE-calendar-aware data freshness indicator.
 *
 * States:
 *   loading   — thin pulsing bar while API is fetched (app startup / post-upload)
 *   ready     — slim green bar: "✅ Data current · session YYYY-MM-DD"
 *   not_ready — prominent amber block with per-component breakdown and action hints
 *
 * Displayed in App.vue between the DataTicker and <router-view />.
 * Always re-fetches after every CSV upload via dataReadinessStore.fetchReadiness().
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { CheckCircle2, AlertTriangle, RefreshCw, Database, FileText } from 'lucide-vue-next'
import { useDataReadinessStore } from '../stores/dataReadinessStore'

const { t } = useI18n()
const store = useDataReadinessStore()

/** HH:MM:SS of the last successful readiness check, or null. */
const lastCheckedTime = computed((): string | null => {
  if (!store.lastChecked) return null
  return store.lastChecked.toLocaleTimeString()
})

// Derived state
const state = computed((): 'loading' | 'ready' | 'not_ready' => {
  if (store.loading && store.readiness === null) return 'loading'
  if (store.isReady === true) return 'ready'
  if (store.isReady === false) return 'not_ready'
  return 'loading'
})

// Component breakdown helpers
interface Component {
  key: 'dp_feed' | 'oi_feed' | 'whale_lake'
  labelKey: string
  icon: typeof Database
}

const COMPONENTS: Component[] = [
  { key: 'dp_feed',    labelKey: 'readiness.dpFeed',    icon: FileText },
  { key: 'oi_feed',    labelKey: 'readiness.oiFeed',    icon: FileText },
  { key: 'whale_lake', labelKey: 'readiness.whaleLake', icon: Database },
]

function componentStatus(key: Component['key']) {
  return store.readiness?.components[key] ?? null
}
</script>

<template>
  <!-- ── Loading ─────────────────────────────────────────────────── -->
  <div
    v-if="state === 'loading'"
    class="w-full h-0.5 bg-surface-700 overflow-hidden"
  >
    <div class="h-full bg-accent-cyan/40 animate-pulse w-full" />
  </div>

  <!-- ── Ready ───────────────────────────────────────────────────── -->
  <div
    v-else-if="state === 'ready'"
    class="border-b border-emerald-500/20 bg-emerald-950/30"
  >
    <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
      <div class="flex items-center justify-between h-8">
        <div class="flex items-center gap-2 text-xs text-emerald-400">
          <CheckCircle2 class="w-3.5 h-3.5 shrink-0" />
          <span class="font-medium">{{ t('readiness.ready') }}</span>
          <span class="text-emerald-600">·</span>
          <span class="font-mono text-emerald-500">
            {{ t('readiness.session') }} {{ store.lastExpectedSession }}
          </span>
        </div>
        <button
          class="flex items-center gap-1 text-xs text-emerald-700 hover:text-emerald-500 transition-colors"
          :disabled="store.loading"
          @click="store.fetchReadiness()"
        >
          <RefreshCw class="w-3 h-3" :class="store.loading ? 'animate-spin' : ''" />
        </button>
      </div>
    </div>
  </div>

  <!-- ── Not Ready ───────────────────────────────────────────────── -->
  <div
    v-else-if="state === 'not_ready'"
    class="border-b border-amber-500/30 bg-amber-950/40"
  >
    <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-3">
      <div class="flex flex-col sm:flex-row sm:items-center gap-3">

        <!-- Left: icon + title -->
        <div class="flex items-start gap-2.5 flex-1">
          <AlertTriangle class="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
          <div class="space-y-2 min-w-0">
            <div>
              <span class="text-sm font-semibold text-amber-300">
                {{ t('readiness.notReady') }}
              </span>
              <span class="text-xs text-amber-500 ml-2">
                {{ t('readiness.expectedSession') }}
                <span class="font-mono font-medium text-amber-400">
                  {{ store.lastExpectedSession ?? '—' }}
                </span>
              </span>
            </div>

            <!-- Component breakdown -->
            <div class="flex flex-wrap gap-x-4 gap-y-1">
              <div
                v-for="comp in COMPONENTS"
                :key="comp.key"
                class="flex items-center gap-1.5 text-xs"
              >
                <component
                  :is="comp.icon"
                  class="w-3 h-3 shrink-0"
                  :class="componentStatus(comp.key)?.ok ? 'text-emerald-500' : 'text-red-400'"
                />
                <span :class="componentStatus(comp.key)?.ok ? 'text-emerald-400' : 'text-red-300'">
                  {{ t(comp.labelKey) }}
                </span>
                <span
                  class="font-mono"
                  :class="componentStatus(comp.key)?.ok ? 'text-emerald-600' : 'text-red-500'"
                >
                  {{ componentStatus(comp.key)?.ok
                    ? '✓ ' + componentStatus(comp.key)?.latest
                    : '✗ ' + (componentStatus(comp.key)?.latest ?? t('readiness.noData'))
                  }}
                </span>
              </div>
            </div>

            <!-- Action hint -->
            <p class="text-xs text-amber-600">
              {{ t('readiness.uploadHint') }}
            </p>
          </div>
        </div>

        <!-- Right: refresh button -->
        <div class="flex flex-col items-end gap-1 shrink-0">
          <button
            class="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-amber-500/40
                   bg-amber-500/15 text-amber-300 hover:bg-amber-500/30 hover:text-amber-100
                   text-xs font-medium transition-all cursor-pointer active:scale-95"
            @click="store.fetchReadiness()"
          >
            <RefreshCw class="w-3.5 h-3.5" :class="store.loading ? 'animate-spin' : ''" />
            {{ t('readiness.checkAgain') }}
          </button>
          <span v-if="lastCheckedTime" class="text-[10px] text-amber-600 font-mono">
            {{ t('readiness.checkedAt') }} {{ lastCheckedTime }}
          </span>
        </div>

      </div>
    </div>
  </div>
</template>
