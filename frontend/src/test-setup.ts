import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// Vitest körs utan globala funktioner, så Testing Library städar inte själv mellan testerna.
afterEach(() => {
  cleanup()
})

// jsdom saknar ResizeObserver, som Dockview och graferna använder.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= ResizeObserverStub as unknown as typeof ResizeObserver
