// Vilken rapport som skrivs ut med Cmd+P: den som användes senast (#75).
import { useSyncExternalStore } from 'react'

let current: string | null = null
const listeners = new Set<() => void>()

function emit() {
  for (const l of listeners) l()
}

export function setPrintTarget(id: string | null) {
  if (current === id) return
  current = id
  emit()
}

/** Släpper målet om det fortfarande är `id` (när panelen stängs). */
export function releasePrintTarget(id: string) {
  if (current === id) setPrintTarget(null)
}

export function usePrintTarget(): string | null {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l)
      return () => listeners.delete(l)
    },
    () => current,
  )
}
