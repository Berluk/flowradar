/**
 * cryptoStore.ts — Pinia store for the Crypto / RWA tokenization assistant.
 *
 * Manages:
 *   - CryptoSession list (CRUD)
 *   - Active session + message history
 *   - SSE streaming for chat turns
 *   - Market context (token prices, TVL, F&G)
 *   - File uploads into sessions
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import { useAuthStore } from './authStore'

// ── Types ──────────────────────────────────────────────────────────────────────

export interface CryptoMessage {
    id: number
    role: 'user' | 'assistant'
    content: string
    model_used: string
    created_at: string
}

export interface CryptoSession {
    id: number
    title: string
    market_snapshot: Record<string, unknown>
    created_at: string
    updated_at: string
    messages?: CryptoMessage[]
}

export interface RwaToken {
    id: string
    symbol: string
    name: string
    price_usd: number | null
    change_24h_pct: number | null
    market_cap_usd: number | null
}

export interface RwaTvl {
    name: string
    tvl_usd: number | null
    category: string | null
}

export interface FearGreed {
    value: number
    label: string
    timestamp: string
}

export interface CryptoMarketContext {
    tokens: RwaToken[]
    rwa_tvl: RwaTvl[]
    fear_greed: FearGreed
    fetched_at: string
}

export type ModelKey = 'sonnet' | 'opus'

// ── Store ──────────────────────────────────────────────────────────────────────

export const useCryptoStore = defineStore('crypto', () => {
    const authStore = useAuthStore()

    // ── State ──────────────────────────────────────────────────────────────────
    const sessions = ref<CryptoSession[]>([])
    const activeSession = ref<CryptoSession | null>(null)
    const messages = ref<CryptoMessage[]>([])
    const isStreaming = ref(false)
    const streamingContent = ref('')
    // Non-reactive — only used to cancel in-flight requests
    let _chatAbortController: AbortController | null = null
    const marketContext = ref<CryptoMarketContext | null>(null)
    const marketContextUpdatedAt = ref<string | null>(null)
    const isLoadingMarket = ref(false)
    const selectedModel = ref<ModelKey>('sonnet')
    const error = ref<string | null>(null)

    // ── Helpers ────────────────────────────────────────────────────────────────

    function authHeaders(): Record<string, string> {
        return { Authorization: `Bearer ${authStore.accessToken}` }
    }

    // ── Actions ────────────────────────────────────────────────────────────────

    async function fetchSessions(): Promise<void> {
        error.value = null
        try {
            const res = await fetch('/api/crypto/sessions/', {
                headers: authHeaders(),
            })
            if (!res.ok) throw new Error(`Fetch sessions failed: ${res.status}`)
            sessions.value = await res.json()
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
        }
    }

    async function createSession(): Promise<CryptoSession | null> {
        error.value = null
        try {
            const res = await fetch('/api/crypto/sessions/', {
                method: 'POST',
                headers: authHeaders(),
            })
            if (!res.ok) throw new Error(`Create session failed: ${res.status}`)
            const session: CryptoSession = await res.json()
            sessions.value.unshift(session)
            return session
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
            return null
        }
    }

    async function selectSession(session: CryptoSession): Promise<void> {
        error.value = null
        streamingContent.value = ''
        messages.value = []
        activeSession.value = session

        try {
            const res = await fetch(`/api/crypto/sessions/${session.id}/`, {
                headers: authHeaders(),
            })
            if (!res.ok) throw new Error(`Fetch session detail failed: ${res.status}`)
            const detail: CryptoSession = await res.json()
            activeSession.value = detail
            messages.value = detail.messages ?? []
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
        }
    }

    async function deleteSession(id: number): Promise<boolean> {
        error.value = null
        try {
            const res = await fetch(`/api/crypto/sessions/${id}/`, {
                method: 'DELETE',
                headers: authHeaders(),
            })
            if (!res.ok) throw new Error(`Delete session failed: ${res.status}`)
            sessions.value = sessions.value.filter(s => s.id !== id)
            if (activeSession.value?.id === id) {
                activeSession.value = null
                messages.value = []
            }
            return true
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
            return false
        }
    }

    async function sendMessage(
        sessionId: number,
        userMessage: string,
        locale: string = 'en',
    ): Promise<void> {
        if (isStreaming.value) return
        error.value = null
        isStreaming.value = true
        streamingContent.value = ''
        _chatAbortController = new AbortController()

        // Optimistically add user message to UI
        const optimisticUser: CryptoMessage = {
            id: Date.now(),
            role: 'user',
            content: userMessage,
            model_used: '',
            created_at: new Date().toISOString(),
        }
        messages.value.push(optimisticUser)

        try {
            const res = await fetch(`/api/crypto/sessions/${sessionId}/chat/`, {
                method: 'POST',
                headers: {
                    ...authHeaders(),
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({
                    message: userMessage,
                    model: selectedModel.value,
                    locale,
                }),
                signal: _chatAbortController?.signal,
            })

            if (!res.ok) throw new Error(`Chat request failed: ${res.status}`)
            if (!res.body) throw new Error('No response body')

            const reader = res.body.getReader()
            const decoder = new TextDecoder()
            let buffer = ''

            while (true) {
                const { done, value } = await reader.read()
                if (done) break
                buffer += decoder.decode(value, { stream: true })
                const lines = buffer.split('\n')
                buffer = lines.pop() ?? ''
                for (const line of lines) {
                    if (!line.startsWith('data: ')) continue
                    const payload = line.slice(6)
                    if (payload === '[DONE]') break
                    if (payload.startsWith('[ERROR]')) {
                        error.value = payload.slice(7).trim()
                        break
                    }
                    streamingContent.value += payload
                }
            }

            // Commit assistant message to local state
            if (streamingContent.value) {
                messages.value.push({
                    id: Date.now() + 1,
                    role: 'assistant',
                    content: streamingContent.value,
                    model_used: selectedModel.value === 'opus' ? 'claude-opus-4-6' : 'claude-sonnet-4-6',
                    created_at: new Date().toISOString(),
                })
            }

            // Sync with backend — replaces optimistic fake IDs, ensures correct rendering
            const syncRes = await fetch(`/api/crypto/sessions/${sessionId}/`, {
                headers: authHeaders(),
            })
            if (syncRes.ok) {
                const detail: CryptoSession = await syncRes.json()
                activeSession.value = detail
                messages.value = detail.messages ?? []
                // Update title in session list from real backend value
                const sessionInList = sessions.value.find(s => s.id === sessionId)
                if (sessionInList) sessionInList.title = detail.title
            }

        } catch (err) {
            if (err instanceof DOMException && err.name === 'AbortError') {
                // User-initiated abort — not an error
            } else {
                error.value = err instanceof Error ? err.message : String(err)
                // Remove optimistic user message on error
                messages.value = messages.value.filter(m => m.id !== optimisticUser.id)
            }
        } finally {
            isStreaming.value = false
            streamingContent.value = ''
            _chatAbortController = null
        }
    }

    function abortChatStream(): void {
        _chatAbortController?.abort()
    }

    async function fetchMarketContext(): Promise<void> {
        error.value = null
        isLoadingMarket.value = true
        try {
            const res = await fetch('/api/crypto/market-context/', {
                headers: authHeaders(),
            })
            if (!res.ok) throw new Error(`Market context fetch failed: ${res.status}`)
            marketContext.value = await res.json()
            marketContextUpdatedAt.value = new Date().toLocaleTimeString()
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
        } finally {
            isLoadingMarket.value = false
        }
    }

    async function uploadFile(sessionId: number, file: File): Promise<boolean> {
        error.value = null
        try {
            const formData = new FormData()
            formData.append('file', file)
            const res = await fetch(`/api/crypto/sessions/${sessionId}/upload/`, {
                method: 'POST',
                headers: authHeaders(),
                body: formData,
            })
            if (!res.ok) {
                const body = await res.json().catch(() => ({}))
                throw new Error(body.detail ?? `Upload failed: ${res.status}`)
            }
            const result = await res.json()
            // Inject a synthetic user message showing the uploaded document
            messages.value.push({
                id: result.message_id,
                role: 'user',
                content: `📎 **${result.file_name}** — ${result.chars_extracted.toLocaleString()} chars extracted`,
                model_used: '',
                created_at: new Date().toISOString(),
            })
            return true
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
            return false
        }
    }

    return {
        // State
        sessions,
        activeSession,
        messages,
        isStreaming,
        streamingContent,
        marketContext,
        marketContextUpdatedAt,
        isLoadingMarket,
        selectedModel,
        error,
        // Actions
        fetchSessions,
        createSession,
        selectSession,
        deleteSession,
        sendMessage,
        abortChatStream,
        fetchMarketContext,
        uploadFile,
    }
})
