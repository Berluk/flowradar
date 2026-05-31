/**
 * assistantStore.ts — Pinia store for the AI portfolio assistant.
 *
 * Manages:
 *   - Portfolio positions (CRUD via /api/assistant/portfolio)
 *   - Chat sessions (list, load, delete)
 *   - Active conversation messages + streaming state
 *   - Model selection ('sonnet' | 'opus') — per-message toggle
 *   - Locale forwarding ('en' | 'pl')
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import { useAuthStore } from './authStore'

// ── Types ──────────────────────────────────────────────────────────────────────

export interface PortfolioOptionLeg {
    id: number
    option_type: 'call' | 'put'
    quantity: string
    strike: string
    expiry: string
}

export interface PortfolioOptionLegInput {
    option_type: 'call' | 'put'
    quantity: string
    strike: string
    expiry: string
}

export interface PortfolioPosition {
    id: number
    ticker: string
    quantity: string
    avg_cost: string
    position_type: 'long' | 'short'
    opened_at: string
    notes: string
    option_legs: PortfolioOptionLeg[]
}

export interface PortfolioPositionInput {
    ticker: string
    quantity: string
    avg_cost: string
    position_type: 'long' | 'short'
    opened_at: string
    notes?: string
}

export interface ChatMessage {
    id: number | null          // null for optimistic (not-yet-saved) messages
    role: 'user' | 'assistant'
    content: string
    model_used: string
    user_rating: -1 | 1 | null
    created_at: string
}

export interface ChatSession {
    id: number
    title: string
    created_at: string
}

export type ModelKey = 'sonnet' | 'opus'

export type SessionIntentGoal =
    | 'ticker_entry'
    | 'ticker_exit'
    | 'portfolio_review'
    | 'hedge'
    | 'thesis_check'
    | 'free_analysis'

export type SessionIntentHorizon = 'swing' | 'positional' | 'long_term'

export interface SessionIntentData {
    goal: SessionIntentGoal
    focus_ticker: string
    user_context: string
    horizon: SessionIntentHorizon
    risk_flag: boolean
}

export interface Attachment {
    name: string
    media_type: string
    data: string  // base64-encoded file content
}

// Allowed MIME types — mirrors the backend whitelist.
export const ALLOWED_ATTACHMENT_TYPES = [
    'image/jpeg',
    'image/png',
    'image/gif',
    'image/webp',
    'application/pdf',
] as const

export type AttachmentMediaType = (typeof ALLOWED_ATTACHMENT_TYPES)[number]

// Max attachments per message (matches backend max_length=5).
export const MAX_ATTACHMENTS = 5

// ── Store ─────────────────────────────────────────────────────────────────────

export const useAssistantStore = defineStore('assistant', () => {
    // ── Portfolio ─────────────────────────────────────────────────────────────
    const positions = ref<PortfolioPosition[]>([])
    const positionsLoading = ref(false)
    const positionsError = ref<string | null>(null)

    // ── Sessions list ─────────────────────────────────────────────────────────
    const sessions = ref<ChatSession[]>([])
    const sessionsLoading = ref(false)

    // ── Session detail cache (messages keyed by session id) ───────────────────
    const sessionCache = ref<Record<number, ChatMessage[]>>({})
    const sessionCacheLoading = ref<Record<number, boolean>>({})

    // ── Active conversation ───────────────────────────────────────────────────
    const currentSessionId = ref<number | null>(null)
    const messages = ref<ChatMessage[]>([])
    const isStreaming = ref(false)
    const streamError = ref<string | null>(null)

    // ── Model selector ────────────────────────────────────────────────────────
    const selectedModel = ref<ModelKey>('sonnet')
    // ── Pending session intent (set from SessionIntentModal, cleared after first send) ──
    const pendingIntent = ref<SessionIntentData | null>(null)
    // ── Extra tickers (ad-hoc analysis, not in portfolio) ────────────────────
    const extraTickers = ref<string[]>([])
    // ── Pending file attachments (cleared after each send) ───────────────
    const pendingAttachments = ref<Attachment[]>([])
    // ── AbortController for active stream ────────────────────────────────────
    let _abortController: AbortController | null = null

    // ── Helpers ───────────────────────────────────────────────────────────────

    /**
     * Fetch wrapper with JWT auto-refresh on 401.
     *
     * Attaches the current access token, and if the server returns 401,
     * attempts a token refresh then retries the request once.
     */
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

    // ── Portfolio actions ─────────────────────────────────────────────────────

    async function fetchPositions(): Promise<void> {
        positionsLoading.value = true
        positionsError.value = null
        try {
            const res = await _authFetch('/api/assistant/portfolio')
            if (!res.ok) throw new Error(`HTTP ${res.status}`)
            positions.value = await res.json()
        } catch (err) {
            positionsError.value = err instanceof Error ? err.message : 'Failed to load portfolio'
        } finally {
            positionsLoading.value = false
        }
    }

    async function addPosition(data: PortfolioPositionInput): Promise<boolean> {
        try {
            const res = await _authFetch('/api/assistant/portfolio', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(data),
            })
            if (!res.ok) {
                const body = await res.json().catch(() => ({}))
                throw new Error(JSON.stringify(body))
            }
            const created: PortfolioPosition = await res.json()
            positions.value = [...positions.value, created].sort((a, b) =>
                a.ticker.localeCompare(b.ticker),
            )
            return true
        } catch {
            return false
        }
    }

    async function updatePosition(
        id: number,
        data: Partial<PortfolioPositionInput>,
    ): Promise<boolean> {
        try {
            const res = await _authFetch(`/api/assistant/portfolio/${id}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(data),
            })
            if (!res.ok) return false
            const updated: PortfolioPosition = await res.json()
            positions.value = positions.value.map((p) => (p.id === id ? updated : p))
            return true
        } catch {
            return false
        }
    }

    async function removePosition(id: number): Promise<void> {
        await _authFetch(`/api/assistant/portfolio/${id}`, {
            method: 'DELETE',
        })
        positions.value = positions.value.filter((p) => p.id !== id)
    }

    async function addLeg(positionId: number, data: PortfolioOptionLegInput): Promise<boolean> {
        try {
            const res = await _authFetch(`/api/assistant/portfolio/${positionId}/legs`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(data),
            })
            if (!res.ok) return false
            const leg: PortfolioOptionLeg = await res.json()
            positions.value = positions.value.map((p) =>
                p.id === positionId
                    ? { ...p, option_legs: [...p.option_legs, leg] }
                    : p,
            )
            return true
        } catch {
            return false
        }
    }

    async function removeLeg(positionId: number, legId: number): Promise<void> {
        await _authFetch(`/api/assistant/portfolio/legs/${legId}`, {
            method: 'DELETE',
        })
        positions.value = positions.value.map((p) =>
            p.id === positionId
                ? { ...p, option_legs: p.option_legs.filter((l) => l.id !== legId) }
                : p,
        )
    }

    // ── Session actions ───────────────────────────────────────────────────────

    async function fetchSessions(): Promise<void> {
        sessionsLoading.value = true
        try {
            const res = await _authFetch('/api/assistant/sessions')
            if (!res.ok) return
            sessions.value = await res.json()
        } finally {
            sessionsLoading.value = false
        }
    }

    async function loadSession(id: number): Promise<void> {
        const res = await _authFetch(`/api/assistant/sessions/${id}`)
        if (!res.ok) return
        const data = await res.json()
        currentSessionId.value = data.id
        messages.value = data.messages ?? []
        streamError.value = null
        extraTickers.value = []
    }

    async function deleteSession(id: number): Promise<void> {
        await _authFetch(`/api/assistant/sessions/${id}`, {
            method: 'DELETE',
        })
        sessions.value = sessions.value.filter((s) => s.id !== id)
        if (currentSessionId.value === id) {
            currentSessionId.value = null
            messages.value = []
        }
        // Remove from cache
        const copy = { ...sessionCache.value }
        delete copy[id]
        sessionCache.value = copy
    }

    /**
     * Fetches full message list for a session, using an in-memory cache.
     * Subsequent calls for the same id return the cached result immediately.
     */
    async function fetchSessionDetail(id: number): Promise<ChatMessage[]> {
        if (sessionCache.value[id]) return sessionCache.value[id]
        sessionCacheLoading.value = { ...sessionCacheLoading.value, [id]: true }
        try {
            const res = await _authFetch(`/api/assistant/sessions/${id}`)
            if (!res.ok) return []
            const data = await res.json()
            const msgs: ChatMessage[] = data.messages ?? []
            sessionCache.value = { ...sessionCache.value, [id]: msgs }
            return msgs
        } finally {
            const copy = { ...sessionCacheLoading.value }
            delete copy[id]
            sessionCacheLoading.value = copy
        }
    }

    function startNewConversation(): void {
        _abortController?.abort()
        currentSessionId.value = null
        messages.value = []
        streamError.value = null
        extraTickers.value = []
        pendingIntent.value = null
    }

    function setPendingIntent(intent: SessionIntentData | null): void {
        pendingIntent.value = intent
    }

    // ── Attachment helpers ─────────────────────────────────────────────────

    function addAttachment(att: Attachment): void {
        if (pendingAttachments.value.length >= MAX_ATTACHMENTS) return
        pendingAttachments.value = [...pendingAttachments.value, att]
    }

    function removeAttachment(index: number): void {
        pendingAttachments.value = pendingAttachments.value.filter((_, i) => i !== index)
    }

    function clearAttachments(): void {
        pendingAttachments.value = []
    }

    // ── Chat streaming ─────────────────────────────────────────────────────────

    /**
     * Sends a user message and streams the assistant response via SSE.
     *
     * Appends an optimistic user message immediately, then streams tokens
     * into a growing assistant message object. On stream completion, the
     * session_id returned by the backend sets currentSessionId so that
     * subsequent messages continue the same session.
     *
     * @param text - The user's message text.
     * @param locale - The UI locale to forward to backend ('en' | 'pl').
     */
    async function sendMessage(text: string, locale: string): Promise<void> {
        if (isStreaming.value) return

        streamError.value = null
        _abortController = new AbortController()
        isStreaming.value = true

        // Optimistic user message
        const userMsg: ChatMessage = {
            id: null,
            role: 'user',
            content: text,
            model_used: '',
            user_rating: null,
            created_at: new Date().toISOString(),
        }
        messages.value = [...messages.value, userMsg]

        // Placeholder assistant message — will be filled by stream chunks
        const assistantMsg: ChatMessage = {
            id: null,
            role: 'assistant',
            content: '',
            model_used: selectedModel.value,
            user_rating: null,
            created_at: new Date().toISOString(),
        }
        messages.value = [...messages.value, assistantMsg]
        const assistantIndex = messages.value.length - 1

        try {
            const res = await _authFetch('/api/assistant/chat', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    message: text,
                    session_id: currentSessionId.value,
                    model: selectedModel.value,
                    locale,
                    extra_tickers: extraTickers.value,
                    attachments: pendingAttachments.value,
                    ...(currentSessionId.value === null ? { session_intent: pendingIntent.value ?? {} } : {}),
                }),
                signal: _abortController.signal,
            })
            // Clear attachments right after the request is dispatched —
            // they are not part of persistent history.
            clearAttachments()

            if (!res.ok || !res.body) {
                throw new Error(`HTTP ${res.status}`)
            }

            const reader = res.body.getReader()
            const decoder = new TextDecoder()
            let eventType = ''
            let buffer = ''

            while (true) {
                const { done, value } = await reader.read()
                if (done) break

                buffer += decoder.decode(value, { stream: true })
                const lines = buffer.split('\n')
                buffer = lines.pop() ?? ''

                for (const line of lines) {
                    if (line.startsWith('event: ')) {
                        eventType = line.slice(7).trim()
                    } else if (line.startsWith('data: ')) {
                        const rawData = line.slice(6)
                        if (eventType === 'chunk') {
                            const chunk: string = JSON.parse(rawData)
                            messages.value[assistantIndex] = {
                                ...messages.value[assistantIndex],
                                content: messages.value[assistantIndex].content + chunk,
                            }
                        } else if (eventType === 'done') {
                            const payload = JSON.parse(rawData)
                            if (payload.session_id) {
                                currentSessionId.value = payload.session_id
                                pendingIntent.value = null
                                // Add session to list if not already present
                                if (!sessions.value.find((s) => s.id === payload.session_id)) {
                                    await fetchSessions()
                                }
                            }
                        } else if (eventType === 'error') {
                            streamError.value = rawData
                            // Remove empty assistant placeholder on error
                            if (!messages.value[assistantIndex].content) {
                                messages.value = messages.value.slice(0, assistantIndex)
                            }
                        }
                        eventType = ''
                    }
                }
            }
        } catch (err) {
            if (err instanceof Error && err.name === 'AbortError') {
                // User cancelled — keep partial response
            } else {
                streamError.value = err instanceof Error ? err.message : 'Stream failed'
                if (!messages.value[assistantIndex]?.content) {
                    messages.value = messages.value.slice(0, assistantIndex)
                }
            }
        } finally {
            isStreaming.value = false
        }
    }

    function abortStream(): void {
        _abortController?.abort()
    }

    /**
     * Rates an assistant message with thumbs up (1) or thumbs down (-1).
     * Toggles off if the same rating is sent again.
     */
    async function rateMessage(messageId: number, rating: -1 | 1): Promise<void> {
        const idx = messages.value.findIndex((m) => m.id === messageId)
        if (idx === -1) return

        const current = messages.value[idx].user_rating
        const newRating = current === rating ? null : rating

        // Optimistic update
        messages.value[idx] = { ...messages.value[idx], user_rating: newRating }

        if (newRating === null) {
            // No backend endpoint to clear rating — keep it client-side only
            return
        }

        try {
            const res = await _authFetch(`/api/assistant/messages/${messageId}/rate`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ rating: newRating }),
            })
            if (!res.ok) {
                // Revert on failure
                messages.value[idx] = { ...messages.value[idx], user_rating: current }
            }
        } catch {
            messages.value[idx] = { ...messages.value[idx], user_rating: current }
        }
    }

    return {
        // Portfolio
        positions,
        positionsLoading,
        positionsError,
        fetchPositions,
        addPosition,
        updatePosition,
        removePosition,
        addLeg,
        removeLeg,
        // Sessions
        sessions,
        sessionsLoading,
        sessionCache,
        sessionCacheLoading,
        fetchSessions,
        fetchSessionDetail,
        loadSession,
        deleteSession,
        startNewConversation,
        // Chat
        currentSessionId,
        messages,
        isStreaming,
        streamError,
        selectedModel,
        extraTickers,
        pendingIntent,
        setPendingIntent,
        sendMessage,
        abortStream,
        rateMessage,
        // Attachments
        pendingAttachments,
        addAttachment,
        removeAttachment,
        clearAttachments,
    }
})
