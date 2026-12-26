import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'
import { resetCommandDataCache } from './command/useCommandContext'

// Vitest körs utan globala funktioner, så Testing Library städar inte själv mellan testerna.
afterEach(() => {
  cleanup()
  resetCommandDataCache() // universum och strategier cachas mellan paneler
})

// jsdom saknar ResizeObserver, som Dockview och graferna använder.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= ResizeObserverStub as unknown as typeof ResizeObserver

// jsdom saknar canvas, så graferna ersätts med en attrapp i alla tester.
vi.mock('lightweight-charts', () => import('./test/lightweightChartsMock'))

// Monaco behöver webbläsarens workers och kan inte köras i jsdom: editorn blir ett textfält.
vi.mock('@monaco-editor/react', () => import('./test/monacoMock'))
vi.mock('./lab/monacoSetup', () => ({
  editorFont: () => 'monospace',
  jsonDefaults: { setDiagnosticsOptions: () => {} },
  monaco: {},
}))
