import { defineStore } from 'pinia'
import { ref } from 'vue'

export interface RunRecord {
  id: number
  run_at: string
  ticker: string
  mode: 'main' | 'beta'
  min_dom: number
  chart_path: string | null
  status: 'pending' | 'done' | 'error'
  summary_json: string | null
}

export interface LakeStatus {
  main: { sessions: number; latest_date?: string | null }
}

export const useAnalysisStore = defineStore('analysis', () => {
  // Terminal output lines
  const mainLogs = ref<string[]>([])

  // Chart URLs
  const mainChartUrl = ref<string | null>(null)

  // Upload terminal logs
  const mainUploadLogs = ref<string[]>([])

  // Integrity check results (populated after every upload)
  const mainIntegrityMessages = ref<string[]>([])
  const mainIntegrityPassed = ref<boolean | null>(null)  // null = not yet run

  // Running state
  const mainRunning = ref(false)
  const mainUploading = ref(false)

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
  function clearMainUploadLogs() { mainUploadLogs.value = []; mainIntegrityMessages.value = []; mainIntegrityPassed.value = null }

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
    mainLogs, mainUploadLogs,
    mainChartUrl,
    mainRunning,
    mainUploading,
    mainIntegrityMessages, mainIntegrityPassed,
    history, historyLoading,
    lakeStatus,
    aiInterpretation, aiLoading, aiError,
    clearMainLogs, clearMainUploadLogs,
    clearAiInterpretation,
    fetchLakeStatus, fetchHistory, deleteRun,
  }
})
