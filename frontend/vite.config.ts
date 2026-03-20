import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      // ── Django auth endpoints (Phase 2+) — port 8001 ─────────────────────
      // ⚠️ MIGRATION: must be listed BEFORE the general /api rule (first match wins)
      // Remove and point /api to 8000 after Phase 3 completes (FastAPI removed)
      '/api/auth': {
        target: 'http://localhost:8001',
        changeOrigin: true,
      },
      // ── FastAPI (all other /api/* endpoints) — port 8000 ─────────────────
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        // SSE requires no buffering
        configure: (proxy) => {
          proxy.on('proxyReq', (_proxyReq, req) => {
            if (req.headers.accept?.includes('text/event-stream')) {
              // ensure SSE is not buffered
            }
          })
        },
      },
    },
  },
})
