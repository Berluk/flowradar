/**
 * marginStore.ts — Pinia store for the Margin Risk Calculator.
 *
 * Manages:
 *   - Margin account state (ELV, cash, name) — persisted in PostgreSQL
 *   - Stock/LEAPS positions (CRUD via /api/margin/positions/)
 *   - Stress test results — computed on-the-fly, never persisted
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import { useAuthStore } from './authStore'

// ── Types ─────────────────────────────────────────────────────────────────────

export interface MarginPosition {
    id: number
    ticker: string
    position_type: 'STOCK' | 'LEAPS'
    quantity: string
    current_price: string
    mm_rate: string
    currency: string
    fx_rate: string
    notes: string
}

export interface MarginPositionInput {
    ticker: string
    position_type: 'STOCK' | 'LEAPS'
    quantity: string
    current_price: string
    mm_rate?: string
    currency?: string
    fx_rate?: string
    notes?: string
}

export interface MarginAccount {
    id: number
    name: string
    elv: string
    cash: string
    positions: MarginPosition[]
    created_at: string
    updated_at: string
}

export interface ScenarioRow {
    shock_pct: number
    new_elv: number
    new_mm: number
    new_exliq: number
    exliq_change: number
}

export interface CriticalPosition {
    ticker: string
    quantity: number
    current_price: number
    critical_price: number
    shock_pct: number
}

export interface PortfolioSummary {
    total_stock_value: number
    total_leaps_value: number
    total_mm: number
    current_exliq: number
    risk_level: 'SAFE' | 'WARNING' | 'DANGER'
}

export interface StressTestResult {
    summary: PortfolioSummary
    critical_shock_pct: number | null
    critical_price_per_position: CriticalPosition[]
    scenarios: ScenarioRow[]
    risk_level: 'SAFE' | 'WARNING' | 'DANGER'
}

export interface SimulatedPosition extends MarginPositionInput {
    sim_id: number  // local-only identifier, never sent to backend
}

// ── Store ─────────────────────────────────────────────────────────────────────

export const useMarginStore = defineStore('margin', () => {
    // ── State ──────────────────────────────────────────────────────────────────
    const account = ref<MarginAccount | null>(null)
    const positions = ref<MarginPosition[]>([])
    const simulatedPositions = ref<SimulatedPosition[]>([])
    let _nextSimId = 1
    const stressResult = ref<StressTestResult | null>(null)
    const loading = ref({ account: false, positions: false, stressTest: false })
    const error = ref<string | null>(null)

    // ── Auth fetch helper (JWT + auto-refresh on 401) ─────────────────────────

    async function _authFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
        const authStore = useAuthStore()
        const headers = new Headers(init.headers)

        if (authStore.accessToken) {
            headers.set('Authorization', `Bearer ${authStore.accessToken}`)
        }

        let res = await fetch(input, { ...init, headers })

        if (res.status === 401) {
            const refreshed = await authStore.refreshAccessToken()
            if (refreshed && authStore.accessToken) {
                headers.set('Authorization', `Bearer ${authStore.accessToken}`)
                res = await fetch(input, { ...init, headers })
            }
        }

        return res
    }

    // ── Account actions ────────────────────────────────────────────────────────

    async function fetchAccount(): Promise<void> {
        loading.value.account = true
        error.value = null
        try {
            const res = await _authFetch('/api/margin/account/')
            if (!res.ok) throw new Error(`HTTP ${res.status}`)
            account.value = await res.json()
            // Sync positions from nested account response
            positions.value = account.value?.positions ?? []
        } catch (err) {
            error.value = err instanceof Error ? err.message : 'Failed to load account'
        } finally {
            loading.value.account = false
        }
    }

    async function updateAccount(data: Partial<Pick<MarginAccount, 'name' | 'elv' | 'cash'>>): Promise<boolean> {
        try {
            const res = await _authFetch('/api/margin/account/', {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(data),
            })
            if (!res.ok) return false
            const updated: MarginAccount = await res.json()
            // Update only account-level fields — positions are managed by their own endpoints
            account.value = { ...updated, positions: positions.value }
            return true
        } catch {
            return false
        }
    }

    // ── Position actions ───────────────────────────────────────────────────────

    async function fetchPositions(): Promise<void> {
        loading.value.positions = true
        error.value = null
        try {
            const res = await _authFetch('/api/margin/positions/')
            if (!res.ok) throw new Error(`HTTP ${res.status}`)
            positions.value = await res.json()
        } catch (err) {
            error.value = err instanceof Error ? err.message : 'Failed to load positions'
        } finally {
            loading.value.positions = false
        }
    }

    async function addPosition(data: MarginPositionInput): Promise<boolean> {
        try {
            const res = await _authFetch('/api/margin/positions/', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(data),
            })
            if (!res.ok) return false
            const created: MarginPosition = await res.json()
            positions.value = [...positions.value, created].sort((a, b) =>
                a.ticker.localeCompare(b.ticker),
            )
            return true
        } catch {
            return false
        }
    }

    async function updatePosition(id: number, data: Partial<MarginPositionInput>): Promise<boolean> {
        try {
            const res = await _authFetch(`/api/margin/positions/${id}/`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(data),
            })
            if (!res.ok) return false
            const updated: MarginPosition = await res.json()
            positions.value = positions.value.map((p) => (p.id === id ? updated : p))
            return true
        } catch {
            return false
        }
    }

    async function removePosition(id: number): Promise<boolean> {
        try {
            const res = await _authFetch(`/api/margin/positions/${id}/`, { method: 'DELETE' })
            if (!res.ok && res.status !== 204) return false
            positions.value = positions.value.filter((p) => p.id !== id)
            return true
        } catch {
            return false
        }
    }

    // ── Simulated positions (local-only, never persisted) ─────────────────────

    function addSimulatedPosition(data: MarginPositionInput): void {
        simulatedPositions.value.push({ ...data, sim_id: _nextSimId++ })
    }

    function removeSimulatedPosition(sim_id: number): void {
        simulatedPositions.value = simulatedPositions.value.filter((p) => p.sim_id !== sim_id)
    }

    function clearSimulatedPositions(): void {
        simulatedPositions.value = []
    }

    // ── Stress test ────────────────────────────────────────────────────────────

    async function runStressTest(scenarioSteps: number[]): Promise<void> {
        loading.value.stressTest = true
        error.value = null
        stressResult.value = null
        try {
            const body: Record<string, unknown> = { scenario_steps: scenarioSteps }
            if (simulatedPositions.value.length > 0) {
                body.extra_positions = simulatedPositions.value.map((p) => ({
                    ticker: p.ticker,
                    position_type: p.position_type,
                    quantity: p.quantity,
                    current_price: p.current_price,
                    mm_rate: p.mm_rate ?? '0.25',
                    fx_rate: p.fx_rate ?? '1.0',
                }))
            }
            const res = await _authFetch('/api/margin/stress-test/', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            })
            if (!res.ok) {
                const body = await res.json().catch(() => ({}))
                throw new Error((body as { detail?: string }).detail ?? `HTTP ${res.status}`)
            }
            stressResult.value = await res.json()
        } catch (err) {
            error.value = err instanceof Error ? err.message : 'Stress test failed'
        } finally {
            loading.value.stressTest = false
        }
    }

    return {
        account,
        positions,
        simulatedPositions,
        stressResult,
        loading,
        error,
        fetchAccount,
        updateAccount,
        fetchPositions,
        addPosition,
        updatePosition,
        removePosition,
        addSimulatedPosition,
        removeSimulatedPosition,
        clearSimulatedPositions,
        runStressTest,
    }
})
