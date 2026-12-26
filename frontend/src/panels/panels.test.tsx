import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { QuoteOut, QuotesOut, StatusOut } from '../api/schema'
import type { WorkspaceApi } from '../workspace/types'
import { WorkspaceContext } from '../workspace/WorkspaceContext'
import { DataStatusPanel } from './DataStatusPanel'
import { COLUMNS, formatVolume } from './watchlist'
import { WatchlistPanel } from './WatchlistPanel'

function quote(over: Partial<QuoteOut>): QuoteOut {
  return {
    ticker: 'NVDA',
    name: 'NVIDIA Corporation',
    group: 'bolag',
    last_day: '2026-12-24',
    last: 140.12,
    change_1d: 0.0123,
    ret_1m: -0.05,
    ret_3m: 0.1,
    ret_1y: 0.8,
    ret_ytd: 0.75,
    high_52w: 150,
    low_52w: 80,
    from_high_52w: -0.066,
    volume_20d: 12_345_678,
    stale: false,
    ...over,
  }
}

const QUOTES: QuotesOut = {
  snapshot: '20261226T153102Z-085715',
  universe: 'us_semiconductors',
  as_of: '2026-12-24',
  quotes: [
    quote({}),
    quote({ ticker: 'AMD', name: 'Advanced Micro Devices', change_1d: -0.02 }),
    quote({ ticker: 'SMH', name: 'VanEck Semiconductor ETF', group: 'bransch' }),
    quote({ ticker: 'OLD', name: 'Gammal', last_day: '2026-12-01', stale: true }),
  ],
  missing: ['ALAB'],
}

function backend(routes: Record<string, unknown>) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input).split('?')[0]!
      return path in routes
        ? Response.json(routes[path])
        : Response.json({ detail: 'saknas' }, { status: 404 })
    }),
  )
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('bevakningslistans kolumner', () => {
  it('volym i miljoner och tusental', () => {
    expect(formatVolume(12_345_678)).toBe('12,3\u00a0M')
    expect(formatVolume(4_500)).toBe('4,5\u00a0k')
    expect(formatVolume(12)).toBe('12')
    expect(formatVolume(null)).toBe('–')
  })

  it('avkastning med tecken och färg', () => {
    const col = COLUMNS.find((c) => c.field === 'change_1d')!
    const fmt = col.valueFormatter as (p: { value: number | null }) => string
    const cls = col.cellClass as (p: { value: number | null }) => string
    expect(fmt({ value: 0.0123 })).toBe('+1,2\u00a0%')
    expect(cls({ value: 0.0123 })).toBe('up')
    expect(cls({ value: -0.01 })).toBe('down')
    expect(fmt({ value: null })).toBe('–')
  })

  it('en gammal dag markeras', () => {
    const col = COLUMNS.find((c) => c.field === 'last_day')!
    const cls = col.cellClass as (p: { data?: QuoteOut }) => string
    expect(cls({ data: quote({ stale: true }) })).toBe('status-warn')
    expect(cls({ data: quote({}) })).toBe('muted')
  })
})

describe('bevakningslistan', () => {
  function setup() {
    const workspace: WorkspaceApi = { openPanel: vi.fn(), resetLayout: vi.fn() }
    backend({ '/api/data/quotes': QUOTES })
    render(
      <WorkspaceContext.Provider value={workspace}>
        <div style={{ height: 600, width: 1200 }}>
          <WatchlistPanel />
        </div>
      </WorkspaceContext.Provider>,
    )
    return { workspace, user: userEvent.setup() }
  }

  it('visar raderna, saknade tickers och klick öppnar grafen', async () => {
    const { workspace, user } = setup()
    // jsdom saknar layout, så AG Grid ritar bara de första kolumnerna: sök på ticker.
    expect(await screen.findByText('NVDA')).toBeInTheDocument()
    expect(screen.getByText('4 st · t.o.m. 2026-12-24')).toBeInTheDocument()
    expect(screen.getByText('Saknar data för: ALAB')).toBeInTheDocument()
    await user.click(screen.getByText('AMD'))
    expect(workspace.openPanel).toHaveBeenCalledWith('chart', { ticker: 'AMD' })
  })

  it('filtrerar på typ', async () => {
    const { user } = setup()
    await screen.findByText('NVDA')
    await user.click(screen.getByRole('button', { name: 'BRANSCH' }))
    await waitFor(() => expect(screen.queryByText('NVDA')).not.toBeInTheDocument())
    expect(screen.getByText('SMH')).toBeInTheDocument()
    expect(screen.getByText('1 st · t.o.m. 2026-12-24')).toBeInTheDocument()
  })

  it('tom datasjö ger serverns förklaring', async () => {
    backend({})
    render(<WatchlistPanel />)
    expect(await screen.findByRole('alert')).toHaveTextContent('saknas')
  })
})

describe('datastatus', () => {
  const STATUS: StatusOut = {
    current: {
      id: '20261226T153102Z-085715',
      created_at: '2026-12-26T15:31:02Z',
      rows: 259009,
      tickers: ['NVDA', 'AMD'],
      first_day: '1972-06-01',
      last_day: '2026-12-24',
      current: true,
      quality: 'gul',
    },
    sync: null,
    budget: [{ source: 'tiingo', hour_used: 38, hour_budget: 40, day_used: 100, day_budget: 800 }],
  }

  it('visar version, budget, kvalitetsfynd och versioner', async () => {
    backend({
      '/api/data/status': STATUS,
      '/api/data/snapshots': [
        STATUS.current,
        { ...STATUS.current, id: '20261221T213405Z-2def37', current: false, quality: 'grön' },
      ],
      '/api/data/quality/20261226T153102Z-085715': {
        snapshot: '20261226T153102Z-085715',
        status: 'gul',
        rows: 259009,
        tickers: 37,
        findings: [
          {
            check: 'extrem_avkastning',
            severity: 'gul',
            ticker: 'AMD',
            message: 'Dagsrörelse över 40 %',
            days: ['2016-04-22'],
            count: 1,
          },
        ],
      },
    })
    render(<DataStatusPanel />)
    expect(await screen.findAllByText('259 009')).toHaveLength(3) // aktuell version och två rader i versionstabellen
    expect(screen.getByText('1972-06-01 till 2026-12-24')).toBeInTheDocument()
    expect(screen.getByText('Ingen synk har körts än.')).toBeInTheDocument()
    const meters = screen.getAllByRole('meter')
    expect(meters[0]).toHaveClass('meter-warn') // 38 av 40 senaste timmen
    expect(await screen.findByText('Dagsrörelse över 40 %')).toBeInTheDocument()
    const versions = await screen.findByText('20261221T213405Z-2def37')
    expect(within(versions.closest('tr')!).getByText('GRÖN')).toHaveClass('status-ok')
    expect(screen.getByText('20261226T153102Z-085715 ◀')).toBeInTheDocument()
  })

  it('tom datasjö förklarar hur man synkar', async () => {
    backend({ '/api/data/status': { ...STATUS, current: null }, '/api/data/snapshots': [] })
    render(<DataStatusPanel />)
    expect(await screen.findByText(/Datasjön är tom/)).toHaveTextContent('qt data sync')
  })
})
