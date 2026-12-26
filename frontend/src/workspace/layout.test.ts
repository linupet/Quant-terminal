import { describe, expect, it } from 'vitest'
import { clearLayout, LAYOUT_KEY, LAYOUT_VERSION, loadLayout, saveLayout } from './layout'
import { panelId } from './types'

function memoryStorage(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial))
  return {
    data,
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
    removeItem: (k: string) => void data.delete(k),
  }
}

const LAYOUT = { grid: { root: {} }, panels: { watchlist: { id: 'watchlist' } } }

describe('sparad layout', () => {
  it('sparar och läser tillbaka', () => {
    const s = memoryStorage()
    saveLayout(s, LAYOUT)
    const stored = JSON.parse(s.data.get(LAYOUT_KEY)!)
    expect(stored.version).toBe(LAYOUT_VERSION)
    expect(loadLayout(s)).toEqual(LAYOUT)
  })

  it('saknas: null', () => {
    expect(loadLayout(memoryStorage())).toBeNull()
    expect(loadLayout(undefined)).toBeNull()
  })

  it.each([
    ['ogiltig JSON', '{inte json'],
    ['gammal version', JSON.stringify({ version: 0, layout: LAYOUT })],
    ['utan paneler', JSON.stringify({ version: LAYOUT_VERSION, layout: { grid: {}, panels: {} } })],
    ['fel form', JSON.stringify({ version: LAYOUT_VERSION, layout: [1, 2, 3] })],
    ['inget objekt', JSON.stringify('hej')],
  ])('%s kastas och ger standardlayouten', (_, raw) => {
    const s = memoryStorage({ [LAYOUT_KEY]: raw })
    expect(loadLayout(s)).toBeNull()
    expect(s.data.has(LAYOUT_KEY)).toBe(false)
  })

  it('en ogiltig layout sparas aldrig', () => {
    const s = memoryStorage()
    saveLayout(s, { grid: {} })
    expect(s.data.size).toBe(0)
  })

  it('avstängd eller full lagring kraschar inte', () => {
    const broken = {
      getItem: () => {
        throw new Error('SecurityError')
      },
      setItem: () => {
        throw new Error('QuotaExceededError')
      },
      removeItem: () => {
        throw new Error('SecurityError')
      },
    }
    expect(loadLayout(broken)).toBeNull()
    expect(() => saveLayout(broken, LAYOUT)).not.toThrow()
    expect(() => clearLayout(broken)).not.toThrow()
  })
})

describe('panel-id', () => {
  it('en panel per ticker och körning, annars en per typ', () => {
    expect(panelId('chart', { ticker: 'NVDA' })).toBe('chart:NVDA')
    expect(panelId('run', { id: '20261226T153102Z-085715' })).toBe('run:20261226T153102Z-085715')
    expect(panelId('watchlist', {})).toBe('watchlist')
    expect(panelId('status')).toBe('status')
  })
})
