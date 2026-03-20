import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      // ── Django (all /api/* endpoints) — port 8000 ────────────────────────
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
