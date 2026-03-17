import { defineStore } from 'pinia'
import { ref } from 'vue'

export interface BetaLakeStatus {
  beta: { sessions: number }
}

export const useBetaStore = defineStore('beta', () => {
  // Analysis terminal logs
  const betaLogs = ref<string[]>([])

  // Upload terminal logs
  const betaUploadLogs = ref<string[]>([])

  // Validator terminal logs
  const validatorLogs = ref<string[]>([])

  // Chart URL
  const betaChartUrl = ref<string | null>(null)

  // Running states
  const betaRunning = ref(false)
  const betaUploading = ref(false)
  const validatorRunning = ref(false)

  // Audit JSON from last analysis (parsed in BetaView)
  const lastAuditJson = ref<string | null>(null)

  // Validator result JSON (array of correlation rows)
  const validatorResultJson = ref<string | null>(null)

  // Beta lake status
  const betaLakeStatus = ref<BetaLakeStatus | null>(null)

  function clearLogs() {
    betaLogs.value = []
  }

  function clearUploadLogs() {
    betaUploadLogs.value = []
  }

  function clearValidatorLogs() {
    validatorLogs.value = []
  }

  async function fetchBetaLakeStatus() {
    try {
      const res = await fetch('/api/lake/beta/status')
      if (res.ok) {
        betaLakeStatus.value = await res.json()
      }
    } catch {
      // Silently ignore — beta lake may not exist yet
    }
  }

  return {
    betaLogs,
    betaUploadLogs,
    validatorLogs,
    betaChartUrl,
    betaRunning,
    betaUploading,
    validatorRunning,
    lastAuditJson,
    validatorResultJson,
    betaLakeStatus,
    clearLogs,
    clearUploadLogs,
    clearValidatorLogs,
    fetchBetaLakeStatus,
  }
})

