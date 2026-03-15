/**
 * useSSE.ts — Reusable composable for Server-Sent Events streaming.
 *
 * Usage:
 *   const { start, stop, isRunning } = useSSE(url, onLine, onDone, onError)
 */
import { ref } from 'vue'

type DonePayload = { chart_url: string | null; run_id: number; status: string; ticker: string }

export function useSSE(
  getUrl: () => string,
  onLine: (line: string) => void,
  onDone: (payload: DonePayload) => void,
  onError?: (msg: string) => void,
) {
  const isRunning = ref(false)
  let es: EventSource | null = null

  function start() {
    if (isRunning.value) return
    isRunning.value = true

    es = new EventSource(getUrl())

    es.addEventListener('log', (e: MessageEvent) => {
      onLine(e.data)
    })

    es.addEventListener('done', (e: MessageEvent) => {
      try {
        const payload: DonePayload = JSON.parse(e.data)
        onDone(payload)
      } catch {
        onDone({ chart_url: null, run_id: -1, status: 'done', ticker: '' })
      }
      stop()
    })

    es.addEventListener('error', (e: MessageEvent) => {
      onError?.(e.data ?? 'Stream error')
      stop()
    })

    es.onerror = () => {
      if (isRunning.value) {
        onError?.('Connection lost')
        stop()
      }
    }
  }

  function stop() {
    es?.close()
    es = null
    isRunning.value = false
  }

  return { start, stop, isRunning }
}

