// Historik för kommandofältet, sparad i webbläsaren. Tål avstängd lagring.

export const HISTORY_KEY = 'qt.commandHistory'
export const HISTORY_MAX = 50

type Storage = Pick<globalThis.Storage, 'getItem' | 'setItem'>

export function loadHistory(storage: Storage | undefined): string[] {
  try {
    const parsed: unknown = JSON.parse(storage?.getItem(HISTORY_KEY) ?? '[]')
    return Array.isArray(parsed)
      ? parsed.filter((x): x is string => typeof x === 'string').slice(-HISTORY_MAX)
      : []
  } catch {
    return []
  }
}

/** Lägger till ett kommando sist. Samma kommando två gånger i rad sparas en gång. */
export function pushHistory(history: string[], entry: string): string[] {
  const text = entry.trim()
  if (!text || history.at(-1) === text) return history
  return [...history, text].slice(-HISTORY_MAX)
}

export function saveHistory(storage: Storage | undefined, history: string[]): void {
  try {
    storage?.setItem(HISTORY_KEY, JSON.stringify(history.slice(-HISTORY_MAX)))
  } catch {
    // avstängd eller full lagring: historiken gäller bara den här sessionen
  }
}
