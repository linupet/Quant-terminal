/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Backend för utvecklingsservern och förhandsvisningen (standard: lokal backend på 8000).
const api = process.env.QT_API_TARGET ?? 'http://localhost:8000'

// changeOrigin av: backend jämför webbläsarens Origin med Host (#54). Kortformen
// '/api': url slår på changeOrigin, och då nekas terminalens egna POST-anrop.
const proxy = { target: api, changeOrigin: false }

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // WebSocket för svep i realtid (#60). Måste stå före '/api'.
      '/api/ws': { ...proxy, ws: true },
      '/api': proxy,
      '/health': proxy,
    },
  },
  build: {
    // Terminalen körs lokalt och laddas aldrig över internet. Labbet (Monaco) är en egen
    // fil som bara laddas när det öppnas. Gränsen höjs så att varningen bara gäller verkliga fel.
    chunkSizeWarningLimit: 3000,
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test-setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
