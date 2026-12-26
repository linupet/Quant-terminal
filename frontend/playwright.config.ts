import { defineConfig } from '@playwright/test'

// Röktest i riktig webbläsare mot en körande terminal (i CI: Docker-miljön på port 8080).
// Systemets Chrome används (channel), så ingen webbläsare laddas ner.
export default defineConfig({
  testDir: './e2e',
  timeout: 30_000,
  // Första laddningen efter en kallstart kan ta några sekunder i CI.
  expect: { timeout: 10_000 },
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:8080',
    channel: 'chrome',
    headless: true,
    viewport: { width: 1600, height: 900 },
    trace: 'off',
    // Stäng av Chromes egna bakgrundsanrop (inloggning, uppdateringar) under testet.
    launchOptions: {
      args: ['--disable-background-networking', '--disable-component-update', '--disable-sync'],
    },
  },
})
