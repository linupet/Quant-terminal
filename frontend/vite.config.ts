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
      '/api': proxy,
      '/health': proxy,
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test-setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
