/**
 * dataReadinessStore.ts — Pinia store for NYSE-calendar-aware data readiness.
 *
 * Fetches GET /api/readiness and exposes the result to all views.
 * Called on:
 *   - App mount (when authenticated)    → App.vue onMounted
 *   - After every CSV upload            → MainView / BetaView / SwingView .finally
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

export interface ComponentStatus {
  ok: boolean
  latest: string | null
}

export interface ReadinessResult {
  ready: boolean
  last_expected_session: string | null
  components: {
    dp_feed: ComponentStatus
    oi_feed: ComponentStatus
    whale_lake: ComponentStatus
  }
}

export const useDataReadinessStore = defineStore('dataReadiness', () => {
  // ── State ──────────────────────────────────────────────────────────────────
  const readiness = ref<ReadinessResult | null>(null)
  const loading = ref(false)
  const lastChecked = ref<Date | null>(null)

  // ── Computed ───────────────────────────────────────────────────────────────

  /** null = not yet loaded; true/false = API result */
  const isReady = computed((): boolean | null => {
    if (readiness.value === null) return null
    return readiness.value.ready
  })

  const lastExpectedSession = computed(
    (): string | null => readiness.value?.last_expected_session ?? null,
  )

  // ── Actions ────────────────────────────────────────────────────────────────

  /**
   * Fetches the readiness status from the backend.
   * Silent fail — never blocks the UI if the API is unreachable.
   */
  async function fetchReadiness(): Promise<void> {
    loading.value = true
    try {
      const res = await fetch('/api/readiness')
      if (!res.ok) return
      readiness.value = (await res.json()) as ReadinessResult
      lastChecked.value = new Date()
    } catch {
      // Silent fail — readiness is informational, not blocking
    } finally {
      loading.value = false
    }
  }

  return {
    readiness,
    loading,
    lastChecked,
    isReady,
    lastExpectedSession,
    fetchReadiness,
  }
})
