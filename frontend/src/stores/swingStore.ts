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
  // Primary net bias (block + intraday combined) — used for CONVERGENT/DIVERGENT
  dp_bias_label: 'BULLISH' | 'BEARISH' | 'NEUTRAL' | null
  // Sub-stream biases — expose block-only vs intraday-only split
  dp_block_bias_label: 'BULLISH' | 'BEARISH' | 'NEUTRAL' | null
  dp_intraday_bias_label: 'BULLISH' | 'BEARISH' | 'NEUTRAL' | null
  // True when block and intraday streams disagree (explains Whale Pool vs Swing discrepancy)
  dp_internal_divergence: boolean | null
  dp_computed_net_cvd: number | null
  dp_intraday_cvd_institutional: number | null
  dp_block_cvd_sum: number | null
  // Net block share volume (buy_vol - sell_vol) — the Whale Pool headline metric
  dp_block_net_vol: number | null
  dp_whale_trades: number | null
  dp_total_vol: number | null
  dp_block_buy_vol: number | null
  dp_block_sell_vol: number | null
  dp_sessions_found: number | null
  sessions_found?: number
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

// ── Ticker Search AI cache (localStorage) ─────────────────────────────────────

export interface SearchAiCacheEntry {
  text: string
  generated_at: string   // ISO timestamp
  ticker: string
  scan_date: string
  /** OI file date (YYYY-MM-DD) used when this analysis was generated — equals scan_date. */
  oi_data_date?: string | null
}

const _CACHE_LS_KEY = 'flowradar_swing_search_ai'
const _CACHE_MAX_ENTRIES = 50

function _loadCache(): Record<string, SearchAiCacheEntry> {
  try {
    const raw = localStorage.getItem(_CACHE_LS_KEY)
    return raw ? JSON.parse(raw) : {}
  } catch {
    return {}
  }
}

function _persistCache(cache: Record<string, SearchAiCacheEntry>): void {
  try {
    localStorage.setItem(_CACHE_LS_KEY, JSON.stringify(cache))
  } catch { /* quota exceeded — silently ignore */ }
}

function _cacheKey(ticker: string, scanDate: string): string {
  return `${ticker}_${scanDate}`
}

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

  // ── Ticker Search state ─────────────────────────────────────────────────────
  // Declared here (before clearScan) so TypeScript can resolve forward refs
  // and correctly infer the setup store's return type.
  const searchTicker = ref('')
  const searchFilename = ref<string | null>(null)  // null = use most recent file
  const searchLoading = ref(false)
  const searchError = ref<string | null>(null)
  const searchFound = ref(false)
  const searchScanDate = ref('')
  const searchSetups = ref<SwingSetup[]>([])
  const searchDpContext = ref<DarkPoolContext | null>(null)
  const searchSpotPrice = ref<number | null>(null)
  const searchOpexContext = ref<Record<string, unknown> | null>(null)
  const searchResultTicker = ref('')  // uppercased ticker returned by the server

  // Search AI stream state
  const searchAiState = ref<StreamState>('idle')
  const searchAiText = ref('')
  const searchAiError = ref<string | null>(null)
  /** ISO timestamp when the currently-displayed AI text was generated; null = live/unsaved. */
  const searchAiCachedAt = ref<string | null>(null)
  /** OI file date (YYYY-MM-DD) that was in the cache entry; null = live/not stored. */
  const searchAiDataDate = ref<string | null>(null)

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

  /** Called before each new CSV scan — resets batch + setups + search AI, leaves drawer alone. */
  function clearScan() {
    setups.value = []
    scanSummary.value = null
    scanError.value = null
    batchState.value = 'idle'
    batchText.value = ''
    batchError.value = null
    // Also clear search AI state: new scan data makes any previously loaded
    // ticker search result stale (different date / different setups).
    searchResultTicker.value = ''
    searchFound.value = false
    searchScanDate.value = ''
    searchSetups.value = []
    searchDpContext.value = null
    searchSpotPrice.value = null
    searchOpexContext.value = null
    searchAiState.value = 'idle'
    searchAiText.value = ''
    searchAiError.value = null
    searchAiCachedAt.value = null
    searchAiDataDate.value = null
  }


  /** Resets all search + search-AI state without touching scan/batch/drawer. */
  function clearSearch() {
    searchLoading.value = false
    searchError.value = null
    searchFound.value = false
    searchScanDate.value = ''
    searchSetups.value = []
    searchDpContext.value = null
    searchSpotPrice.value = null
    searchOpexContext.value = null
    searchResultTicker.value = ''
    searchAiState.value = 'idle'
    searchAiText.value = ''
    searchAiError.value = null
    searchAiCachedAt.value = null
    searchAiDataDate.value = null
  }

  // ── Search AI cache actions ─────────────────────────────────────────────────

  /**
   * Reads a cached AI analysis from localStorage.
   * Returns null when no entry exists for this ticker+date combination.
   */
  function getFromSearchAiCache(ticker: string, scanDate: string): SearchAiCacheEntry | null {
    const cache = _loadCache()
    return cache[_cacheKey(ticker, scanDate)] ?? null
  }

  /**
   * Persists an AI analysis to localStorage, keyed by ticker+scan_date.
   * Automatically trims the cache to _CACHE_MAX_ENTRIES (keeps most recent).
   */
  function saveToSearchAiCache(ticker: string, scanDate: string, text: string): void {
    const cache = _loadCache()
    const key = _cacheKey(ticker, scanDate)
    cache[key] = {
      text,
      generated_at: new Date().toISOString(),
      ticker,
      scan_date: scanDate,
      oi_data_date: scanDate,
    }

    // Trim oldest entries when over the limit
    const entries = Object.entries(cache)
    if (entries.length > _CACHE_MAX_ENTRIES) {
      entries.sort((a, b) =>
        new Date(b[1].generated_at).getTime() - new Date(a[1].generated_at).getTime()
      )
      _persistCache(Object.fromEntries(entries.slice(0, _CACHE_MAX_ENTRIES)))
    } else {
      _persistCache(cache)
    }
  }

  /**
   * Removes a single cache entry so the user can regenerate the analysis.
   */
  function deleteFromSearchAiCache(ticker: string, scanDate: string): void {
    const cache = _loadCache()
    delete cache[_cacheKey(ticker, scanDate)]
    _persistCache(cache)
  }

  return {
    // files
    availableFiles, filesLoading, fetchFiles,
    // scan
    scanning, scanError, scanSummary, setups,
    // batch
    batchState, batchText, batchError,
    // ticker (drawer deep-dive)
    drawerOpen, activeSetup, tickerState, tickerText, tickerError,
    // ticker search
    searchTicker, searchFilename, searchLoading, searchError,
    searchFound, searchScanDate, searchSetups, searchDpContext,
    searchSpotPrice, searchOpexContext, searchResultTicker,
    searchAiState, searchAiText, searchAiError, searchAiCachedAt, searchAiDataDate,
    // cache
    getFromSearchAiCache, saveToSearchAiCache, deleteFromSearchAiCache,
    // shared
    aiLocale,
    // actions
    openDrawer, closeDrawer, clearScan, clearSearch,
  }
})
