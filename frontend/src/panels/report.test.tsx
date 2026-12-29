import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Report, RunDetailOut } from '../api/schema'
import { parseCommand } from '../command/commands'
import { runCommand } from '../command/runCommand'
import type { WorkspaceApi } from '../workspace/types'
import { WorkspaceContext } from '../workspace/WorkspaceContext'
import { ReportPanel } from './ReportPanel'
import { RunPanel } from './RunPanel'
import {
  contrast,
  HEAT_MAX_ALPHA,
  heatColor,
  heatRgb,
  monthGrid,
  rollingLines,
  TEXT,
} from './report'

const ID = '20261226T193306Z-ed7db9'

const REPORT: Report = {
  start: '2025-11-03',
  end: '2026-02-27',
  benchmark: 'SMH',
  gross_return: 0.12,
  net_return: 0.11,
  cost_drag: 0.01,
  monthly: [
    { year: 2025, month: 11, strategy: 0.04, benchmark: 0.03, days: 20 },
    { year: 2025, month: 12, strategy: -0.025, benchmark: -0.01, days: 21 },
    { year: 2026, month: 1, strategy: 0.06, benchmark: 0.02, days: 20 },
    { year: 2026, month: 2, strategy: 0.03, benchmark: null, days: 19 },
  ],
  yearly: [
    { year: 2025, month: null, strategy: 0.014, benchmark: 0.0197, days: 41 },
    { year: 2026, month: null, strategy: 0.0918, benchmark: 0.02, days: 39 },
  ],
  rolling: [
    { day: '2026-02-26', sharpe_6m: null, sharpe_12m: null, volatility_6m: null,
      volatility_12m: null, beta_6m: null, beta_12m: null },
    { day: '2026-02-27', sharpe_6m: 1.4, sharpe_12m: null, volatility_6m: 0.3,
      volatility_12m: null, beta_6m: 1.1, beta_12m: null },
  ], // prettier-ignore
  drawdowns: [
    { peak: '2025-11-28', trough: '2025-12-19', recovery: '2026-01-14', depth: -0.081,
      days_to_trough: 15, days_to_recovery: 16, days: 31 },
    { peak: '2026-02-10', trough: '2026-02-20', recovery: null, depth: -0.03,
      days_to_trough: 8, days_to_recovery: null, days: 13 },
  ], // prettier-ignore
  contributions: [
    { ticker: 'NVDA', contribution: 0.08, average_weight: 0.25, days_held: 60 },
    { ticker: 'AMD', contribution: -0.01, average_weight: 0.2, days_held: 30 },
  ],
  positions: [
    { ticker: 'NVDA', side: 'lång', entry: '2025-11-03', exit: null, days: 80,
      average_weight: 0.25, price_return: 0.3, contribution: 0.08 },
  ], // prettier-ignore
  rebalances: [{ day: '2025-11-03', trades: 2, turnover: 1, cost: 0.0006 }],
  trades: [
    { day: '2025-11-03', ticker: 'NVDA', from_weight: 0, to_weight: 0.5, traded: 0.5,
      cost: 0.0003, price: 180.5 },
  ], // prettier-ignore
  notes: [],
  significance: {
    observations: 80,
    sharpe: 1.9,
    skewness: -0.4,
    kurtosis: 4.2,
    psr: 0.97,
    trials: 12,
    trial_sharpe_std: 0.5,
    expected_max_sharpe: 1.2,
    dsr: 0.71,
    min_track_record_days: 400,
    min_track_record_years: 1.59,
    verdict: 'Säkert över noll (97 %), men inte efter 12 prövade varianter.',
    notes: [],
  },
}

function detail(): RunDetailOut {
  return {
    id: ID,
    created_at: '2026-12-26T19:33:06Z',
    status: 'done',
    strategy: 'momentum',
    params: { lookback: 252, top_n: 5 },
    universe: 'us_semiconductors',
    snapshot: '20261226T153102Z-085715',
    sharpe: 1.9,
    cagr: 0.4,
    total_return: 0.11,
    max_drawdown: -0.081,
    error: null,
    finished_at: '2026-12-26T19:33:07Z',
    start: '2025-11-03',
    end: null,
    warmup: true,
    holdout: false,
    engine: 'vectorized',
    capital: null,
    benchmark: 'SMH',
    engine_config: {
      delay_days: 1,
      commission_bps: 1,
      slippage_bps: 5,
      max_gross: 1,
      allow_short: false,
    },
    git_commit: null,
    code_hash: 'c'.repeat(64),
    engine_hash: 'e'.repeat(64),
    metrics: null,
    warnings: [],
    equity: [
      { day: '2025-11-03', equity: 1, drawdown: 0 },
      { day: '2026-02-27', equity: 1.11, drawdown: 0 },
    ],
    benchmark_equity: [
      { day: '2025-11-03', equity: 1 },
      { day: '2026-02-27', equity: 1.04 },
    ],
    holdings: [],
    trades: 1,
  }
}

function backend() {
  const fetchFn = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    return Response.json(url.endsWith('/report') ? REPORT : detail())
  })
  vi.stubGlobal('fetch', fetchFn)
  return fetchFn
}

afterEach(() => {
  vi.unstubAllGlobals()
  document.getElementById('print-root')?.remove()
})

describe('hjälpfunktioner', () => {
  it('år gånger månader med tomma månader', () => {
    const rows = monthGrid(REPORT)
    expect(rows.map((r) => r.year)).toEqual([2025, 2026])
    expect(rows[0]!.months.slice(9)).toEqual([null, 0.04, -0.025])
    expect(rows[1]!.months.slice(0, 3)).toEqual([0.06, 0.03, null])
    expect(rows[1]!.total).toBe(0.0918)
  })

  it('färgskalan: noll och saknat är bakgrund, tecknet ger färgen', () => {
    expect(heatRgb(null, 0.1)).toEqual(heatRgb(0, 0.1))
    const [r1, g1] = heatRgb(0.05, 0.1)
    expect(g1).toBeGreaterThan(r1)
    const [r2, g2] = heatRgb(-0.05, 0.1)
    expect(r2).toBeGreaterThan(g2)
    expect(heatColor(1, 0.1)).toBe(heatColor(5, 0.1)) // full färg tar slut vid skalan
  })

  it('texten har minst 4,5:1 i kontrast även i de starkaste cellerna', () => {
    expect(HEAT_MAX_ALPHA).toBeGreaterThan(0.3) // färgen syns
    for (const value of [1, -1, 0.05, -0.05, 0]) {
      expect(contrast(TEXT, heatRgb(value, 0.1))).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('rullande Sharpe hoppar över dagar utan fullt fönster', () => {
    const { short, long } = rollingLines(REPORT.rolling)
    expect(short).toEqual([{ time: '2026-02-27', value: 1.4 }])
    expect(long).toEqual([])
  })
})

describe('kommandot', () => {
  it('REPORT och RAPPORT öppnar rapporten', () => {
    const ctx = { tickers: [], strategies: [] }
    for (const word of ['REPORT', 'rapport']) {
      const parsed = parseCommand(`${word} ${ID.toLowerCase()}`, ctx)
      expect(parsed).toEqual({ ok: true, command: { kind: 'report', id: ID } })
    }
    expect(parseCommand('REPORT', ctx)).toMatchObject({ ok: false })
    const workspace: WorkspaceApi = { openPanel: vi.fn(), resetLayout: vi.fn() }
    expect(runCommand({ kind: 'report', id: ID }, workspace)).toBe(`Rapport ${ID}`)
    expect(workspace.openPanel).toHaveBeenCalledWith('report', { id: ID })
  })

  it('körningen har en knapp till rapporten', async () => {
    backend()
    const workspace: WorkspaceApi = { openPanel: vi.fn(), resetLayout: vi.fn() }
    render(
      <WorkspaceContext.Provider value={workspace}>
        <RunPanel id={ID} />
      </WorkspaceContext.Provider>,
    )
    await userEvent.click(await screen.findByRole('button', { name: 'RAPPORT' }))
    expect(workspace.openPanel).toHaveBeenCalledWith('report', { id: ID })
  })
})

describe('panelen', () => {
  it('visar värmekartan med värden som text, drawdowns, säkerhet och bidrag', async () => {
    backend()
    render(<ReportPanel id={ID} />)
    const heatmaps = await screen.findAllByRole('table', { name: 'Avkastning per månad' })
    const heatmap = heatmaps[0]!
    expect(within(heatmap).getByText('+6,0 %')).toBeInTheDocument()
    expect(within(heatmap).getByText('−2,5 %')).toBeInTheDocument()
    expect(within(heatmap).getAllByRole('columnheader').at(-1)).toHaveTextContent('SMH')
    expect(screen.getAllByText(/men inte efter 12 prövade varianter/)[0]).toHaveClass('status-warn')
    expect(screen.getAllByText('ej än')[0]).toBeInTheDocument()
    expect(screen.getAllByText('NVDA').length).toBeGreaterThan(0)
    expect(screen.getByRole('button', { name: /POSITIONER \(1\)/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
  })

  it('utskriften finns direkt, med grafer i SVG', async () => {
    backend()
    render(<ReportPanel id={ID} />)
    await screen.findAllByRole('table', { name: 'Avkastning per månad' })
    const root = document.getElementById('print-root')!
    expect(root).not.toBeNull()
    expect(within(root).getByRole('heading', { level: 1 })).toHaveTextContent(`Rapport ${ID}`)
    expect(
      within(root).getByRole('img', { name: 'Kapitalkurva' }).querySelectorAll('polyline'),
    ).toHaveLength(2)
    expect(within(root).getByRole('table', { name: 'Avkastning per månad' })).toBeInTheDocument()
  })

  it('bara den senast använda rapporten skrivs ut', async () => {
    backend()
    const { unmount } = render(<ReportPanel id={ID} />)
    render(<ReportPanel id={ID} />)
    await waitFor(() =>
      expect(document.querySelectorAll('#print-root .print-report')).toHaveLength(1),
    )
    unmount()
    await waitFor(() =>
      expect(document.querySelectorAll('#print-root .print-report')).toHaveLength(1),
    )
  })

  it('fel från servern visas', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ detail: 'körningen är inte klar' }, { status: 409 })),
    )
    render(<ReportPanel id={ID} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('inte klar')
  })
})
