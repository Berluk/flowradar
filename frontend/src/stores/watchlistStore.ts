import { defineStore } from 'pinia'
import { ref } from 'vue'
import { findTickerMeta, type TickerMeta } from '../data/tickers'
import { useAuthStore } from './authStore'

export interface WatchlistItem extends TickerMeta {
  addedAt: number
}

const STORAGE_KEY = 'finra_watchlist'
const MAX_ITEMS = 20
const TICKER_REGEX = /^[A-Z]{1,8}$/

// ── Helpers ───────────────────────────────────────────────────────────────────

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
        name: (typeof item.name === 'string' && item.name)
          ? item.name
          : (findTickerMeta(item.sym)?.name ?? item.sym),
      }))
  } catch {
    return []
  }
}

function persistToStorage(items: WatchlistItem[]): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(items))
  } catch {
    // Storage quota exceeded — fail silently
  }
}

// ── API helpers ───────────────────────────────────────────────────────────────

function authHeaders(token: string): Record<string, string> {
  return { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }
}

// ── Store ─────────────────────────────────────────────────────────────────────

export const useWatchlistStore = defineStore('watchlist', () => {
  const items = ref<WatchlistItem[]>(loadFromStorage())

  // ── Fetch from DB (called after login / on app mount when authenticated) ───

  async function fetchWatchlist(): Promise<void> {
    const auth = useAuthStore()
    if (!auth.accessToken) return
    try {
      const res = await fetch('/api/watchlist/', { headers: authHeaders(auth.accessToken) })
      if (!res.ok) return
      const data: Array<{ sym: string; name: string; sector: string; emoji: string; added_at: string }> = await res.json()
      items.value = data.map(d => ({
        sym: d.sym,
        name: d.name,
        sector: d.sector,
        emoji: d.emoji,
        addedAt: new Date(d.added_at).getTime(),
      }))
      persistToStorage(items.value)
    } catch {
      // Network error — keep existing items (localStorage already loaded)
    }
  }

  // ── Add ───────────────────────────────────────────────────────────────────

  async function addTicker(sym: string): Promise<'ok' | 'duplicate' | 'invalid' | 'max_reached'> {
    const normalized = sym.trim().toUpperCase()
    if (!TICKER_REGEX.test(normalized)) return 'invalid'
    if (items.value.length >= MAX_ITEMS) return 'max_reached'
    if (items.value.some(i => i.sym === normalized)) return 'duplicate'

    const meta = resolveTickerMeta(normalized)
    // Optimistic update
    items.value.push(meta)
    persistToStorage(items.value)

    const auth = useAuthStore()
    if (auth.accessToken) {
      try {
        await fetch('/api/watchlist/', {
          method: 'POST',
          headers: authHeaders(auth.accessToken),
          body: JSON.stringify({ sym: meta.sym, name: meta.name, sector: meta.sector, emoji: meta.emoji }),
        })
      } catch {
        // Network error — item already saved to localStorage, DB will sync on next login
      }
    }

    return 'ok'
  }

  // ── Remove ────────────────────────────────────────────────────────────────

  async function removeTicker(sym: string): Promise<void> {
    // Optimistic update
    items.value = items.value.filter(i => i.sym !== sym)
    persistToStorage(items.value)

    const auth = useAuthStore()
    if (auth.accessToken) {
      try {
        await fetch(`/api/watchlist/${sym}/`, {
          method: 'DELETE',
          headers: authHeaders(auth.accessToken),
        })
      } catch {
        // Network error — item already removed from localStorage
      }
    }
  }

  function hasTicker(sym: string): boolean {
    return items.value.some(i => i.sym === sym)
  }

  const isFull = () => items.value.length >= MAX_ITEMS

  return { items, fetchWatchlist, addTicker, removeTicker, hasTicker, isFull, MAX_ITEMS }
})
