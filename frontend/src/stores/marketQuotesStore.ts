/**
 * marketQuotesStore.ts — Pinia store for real-time market index quotes.
 *
 * Polls /api/market-quotes every 60 seconds (matches backend cache TTL).
 * Polling auto-starts on first store use — no component lifecycle dependency.
 * Backend in-memory cache ensures Yahoo Finance is called at most once per minute.
 */

import { defineStore } from 'pinia'
import { ref } from 'vue'

export interface QuoteItem {
  sym: string
  label: string
  price: number | null
  change_pct: number | null
  prev_close: number | null
}

// Match backend CACHE_TTL — no point polling faster than cache refreshes
const POLL_INTERVAL_MS = 60_000

export const useMarketQuotesStore = defineStore('marketQuotes', () => {
  const quotes = ref<QuoteItem[]>([])
  const lastUpdated = ref<Date | null>(null)
  const error = ref<string | null>(null)
  let _intervalId: ReturnType<typeof setInterval> | null = null

  async function fetchQuotes(): Promise<void> {
    try {
      const res = await fetch('/api/market-quotes')
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      quotes.value = await res.json()
      lastUpdated.value = new Date()
      error.value = null
    } catch (e) {
      error.value = String(e)
      // Keep stale data — do not clear quotes on transient error
    }
  }

  function startPolling(): void {
    if (_intervalId !== null) return // guard: already running
    fetchQuotes()                    // immediate first fetch
    _intervalId = setInterval(fetchQuotes, POLL_INTERVAL_MS)
  }

  function stopPolling(): void {
    if (_intervalId !== null) {
      clearInterval(_intervalId)
      _intervalId = null
    }
  }

  // Auto-start on first store instantiation — works regardless of component lifecycle
  startPolling()

  return { quotes, lastUpdated, error, startPolling, stopPolling }
})
