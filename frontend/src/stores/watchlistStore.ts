import { defineStore } from 'pinia'
import { ref, watch } from 'vue'

export interface WatchlistItem {
  sym: string
  sector: string
  emoji: string
  addedAt: number
}

const STORAGE_KEY = 'finra_watchlist'
const MAX_ITEMS = 20
const TICKER_REGEX = /^[A-Z]{1,8}$/

// Popular tickers catalogue — shared source of truth
export const POPULAR_TICKERS: WatchlistItem[] = [
  { sym: 'NVDA',  sector: 'Semi',      emoji: '🟢', addedAt: 0 },
  { sym: 'AAPL',  sector: 'Tech',      emoji: '🍎', addedAt: 0 },
  { sym: 'MSFT',  sector: 'Tech',      emoji: '💙', addedAt: 0 },
  { sym: 'TSLA',  sector: 'EV',        emoji: '⚡', addedAt: 0 },
  { sym: 'SPY',   sector: 'ETF',       emoji: '📈', addedAt: 0 },
  { sym: 'QQQ',   sector: 'ETF',       emoji: '📊', addedAt: 0 },
  { sym: 'META',  sector: 'Social',    emoji: '👁', addedAt: 0 },
  { sym: 'AMZN',  sector: 'Consumer',  emoji: '📦', addedAt: 0 },
  { sym: 'GOOGL', sector: 'Tech',      emoji: '🔍', addedAt: 0 },
  { sym: 'AMD',   sector: 'Semi',      emoji: '🔴', addedAt: 0 },
  { sym: 'PLTR',  sector: 'AI/Data',   emoji: '🛡', addedAt: 0 },
  { sym: 'COIN',  sector: 'Crypto',    emoji: '🪙', addedAt: 0 },
  { sym: 'SMCI',  sector: 'Semi',      emoji: '🖥', addedAt: 0 },
  { sym: 'MSTR',  sector: 'Crypto',    emoji: '₿', addedAt: 0 },
  { sym: 'NOW',   sector: 'SaaS',      emoji: '☁️', addedAt: 0 },
  { sym: 'GS',    sector: 'Finance',   emoji: '🏦', addedAt: 0 },
]

function resolveTickerMeta(sym: string): WatchlistItem {
  const known = POPULAR_TICKERS.find(t => t.sym === sym)
  if (known) return { ...known, addedAt: Date.now() }
  return { sym, sector: 'Custom', emoji: '⭐', addedAt: Date.now() }
}

function loadFromStorage(): WatchlistItem[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.filter(
      (item): item is WatchlistItem =>
        typeof item.sym === 'string' &&
        typeof item.sector === 'string' &&
        typeof item.emoji === 'string' &&
        typeof item.addedAt === 'number' &&
        TICKER_REGEX.test(item.sym)
    )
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

