import { defineStore } from 'pinia'
import { ref } from 'vue'

export interface RunRecord {
  id: number
  run_at: string
  ticker: string
  mode: 'main' | 'legacy'
  min_dom: number
  chart_path: string | null
  status: 'pending' | 'done' | 'error'
  summary_json: string | null
}

export interface LakeStatus {
  main: { sessions: number; latest_date?: string | null }
  legacy: { sessions: number }
}

export const useAnalysisStore = defineStore('analysis', () => {
  // Terminal output lines
  const mainLogs = ref<string[]>([])
  const legacyLogs = ref<string[]>([])

  // Chart URLs
  const mainChartUrl = ref<string | null>(null)
  const legacyChartUrl = ref<string | null>(null)

  // Upload terminal logs
  const mainUploadLogs = ref<string[]>([])
  const legacyUploadLogs = ref<string[]>([])

  // Integrity check results (populated after every upload)
  const mainIntegrityMessages = ref<string[]>([])
  const mainIntegrityPassed = ref<boolean | null>(null)  // null = not yet run
  const legacyIntegrityMessages = ref<string[]>([])
  const legacyIntegrityPassed = ref<boolean | null>(null)

  // Running state
  const mainRunning = ref(false)
  const legacyRunning = ref(false)
  const mainUploading = ref(false)
  const legacyUploading = ref(false)

  // History
  const history = ref<RunRecord[]>([])
  const historyLoading = ref(false)

  // Lake status
  const lakeStatus = ref<LakeStatus | null>(null)

  // AI interpretation
  const aiInterpretation = ref<string>('')
  const aiLoading = ref<boolean>(false)
  const aiError = ref<string | null>(null)

  function clearAiInterpretation() {
    aiInterpretation.value = ''
    aiError.value = null
  }

  function clearMainLogs() { mainLogs.value = [] }
  function clearLegacyLogs() { legacyLogs.value = [] }
  function clearMainUploadLogs() { mainUploadLogs.value = []; mainIntegrityMessages.value = []; mainIntegrityPassed.value = null }
  function clearLegacyUploadLogs() { legacyUploadLogs.value = []; legacyIntegrityMessages.value = []; legacyIntegrityPassed.value = null }

  async function fetchLakeStatus() {
    try {
      const res = await fetch('/api/lake/status')
      if (!res.ok) { lakeStatus.value = null; return }
      lakeStatus.value = await res.json()
    } catch {
      lakeStatus.value = null
    }
  }

  async function fetchHistory(mode?: string, ticker?: string) {
    historyLoading.value = true
    try {
      const params = new URLSearchParams({ page_size: '50' })
      if (mode) params.set('mode', mode)
      if (ticker) params.set('ticker', ticker)
      const res = await fetch(`/api/history?${params}`)
      history.value = await res.json()
    } finally {
      historyLoading.value = false
    }
  }

  async function deleteRun(id: number) {
    await fetch(`/api/history/${id}`, { method: 'DELETE' })
    history.value = history.value.filter(r => r.id !== id)
  }

  return {
    mainLogs, legacyLogs, mainUploadLogs, legacyUploadLogs,
    mainChartUrl, legacyChartUrl,
    mainRunning, legacyRunning,
    mainUploading, legacyUploading,
    mainIntegrityMessages, mainIntegrityPassed,
    legacyIntegrityMessages, legacyIntegrityPassed,
    history, historyLoading,
    lakeStatus,
    aiInterpretation, aiLoading, aiError,
    clearMainLogs, clearLegacyLogs, clearMainUploadLogs, clearLegacyUploadLogs,
    clearAiInterpretation,
    fetchLakeStatus, fetchHistory, deleteRun,
  }
})
