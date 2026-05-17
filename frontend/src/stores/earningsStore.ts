/**
 * earningsStore.ts — Pinia store for the Earnings Analyzer feature.
 *
 * Manages:
 *   - EarningsReport list (CRUD)
 *   - Selected report + analysis state
 *   - SSE streaming for initial analysis
 *   - SSE streaming for chat turns
 *   - Chat session + message history
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import { useAuthStore } from './authStore'

// ── Types ──────────────────────────────────────────────────────────────────────

export interface EarningsReportFile {
    id: number
    file_name: string
    file_format: string
    file_size_kb: number
    uploaded_at: string
}

export interface EarningsAnalysis {
    id: number
    ai_summary: string
    key_metrics: Record<string, unknown>
    sentiment: 'bullish' | 'bearish' | 'neutral' | 'unknown'
    created_at: string
    updated_at: string
}

export interface EarningsReport {
    id: number
    ticker: string
    company_name: string
    period: string
    report_type: 'quarterly' | 'annual' | 'other'
    uploaded_at: string
    status: 'pending' | 'processing' | 'done' | 'error'
    files: EarningsReportFile[]
    analysis?: EarningsAnalysis
}

export interface EarningsChatMessage {
    id: number
    role: 'user' | 'assistant'
    content: string
    created_at: string
}

export interface EarningsChatSession {
    id: number
    report_id: number
    created_at: string
    messages: EarningsChatMessage[]
}

// ── Store ──────────────────────────────────────────────────────────────────────

export const useEarningsStore = defineStore('earnings', () => {
    const authStore = useAuthStore()

    // ── State ──────────────────────────────────────────────────────────────────
    const reports = ref<EarningsReport[]>([])
    const selectedReport = ref<EarningsReport | null>(null)
    const isUploading = ref(false)
    const isAnalysing = ref(false)
    const isStreaming = ref(false)
    const isChatStreaming = ref(false)
    const streamBuffer = ref('')
    const chatBuffer = ref('')

    // Non-reactive — only used to cancel in-flight chat requests
    let _chatAbortController: AbortController | null = null
    const currentSession = ref<EarningsChatSession | null>(null)
    const chatMessages = ref<EarningsChatMessage[]>([])
    const error = ref<string | null>(null)
    const extendedThinking = ref(false)

    // ── Helpers ────────────────────────────────────────────────────────────────

    function authHeaders(): Record<string, string> {
        return { Authorization: `Bearer ${authStore.accessToken}` }
    }

    // ── Actions ────────────────────────────────────────────────────────────────

    async function fetchReports(): Promise<void> {
        error.value = null
        try {
            const res = await fetch('/api/earnings/reports/', {
                headers: authHeaders(),
            })
            if (!res.ok) throw new Error(`Fetch reports failed: ${res.status}`)
            reports.value = await res.json()
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
        }
    }

    async function uploadReport(formData: FormData): Promise<EarningsReport | null> {
        error.value = null
        isUploading.value = true
        try {
            const res = await fetch('/api/earnings/reports/', {
                method: 'POST',
                headers: authHeaders(),
                body: formData,
            })
            if (!res.ok) {
                const body = await res.json().catch(() => ({}))
                const detail = body.detail ?? body.files ?? JSON.stringify(body)
                throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
            }
            const report: EarningsReport = await res.json()
            reports.value.unshift(report)
            return report
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
            return null
        } finally {
            isUploading.value = false
        }
    }

    async function deleteReport(id: number): Promise<boolean> {
        error.value = null
        try {
            const res = await fetch(`/api/earnings/reports/${id}/`, {
                method: 'DELETE',
                headers: authHeaders(),
            })
            if (!res.ok) throw new Error(`Delete failed: ${res.status}`)
            reports.value = reports.value.filter(r => r.id !== id)
            if (selectedReport.value?.id === id) {
                selectedReport.value = null
            }
            return true
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
            return false
        }
    }

    async function runAnalysis(id: number): Promise<boolean> {
        error.value = null
        isAnalysing.value = true
        try {
            const res = await fetch(`/api/earnings/reports/${id}/analyze/`, {
                method: 'POST',
                headers: authHeaders(),
            })
            if (!res.ok) {
                const body = await res.json().catch(() => ({}))
                throw new Error(body.detail ?? `Analyze failed: ${res.status}`)
            }
            return true
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
            return false
        } finally {
            isAnalysing.value = false
        }
    }

    async function streamAnalysis(id: number, locale: string = 'en', useExtendedThinking: boolean = false): Promise<void> {
        error.value = null
        isStreaming.value = true
        streamBuffer.value = ''
        try {
            const params = new URLSearchParams({ locale })
            if (useExtendedThinking) params.set('extended_thinking', '1')
            const res = await fetch(`/api/earnings/reports/${id}/stream/?${params.toString()}`, {
                headers: authHeaders(),
            })
            if (!res.ok) throw new Error(`Stream failed: ${res.status}`)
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
                    streamBuffer.value += payload
                }
            }
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
        } finally {
            isStreaming.value = false
        }

        // Mark report as done in local state so status badge updates without a full refresh
        const rep = reports.value.find(r => r.id === id)
        if (rep) rep.status = 'done'
        if (selectedReport.value?.id === id) selectedReport.value = { ...selectedReport.value, status: 'done' }
    }

    async function fetchAnalysis(id: number): Promise<void> {
        error.value = null
        try {
            const res = await fetch(`/api/earnings/reports/${id}/analysis/`, {
                headers: authHeaders(),
            })
            if (!res.ok) {
                if (res.status === 404) return
                throw new Error(`Fetch analysis failed: ${res.status}`)
            }
            const analysis: EarningsAnalysis = await res.json()
            const report = reports.value.find(r => r.id === id)
            if (report) {
                report.analysis = analysis
                if (selectedReport.value?.id === id) {
                    selectedReport.value = { ...selectedReport.value, analysis }
                }
            }
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
        }
    }

    function selectReport(report: EarningsReport): void {
        selectedReport.value = report
        streamBuffer.value = ''
        chatBuffer.value = ''
        currentSession.value = null
        chatMessages.value = []
    }

    function openReportInAnalyzer(report: EarningsReport): void {
        selectedReport.value = report
        streamBuffer.value = ''
        chatBuffer.value = ''
        currentSession.value = null
        chatMessages.value = []
        error.value = null
    }

    async function fetchChatSessions(reportId: number): Promise<void> {
        error.value = null
        try {
            const res = await fetch(`/api/earnings/reports/${reportId}/sessions/`, {
                headers: authHeaders(),
            })
            if (!res.ok) throw new Error(`Fetch sessions failed: ${res.status}`)
            const sessions: EarningsChatSession[] = await res.json()
            if (sessions.length > 0) {
                currentSession.value = sessions[0]
                chatMessages.value = sessions[0].messages
            } else {
                currentSession.value = null
                chatMessages.value = []
            }
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
        }
    }

    async function sendChatMessage(
        reportId: number,
        message: string,
        locale: string = 'en',
        files?: { name: string; media_type: string; data: string }[],
    ): Promise<void> {
        error.value = null
        isChatStreaming.value = true
        chatBuffer.value = ''
        _chatAbortController = new AbortController()

        // Optimistic user message
        chatMessages.value.push({
            id: Date.now(),
            role: 'user',
            content: message,
            created_at: new Date().toISOString(),
        })

        try {
            const res = await fetch(`/api/earnings/reports/${reportId}/chat/`, {
                method: 'POST',
                headers: {
                    ...authHeaders(),
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({ message, locale, ...(files?.length ? { files } : {}) }),
                signal: _chatAbortController?.signal,
            })
            if (!res.ok) {
                const body = await res.json().catch(() => ({}))
                throw new Error(body.detail ?? `Chat failed: ${res.status}`)
            }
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
                    chatBuffer.value += payload
                }
            }

            // Persist streamed assistant message to local state
            if (chatBuffer.value) {
                chatMessages.value.push({
                    id: Date.now() + 1,
                    role: 'assistant',
                    content: chatBuffer.value,
                    created_at: new Date().toISOString(),
                })
            }
            // Sync local messages with real DB records (replaces optimistic fake IDs)
            await fetchChatSessions(reportId)
        } catch (err) {
            if (err instanceof DOMException && err.name === 'AbortError') {
                // User-initiated abort — not an error
            } else {
                error.value = err instanceof Error ? err.message : String(err)
            }
        } finally {
            isChatStreaming.value = false
            chatBuffer.value = ''
            _chatAbortController = null
        }
    }

    function abortChatStream(): void {
        _chatAbortController?.abort()
    }

    async function deleteSession(sessionId: number): Promise<boolean> {
        error.value = null
        try {
            const res = await fetch(`/api/earnings/sessions/${sessionId}/`, {
                method: 'DELETE',
                headers: authHeaders(),
            })
            if (!res.ok) throw new Error(`Delete session failed: ${res.status}`)
            currentSession.value = null
            chatMessages.value = []
            return true
        } catch (err) {
            error.value = err instanceof Error ? err.message : String(err)
            return false
        }
    }

    return {
        // state
        reports,
        selectedReport,
        isUploading,
        isAnalysing,
        isStreaming,
        isChatStreaming,
        streamBuffer,
        chatBuffer,
        currentSession,
        chatMessages,
        error,
        extendedThinking,
        // actions
        fetchReports,
        uploadReport,
        deleteReport,
        runAnalysis,
        streamAnalysis,
        fetchAnalysis,
        selectReport,
        openReportInAnalyzer,
        fetchChatSessions,
        sendChatMessage,
        abortChatStream,
        deleteSession,
    }
})
