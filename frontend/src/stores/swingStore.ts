/**
 * swingStore.ts — Pinia store for the OI Swing Trading view.
 *
 * Keeps full isolation from analysisStore — no shared state.
 * Two independent SSE streams (batch + ticker) each carry their own
 * AbortController reference so the view can cancel them at any point.
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'

// ── Domain types ──────────────────────────────────────────────────────────────

export interface AvailableFile {
  filename: string
  date: string
  size_kb: number
}

export interface DarkPoolContext {
  confluence_status: 'CONVERGENT' | 'DIVERGENT' | 'NO_DATA' | 'NEUTRAL_DP'
  dp_bias_label: 'BULLISH' | 'BEARISH' | 'NEUTRAL' | null
  dp_computed_net_cvd: number | null
  dp_whale_trades: number | null
  dp_total_vol: number | null
  dp_block_buy_vol: number | null
  dp_block_sell_vol: number | null
  dp_sessions_found: number | null
  status?: string
}

export interface SwingSetup {
  underlying_symbol: string
  option_type: 'CALL' | 'PUT'
  strike: number
  dte: number
  scan_date: string
  oi_diff_plain: number
  curr_oi: number
  last_oi: number
  oi_change: number
  spike_tier: string
  directional_bias: 'BULLISH' | 'BEARISH' | 'NEUTRAL'
  avg_fill_price: number
  prev_total_premium: number
  near_earnings: boolean
  is_etf: boolean
  ask_ratio: number
  dark_pool_context: DarkPoolContext
}

export interface ScanSummary {
  scan_date: string
  total_qualified: number
  bullish_count: number
  bearish_count: number
  convergent_count: number
  divergent_count: number
  new_position_count?: number
}

export type StreamState = 'idle' | 'loading' | 'streaming' | 'done' | 'error'

// ── Store ─────────────────────────────────────────────────────────────────────

export const useSwingStore = defineStore('swing', () => {
  // ── Available files on disk ─────────────────────────────────────────────────
  const availableFiles = ref<AvailableFile[]>([])
  const filesLoading = ref(false)

  async function fetchFiles() {
    filesLoading.value = true
    try {
      const res = await fetch('/api/v1/swing/files')
      availableFiles.value = res.ok ? await res.json() : []
    } catch {
      availableFiles.value = []
    } finally {
      filesLoading.value = false
    }
  }

  // ── Scan state ──────────────────────────────────────────────────────────────
  const scanning = ref(false)
  const scanError = ref<string | null>(null)
  const scanSummary = ref<ScanSummary | null>(null)
  const setups = ref<SwingSetup[]>([])

  // ── Batch AI state ──────────────────────────────────────────────────────────
  const batchState = ref<StreamState>('idle')
  const batchText = ref('')
  const batchError = ref<string | null>(null)

  // ── Drawer / ticker deep-dive ───────────────────────────────────────────────
  const drawerOpen = ref(false)
  const activeSetup = ref<SwingSetup | null>(null)
  const tickerState = ref<StreamState>('idle')
  const tickerText = ref('')
  const tickerError = ref<string | null>(null)

  // ── Shared locale toggle ────────────────────────────────────────────────────
  const aiLocale = ref<'en' | 'pl'>('en')

  // ── Actions ─────────────────────────────────────────────────────────────────

  function openDrawer(setup: SwingSetup) {
    // Opening a DIFFERENT setup resets the ticker stream state
    if (activeSetup.value?.underlying_symbol !== setup.underlying_symbol ||
        activeSetup.value?.strike !== setup.strike ||
        activeSetup.value?.option_type !== setup.option_type) {
      tickerState.value = 'idle'
      tickerText.value = ''
      tickerError.value = null
    }
    activeSetup.value = setup
    drawerOpen.value = true
  }

  function closeDrawer() {
    drawerOpen.value = false
    // Delay clearing activeSetup to allow slide-out transition to complete
    setTimeout(() => {
      if (!drawerOpen.value) {
        activeSetup.value = null
        tickerState.value = 'idle'
        tickerText.value = ''
        tickerError.value = null
      }
    }, 300)
  }

  /** Called before each new CSV scan — resets batch + setups, leaves drawer alone. */
  function clearScan() {
    setups.value = []
    scanSummary.value = null
    scanError.value = null
    batchState.value = 'idle'
    batchText.value = ''
    batchError.value = null
  }

  return {
    // files
    availableFiles, filesLoading, fetchFiles,
    // scan
    scanning, scanError, scanSummary, setups,
    // batch
    batchState, batchText, batchError,
    // ticker
    drawerOpen, activeSetup, tickerState, tickerText, tickerError,
    // shared
    aiLocale,
    // actions
    openDrawer, closeDrawer, clearScan,
  }
})

