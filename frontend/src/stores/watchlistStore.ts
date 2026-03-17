import { defineStore } from 'pinia'
import { ref, watch } from 'vue'
import { findTickerMeta, type TickerMeta } from '../data/tickers'

export interface WatchlistItem extends TickerMeta {
  addedAt: number
}

const STORAGE_KEY = 'finra_watchlist'
const MAX_ITEMS = 20
const TICKER_REGEX = /^[A-Z]{1,8}$/


function resolveTickerMeta(sym: string): WatchlistItem {
  const known = findTickerMeta(sym)
  if (known) return { ...known, addedAt: Date.now() }
  return { sym, name: sym, sector: 'Custom', emoji: '⭐', addedAt: Date.now() }
}

function loadFromStorage(): WatchlistItem[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed
      .filter(
        (item): item is WatchlistItem =>
          typeof item.sym === 'string' &&
          typeof item.sector === 'string' &&
          typeof item.emoji === 'string' &&
          typeof item.addedAt === 'number' &&
          TICKER_REGEX.test(item.sym),
      )
      .map(item => ({
        ...item,
        // Backfill name for items saved before this field was introduced
        name: (typeof item.name === 'string' && item.name)
          ? item.name
          : (findTickerMeta(item.sym)?.name ?? item.sym),
      }))
  } catch {
    return []
  }
}

export const useWatchlistStore = defineStore('watchlist', () => {
  const items = ref<WatchlistItem[]>(loadFromStorage())

  // Persist to localStorage on every change
  watch(items, (val) => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(val))
    } catch {
      // Storage quota exceeded — fail silently
    }
  }, { deep: true })

  /**
   * Adds a ticker to the watchlist.
   * @returns 'ok' | 'duplicate' | 'invalid' | 'max_reached'
   */
  function addTicker(sym: string): 'ok' | 'duplicate' | 'invalid' | 'max_reached' {
    const normalized = sym.trim().toUpperCase()
    if (!TICKER_REGEX.test(normalized)) return 'invalid'
    if (items.value.length >= MAX_ITEMS) return 'max_reached'
    if (items.value.some(i => i.sym === normalized)) return 'duplicate'
    items.value.push(resolveTickerMeta(normalized))
    return 'ok'
  }

  function removeTicker(sym: string): void {
    items.value = items.value.filter(i => i.sym !== sym)
  }

  function hasTicker(sym: string): boolean {
    return items.value.some(i => i.sym === sym)
  }

  const isFull = () => items.value.length >= MAX_ITEMS

  return { items, addTicker, removeTicker, hasTicker, isFull, MAX_ITEMS }
})

