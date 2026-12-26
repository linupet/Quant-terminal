// Sparad layout i webbläsaren. En trasig, gammal eller främmande layout får aldrig krascha
// terminalen: den kastas och standardlayouten används i stället.

export const LAYOUT_KEY = 'qt.layout'
export const LAYOUT_VERSION = 1

export type StoredLayout = {
  version: number
  savedAt: string
  layout: unknown // Dockviews egen serialisering (toJSON)
}

type Storage = Pick<globalThis.Storage, 'getItem' | 'setItem' | 'removeItem'>

function isObject(x: unknown): x is Record<string, unknown> {
  return typeof x === 'object' && x !== null && !Array.isArray(x)
}

/** Ser layouten ut som en Dockview-layout med minst en panel? */
export function isDockviewLayout(x: unknown): boolean {
  return isObject(x) && isObject(x.grid) && isObject(x.panels) && Object.keys(x.panels).length > 0
}

/** Läser sparad layout, eller null. Ogiltiga värden tas bort. */
export function loadLayout(storage: Storage | undefined): unknown {
  if (!storage) return null
  let raw: string | null
  try {
    raw = storage.getItem(LAYOUT_KEY)
  } catch {
    return null // till exempel privat läge där lagring är avstängd
  }
  if (raw === null) return null
  try {
    const parsed: unknown = JSON.parse(raw)
    if (isObject(parsed) && parsed.version === LAYOUT_VERSION && isDockviewLayout(parsed.layout)) {
      return parsed.layout
    }
  } catch {
    // ogiltig JSON: tas bort nedan
  }
  clearLayout(storage)
  return null
}

export function saveLayout(storage: Storage | undefined, layout: unknown): void {
  if (!storage || !isDockviewLayout(layout)) return
  const value: StoredLayout = { version: LAYOUT_VERSION, savedAt: new Date().toISOString(), layout }
  try {
    storage.setItem(LAYOUT_KEY, JSON.stringify(value))
  } catch {
    // full eller avstängd lagring: layouten sparas inte, men terminalen fungerar
  }
}

export function clearLayout(storage: Storage | undefined): void {
  try {
    storage?.removeItem(LAYOUT_KEY)
  } catch {
    // ignoreras
  }
}

/** Lagringen i webbläsaren, eller undefined om den inte går att nå. */
export function browserStorage(): Storage | undefined {
  try {
    return globalThis.localStorage ?? undefined
  } catch {
    return undefined
  }
}
