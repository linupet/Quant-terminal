import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { EngineComparison, HoldoutOut, StrategyOut, WalkForwardDetailOut } from '../api/schema'
import { parseCommand, suggest } from '../command/commands'
import { runCommand } from '../command/runCommand'
import {
  defaultWalkForwardConfig,
  parseWalkForwardConfig,
  walkForwardSchema,
} from '../lab/walkforwardConfig'
import type { WorkspaceApi } from '../workspace/types'
import { EngineCheck } from './EngineCheck'
import { HoldoutStatus } from './HoldoutStatus'
import WalkForwardPanel from './WalkForwardPanel'

const MOMENTUM: StrategyOut = {
  name: 'momentum',
  description: 'De N bolag med högst avkastning',
  allow_short: false,
  params: [
    { name: 'lookback', type: 'int', default: 252, description: 'Mätperiod', minimum: 22,
      maximum: 1000, choices: [] },
    { name: 'top_n', type: 'int', default: 5, description: 'Antal bolag', minimum: 1,
      maximum: 50, choices: [] },
  ], // prettier-ignore
}

const WF: WalkForwardDetailOut = {
  id: '20261229T200000Z-aaaaaa',
  created_at: '2026-12-29T20:00:00Z',
  strategy: 'momentum',
  snapshot: '20261226T153102Z-085715',
  windows: 2,
  train_months: 36,
  test_months: 12,
  anchored: false,
  select_by: 'sharpe',
  sharpe: 1.1,
  cagr: 0.2,
  efficiency: 0.42,
  distinct_params: 2,
  warnings: [
    'effektiviteten är 0.42: utanför urvalet blev Sharpe mindre än hälften av träningens.',
  ],
  grid: { lookback: [126, 252], top_n: [5] },
  universe: 'us_semiconductors',
  start: null,
  end: '2024-12-31',
  benchmark: 'SMH',
  train_sharpe_mean: 2.6,
  metrics: {
    days: 504, start: '2023-01-03', end: '2024-12-31', total_return: 0.44, cagr: 0.2,
    volatility: 0.3, sharpe: 1.1, sortino: 1.5, max_drawdown: -0.22, max_drawdown_days: 80,
    calmar: 0.9, turnover_per_year: 6, costs_per_year: 0.004, win_rate: 0.53, benchmark: 'SMH',
    beta: 1, alpha: 0.02, tracking_error: 0.1, information_ratio: 0.2, notes: [],
  }, // prettier-ignore
  window_results: [
    { index: 0, train_start: '2020-01-03', train_end: '2022-12-31', test_start: '2023-01-01',
      test_end: '2023-12-31', params: { lookback: 252, top_n: 5 }, variants: 2, failed: 0,
      train_sharpe: 2.4, train_cagr: 0.5, test_sharpe: 1.6, test_total_return: 0.3,
      test_max_drawdown: -0.12, test_days: 250 },
    { index: 1, train_start: '2021-01-01', train_end: '2023-12-31', test_start: '2024-01-01',
      test_end: '2024-12-31', params: { lookback: 126, top_n: 5 }, variants: 2, failed: 0,
      train_sharpe: 2.8, train_cagr: 0.6, test_sharpe: 0.6, test_total_return: 0.11,
      test_max_drawdown: -0.22, test_days: 252 },
  ], // prettier-ignore
  equity: [
    { day: '2023-01-03', equity: 1, drawdown: 0, window: 0 },
    { day: '2024-12-31', equity: 1.44, drawdown: -0.05, window: 1 },
  ],
  benchmark_equity: [
    { day: '2023-01-03', equity: 1 },
    { day: '2024-12-31', equity: 1.3 },
  ],
  seconds: 11.2,
  workers: 2,
  variants_tested_total: 30,
  code_hash: 'c'.repeat(64),
  engine_hash: 'e'.repeat(64),
  git_commit: null,
}

function holdout(looks: number): HoldoutOut {
  return {
    start: '2025-01-01',
    last_development_day: '2024-12-31',
    looks: [],
    looks_by_strategy: looks ? { momentum: looks } : {},
    warnings: [],
  }
}

const CHECK: EngineComparison = {
  run_id: '20261229T200000Z-bbbbbb',
  base: {
    engine: 'vectorized',
    total_return: 0.5,
    cagr: 0.2,
    sharpe: 1,
    costs: 0.03,
    turnover: 40,
  },
  other: {
    engine: 'nautilus',
    total_return: 0.49,
    cagr: 0.199,
    sharpe: 1,
    costs: 0.03,
    turnover: 40,
  },
  days: 500,
  correlation: 0.99999,
  max_equity_difference: 0.004,
  cagr_difference: -0.001,
  cost_difference: 0,
  capital: 1_000_000,
  nautilus_version: '1.231.0',
  ok: true,
  problems: [],
  causes: [],
  warnings: [],
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('inställningar och kommandon', () => {
  it('walk-forward har fönster utöver svepets rutnät', () => {
    const config = defaultWalkForwardConfig(MOMENTUM)
    expect(config).toMatchObject({ train_months: 36, test_months: 12, select_by: 'sharpe' })
    expect(Object.keys(config.grid)).toEqual(['lookback', 'top_n'])
    const props = walkForwardSchema(MOMENTUM).properties as Record<string, unknown>
    expect(props).toHaveProperty('train_months')
    expect(props).toHaveProperty('grid')
  })

  it('fel i fönstren förklaras', () => {
    const base = { grid: { top_n: [3, 5] } }
    expect(parseWalkForwardConfig(JSON.stringify(base))).toMatchObject({ ok: true, variants: 2 })
    expect(parseWalkForwardConfig(JSON.stringify({ ...base, train_months: 0 }))).toEqual({
      ok: false,
      error: '"train_months" ska vara ett heltal, minst 1',
    })
    expect(parseWalkForwardConfig(JSON.stringify({ ...base, select_by: 'volym' }))).toMatchObject({
      ok: false,
    })
  })

  it('WF öppnar walk-forward, med förslag på strategier', () => {
    const ctx = { tickers: [], strategies: ['momentum'] }
    expect(parseCommand('wf momentum', ctx)).toEqual({
      ok: true,
      command: { kind: 'walkforward', strategy: 'momentum' },
    })
    expect(parseCommand('WF', ctx)).toEqual({ ok: true, command: { kind: 'walkforward' } })
    expect(parseCommand('WF okand', ctx)).toMatchObject({ ok: false })
    expect(suggest('WF m', ctx)[0]).toMatchObject({ value: 'WF momentum', detail: 'Walk-forward' })
    const workspace: WorkspaceApi = { openPanel: vi.fn(), resetLayout: vi.fn() }
    runCommand({ kind: 'walkforward', strategy: 'momentum' }, workspace)
    expect(workspace.openPanel).toHaveBeenCalledWith('walkforward', { strategy: 'momentum' })
  })
})

describe('testperiodens status', () => {
  it('orörd testperiod', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json(holdout(0))),
    )
    render(<HoldoutStatus strategy="momentum" />)
    expect(await screen.findByText('testperioden från 2025-01-01 är orörd')).toHaveClass('muted')
  })

  it('varnar efter mer än en titt', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json(holdout(3))),
    )
    render(<HoldoutStatus strategy="momentum" />)
    const status = await screen.findByText(/3 tittar/)
    expect(status).toHaveClass('status-warn')
    expect(status).toHaveAttribute('title', expect.stringContaining('inte längre ett oberoende'))
  })

  it('ett oväntat svar ger ingen rad', async () => {
    const fetchFn = vi.fn(async () => Response.json({ detail: 'nej' }, { status: 503 }))
    vi.stubGlobal('fetch', fetchFn)
    const { container } = render(<HoldoutStatus strategy="momentum" />)
    await waitFor(() => expect(fetchFn).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })
})

describe('motorjämförelsen', () => {
  it('visar en sparad jämförelse', () => {
    render(<EngineCheck runId={CHECK.run_id} saved={CHECK} />)
    const table = screen.getByRole('table', { name: 'Motorjämförelse' })
    expect(within(table).getByText('NAUTILUS')).toBeInTheDocument()
    expect(screen.getByText(/Inom gränserna/)).toHaveClass('up')
    expect(screen.getByRole('button', { name: 'JÄMFÖR IGEN' })).toBeEnabled()
  })

  it('kör jämförelsen och visar varning med orsaker', async () => {
    const bad = { ...CHECK, ok: false, problems: ['korrelationen är 0.9'], causes: ['Hela aktier'] }
    const fetchFn = vi.fn(async () => Response.json(bad))
    vi.stubGlobal('fetch', fetchFn)
    render(<EngineCheck runId={CHECK.run_id} saved={null} />)
    await userEvent.click(screen.getByRole('button', { name: 'JÄMFÖR MOTORER' }))
    expect(await screen.findByText('korrelationen är 0.9')).toBeInTheDocument()
    expect(screen.getByText('Hela aktier')).toBeInTheDocument()
    const [url, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe(`/api/backtests/${CHECK.run_id}/engine-check`)
    expect(init.method).toBe('POST')
  })

  it('förklarar när NautilusTrader saknas', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ detail: 'saknas' }, { status: 503 })),
    )
    render(<EngineCheck runId={CHECK.run_id} saved={null} />)
    await userEvent.click(screen.getByRole('button', { name: 'JÄMFÖR MOTORER' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Docker-avbilden')
  })
})

function wfBackend(sent: string[]) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input).split('?')[0]!
      sent.push(`${init?.method ?? 'GET'} ${url}`)
      if (url === '/api/backtests/strategies') return Response.json([MOMENTUM])
      if (url === '/api/backtests/holdout') return Response.json(holdout(1))
      if (url === '/api/walkforwards' && init?.method === 'POST') {
        return Response.json(
          { id: 'b'.repeat(32), strategy: 'momentum', status: 'running', done: 0, total: 6,
            started_at: '', finished_at: null, walkforward_id: null, error: null },
          { status: 202 },
        ) // prettier-ignore
      }
      if (url === '/api/walkforwards') return Response.json([])
      if (url === `/api/walkforwards/${WF.id}`) return Response.json(WF)
      return Response.json({ detail: 'saknas' }, { status: 404 })
    }),
  )
}

function fakeSocket() {
  const urls: string[] = []
  class FakeWebSocket {
    onmessage: ((e: { data: string }) => void) | null = null
    onerror: (() => void) | null = null
    onclose: (() => void) | null = null
    constructor(url: string) {
      urls.push(url)
      setTimeout(() => {
        for (const msg of [
          { type: 'progress', id: 'b'.repeat(32), status: 'running', done: 3, total: 6 },
          { type: 'done', walkforward_id: WF.id },
        ]) {
          this.onmessage?.({ data: JSON.stringify(msg) })
        }
      }, 10)
    }
    close() {}
  }
  vi.stubGlobal('WebSocket', FakeWebSocket)
  return urls
}

describe('walk-forward-panelen', () => {
  it('kör med förlopp över WebSocket och visar fönstren', async () => {
    const sent: string[] = []
    wfBackend(sent)
    const urls = fakeSocket()
    render(
      <div style={{ width: 1400, height: 800 }}>
        <WalkForwardPanel strategy="momentum" />
      </div>,
    )
    expect(await screen.findByText(/Ingen walk-forward för momentum/)).toBeInTheDocument()
    expect(await screen.findByText('testperioden från 2025-01-01: 1 titt')).toBeInTheDocument()
    expect(screen.getByText('9 varianter per fönster')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'KÖR WALK-FORWARD' }))
    const table = await screen.findByRole('table', { name: 'Fönster' })
    expect(urls[0]).toMatch(/\/api\/ws\/walkforwards\/b{32}$/)
    expect(sent).toContain('POST /api/walkforwards')
    const rows = within(table).getAllByRole('row').slice(1)
    expect(rows).toHaveLength(2)
    expect(rows[1]).toHaveTextContent('lookback=126') // bara parametern som varierar
    expect(rows[1]).not.toHaveTextContent('top_n')
    expect(screen.getByText(/effektivitet 0,42/)).toHaveClass('status-warn')
    expect(screen.getByText(/effektiviteten är 0.42/)).toHaveClass('status-warn')
  })
})
