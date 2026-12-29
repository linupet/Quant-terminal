import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/client'
import type { RunDetailOut, RunSummaryOut, StrategyOut } from '../api/schema'
import { mockCharts } from '../test/lightweightChartsMock'
import type { WorkspaceApi } from '../workspace/types'
import { WorkspaceContext } from '../workspace/WorkspaceContext'
import { BacktestPanel } from './BacktestPanel'
import { ComparePanel } from './ComparePanel'
import { RunPanel } from './RunPanel'
import { RunsPanel } from './RunsPanel'
import {
  buildRequest,
  DEFAULT_ENGINE,
  defaultParams,
  fieldErrors,
  formatMetric,
  paramSummary,
} from './runs'

const STRATEGIES: StrategyOut[] = [
  {
    name: 'momentum',
    description: 'De N bolag med högst avkastning',
    allow_short: false,
    params: [
      {
        name: 'lookback',
        type: 'int',
        default: 252,
        description: 'Mätperiod',
        minimum: 22,
        maximum: 1000,
        choices: [],
      },
      {
        name: 'top_n',
        type: 'int',
        default: 5,
        description: 'Antal bolag',
        minimum: 1,
        maximum: 50,
        choices: [],
      },
    ],
  },
  {
    name: 'relativ_styrka',
    description: 'Branschen eller kassa',
    allow_short: false,
    params: [
      {
        name: 'mode',
        type: 'str',
        default: 'relativ',
        description: 'Läge',
        minimum: null,
        maximum: null,
        choices: ['relativ', 'absolut'],
      },
      {
        name: 'band',
        type: 'float',
        default: 0,
        description: 'Band',
        minimum: 0,
        maximum: 0.5,
        choices: [],
      },
    ],
  },
  {
    name: 'parhandel',
    description: 'Z-värde',
    allow_short: true,
    params: [
      {
        name: 'a',
        type: 'str',
        default: 'AMAT',
        description: 'Första',
        minimum: null,
        maximum: null,
        choices: [],
      },
    ],
  },
]

const METRICS = {
  days: 252,
  start: '2026-01-02',
  end: '2026-12-24',
  total_return: 0.25,
  cagr: 0.25,
  volatility: 0.3,
  sharpe: 0.9,
  sortino: 1.2,
  max_drawdown: -0.2,
  max_drawdown_days: 40,
  calmar: 1.25,
  turnover_per_year: 4.5,
  costs_per_year: 0.0027,
  win_rate: 0.52,
  benchmark: 'SMH',
  beta: 1.1,
  alpha: 0.05,
  tracking_error: 0.15,
  information_ratio: 0.4,
  notes: ['kortare än ett år'],
}

function detail(id: string, over: Partial<RunDetailOut> = {}): RunDetailOut {
  return {
    id,
    created_at: '2026-12-26T19:33:06Z',
    status: 'done',
    strategy: 'momentum',
    params: { lookback: 252, top_n: 5 },
    universe: 'us_semiconductors',
    snapshot: '20261226T153102Z-085715',
    sharpe: 0.9,
    cagr: 0.25,
    total_return: 0.25,
    max_drawdown: -0.2,
    error: null,
    finished_at: '2026-12-26T19:33:07Z',
    start: '2010-01-01',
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
    git_commit: 'a'.repeat(40), // påhittad commit
    code_hash: 'c'.repeat(64),
    engine_hash: 'e'.repeat(64),
    metrics: METRICS,
    warnings: ['Överlevnadsbias: universumet bygger på dagens beståndsdelar'],
    equity: [
      { day: '2026-01-02', equity: 1, drawdown: 0 },
      { day: '2026-01-05', equity: 1.1, drawdown: 0 },
    ],
    benchmark_equity: [
      { day: '2026-01-02', equity: 1 },
      { day: '2026-01-05', equity: 1.05 },
    ],
    holdings: [
      { ticker: 'NVDA', weight: 0.2 },
      { ticker: 'AMD', weight: 0.2 },
    ],
    trades: 120,
    ...over,
  }
}

type Handler = (url: string, init?: RequestInit) => Response

function backend(handler: Handler) {
  const fetchFn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
    handler(String(input), init),
  )
  vi.stubGlobal('fetch', fetchFn)
  return fetchFn
}

function withWorkspace(ui: React.ReactElement) {
  const workspace: WorkspaceApi = { openPanel: vi.fn(), resetLayout: vi.fn() }
  const result = render(
    <WorkspaceContext.Provider value={workspace}>{ui}</WorkspaceContext.Provider>,
  )
  return { workspace, ...result }
}

beforeEach(() => {
  mockCharts.length = 0
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('hjälpfunktioner', () => {
  it('parametrar i kort form', () => {
    expect(paramSummary({ lookback: 252, top_n: 5, mode: 'relativ' })).toBe(
      'lookback=252 top_n=5 mode=relativ',
    )
  })

  it('formuläret blir en begäran med rätt typer', () => {
    const momentum = STRATEGIES[0]!
    const req = buildRequest(
      momentum,
      { lookback: '126', top_n: 'fem' },
      { ...DEFAULT_ENGINE, start: '2010-01-01', commission_bps: '2,5', benchmark: ' smh ' },
    )
    expect(req).toEqual({
      strategy: 'momentum',
      params: { lookback: 126, top_n: 'fem' }, // ogiltigt tal skickas som text: servern förklarar
      start: '2010-01-01',
      end: null,
      delay_days: 1,
      commission_bps: 2.5,
      slippage_bps: 5,
      max_gross: 1,
      allow_short: false,
      benchmark: 'SMH',
    })
    expect(buildRequest(momentum, {}, { ...DEFAULT_ENGINE, benchmark: '' }).benchmark).toBeNull()
    expect(defaultParams(momentum)).toEqual({ lookback: '252', top_n: '5' })
  })

  it('fel fördelas på fälten', () => {
    const names = ['lookback', 'top_n']
    expect(
      fieldErrors(new ApiError(422, 'x', 'top_n: 0 är mindre än minsta tillåtna 1'), names),
    ).toEqual({
      fields: { top_n: '0 är mindre än minsta tillåtna 1' },
      general: [],
    })
    const pydantic = [
      { loc: ['body', 'delay_days'], msg: 'Input should be greater than or equal to 1' },
    ]
    expect(fieldErrors(new ApiError(422, 'x', pydantic), names).fields).toEqual({
      delay_days: 'Input should be greater than or equal to 1',
    })
    expect(
      fieldErrors(new ApiError(422, 'x', 'start måste vara före eller lika med end'), names).fields
        .start,
    ).toContain('start')
    expect(
      fieldErrors(
        new ApiError(409, 'x', 'datasjön har ingen godkänd version än. Kör: qt data sync'),
        names,
      ),
    ).toEqual({
      fields: {},
      general: ['datasjön har ingen godkänd version än. Kör: qt data sync'],
    })
    expect(fieldErrors(new TypeError('Failed to fetch'), names).general).toEqual([
      'Failed to fetch',
    ])
  })

  it('nyckeltal formateras efter typ', () => {
    expect(formatMetric({ key: 'cagr', label: '', kind: 'pct' }, 0.1234)).toBe('12,34\u00a0%')
    expect(formatMetric({ key: 'turnover_per_year', label: '', kind: 'times' }, 4.5)).toBe(
      '4,50\u00a0ggr',
    )
    expect(formatMetric({ key: 'max_drawdown_days', label: '', kind: 'int' }, 40)).toBe('40')
    expect(formatMetric({ key: 'sharpe', label: '', kind: 'num' }, null)).toBe('–')
  })
})

describe('formuläret för en ny backtest', () => {
  it('bygger fälten från strategin och kör med ändrade värden', async () => {
    const fetchFn = backend((url, init) => {
      if (url === '/api/backtests/strategies') return Response.json(STRATEGIES)
      if (url === '/api/backtests' && init?.method === 'POST')
        return Response.json(detail('20261226T193306Z-ed7db9'), { status: 201 })
      return Response.json({}, { status: 404 })
    })
    const { workspace } = withWorkspace(<BacktestPanel strategy="momentum" />)
    const user = userEvent.setup()
    const topN = await screen.findByLabelText('top_n')
    expect(topN).toHaveValue('5')
    expect(screen.getByText('Antal bolag (min 1, max 50)')).toBeInTheDocument()
    await user.clear(topN)
    await user.type(topN, '3')
    await user.type(screen.getByLabelText('Start'), '2010-01-01')
    await user.click(screen.getByRole('button', { name: 'KÖR BACKTEST' }))
    await waitFor(() =>
      expect(workspace.openPanel).toHaveBeenCalledWith('run', { id: '20261226T193306Z-ed7db9' }),
    )
    const post = fetchFn.mock.calls.find(([, init]) => init?.method === 'POST')!
    const body = JSON.parse(String(post[1]!.body))
    expect(body.params).toEqual({ lookback: 252, top_n: 3 })
    expect(body.start).toBe('2010-01-01')
  })

  it('serverns fel visas vid fältet det gäller', async () => {
    backend((url, init) => {
      if (url === '/api/backtests/strategies') return Response.json(STRATEGIES)
      if (init?.method === 'POST') {
        const body = JSON.parse(String(init.body))
        if (body.delay_days === 0) {
          return Response.json(
            {
              detail: [
                { loc: ['body', 'delay_days'], msg: 'Input should be greater than or equal to 1' },
              ],
            },
            { status: 422 },
          )
        }
        return Response.json({ detail: 'top_n: 0 är mindre än minsta tillåtna 1' }, { status: 422 })
      }
      return Response.json({}, { status: 404 })
    })
    withWorkspace(<BacktestPanel strategy="momentum" />)
    const user = userEvent.setup()
    const topN = await screen.findByLabelText('top_n')
    await user.clear(topN)
    await user.type(topN, '0')
    await user.click(screen.getByRole('button', { name: 'KÖR BACKTEST' }))
    expect(await screen.findByText('0 är mindre än minsta tillåtna 1')).toHaveClass('status-error')
    expect(topN).toHaveAttribute('aria-invalid', 'true')
    await user.clear(screen.getByLabelText('Fördröjning'))
    await user.type(screen.getByLabelText('Fördröjning'), '0')
    await user.click(screen.getByRole('button', { name: 'KÖR BACKTEST' }))
    expect(
      await screen.findByText('Input should be greater than or equal to 1'),
    ).toBeInTheDocument()
  })

  it('val, kryssrutor och blankning följer strategin', async () => {
    backend(() => Response.json(STRATEGIES))
    withWorkspace(<BacktestPanel />)
    const user = userEvent.setup()
    await user.selectOptions(await screen.findByLabelText('Strategi'), 'relativ_styrka')
    expect(screen.getByLabelText('mode')).toHaveDisplayValue('relativ')
    await user.selectOptions(screen.getByLabelText('Strategi'), 'parhandel')
    expect(screen.getByLabelText('Blankning')).toBeChecked()
  })

  it('kommandot BT byter strategi, men användarens eget val skrivs inte över', async () => {
    backend(() => Response.json(STRATEGIES))
    const workspace: WorkspaceApi = { openPanel: vi.fn(), resetLayout: vi.fn() }
    const ui = (strategy: string) => (
      <WorkspaceContext.Provider value={workspace}>
        <BacktestPanel strategy={strategy} />
      </WorkspaceContext.Provider>
    )
    const { rerender } = render(ui('momentum'))
    const user = userEvent.setup()
    await user.selectOptions(await screen.findByLabelText('Strategi'), 'relativ_styrka')
    rerender(ui('momentum')) // samma parameter: användarens val står kvar
    expect(screen.getByLabelText('Strategi')).toHaveValue('relativ_styrka')
    rerender(ui('parhandel')) // nytt kommando: byter
    expect(screen.getByLabelText('Strategi')).toHaveValue('parhandel')
  })
})

describe('körningar', () => {
  const SUMMARY: RunSummaryOut = {
    id: '20261226T193306Z-ed7db9',
    created_at: '2026-12-26T19:33:06Z',
    status: 'done',
    strategy: 'momentum',
    params: { lookback: 252, top_n: 5 },
    universe: 'us_semiconductors',
    snapshot: '20261226T153102Z-085715',
    sharpe: 0.65,
    cagr: 0.1925,
    total_return: 12319.64,
    max_drawdown: -0.7244,
    error: null,
  }

  it('listan visar körningar och klick öppnar detaljen', async () => {
    backend(() =>
      Response.json([
        SUMMARY,
        {
          ...SUMMARY,
          id: '20261226T193319Z-b63b3c',
          strategy: 'relativ_styrka',
          status: 'failed',
          error: 'BacktestError: x',
        },
      ]),
    )
    const { workspace } = withWorkspace(
      <div style={{ width: 1400, height: 600 }}>
        <RunsPanel />
      </div>,
    )
    expect(await screen.findByText('2 körningar')).toBeInTheDocument()
    await userEvent.click(await screen.findByText('relativ_styrka'))
    expect(workspace.openPanel).toHaveBeenCalledWith('run', { id: '20261226T193319Z-b63b3c' })
    expect(screen.getByRole('button', { name: /JÄMFÖR/ })).toBeDisabled()
  })

  it('tomt register förklarar hur man kör', async () => {
    backend(() => Response.json([]))
    withWorkspace(<RunsPanel />)
    expect(await screen.findByText(/Inga körningar än/)).toHaveTextContent('qt bt run momentum')
  })

  it('detaljen visar nyckeltal, referens, innehav och inställningar', async () => {
    backend(() => Response.json(detail('20261226T193306Z-ed7db9')))
    render(<RunPanel id="20261226T193306Z-ed7db9" />)
    expect(await screen.findByText('Sharpe')).toBeInTheDocument()
    expect(screen.getByText('Beta (mot SMH)')).toBeInTheDocument()
    expect(screen.getByText('Obs: kortare än ett år')).toBeInTheDocument()
    expect(screen.getByText('NVDA')).toBeInTheDocument()
    expect(screen.getByText('courtage 1 bp, slippage 5 bp')).toBeInTheDocument()
    expect(screen.getByText(/data före start för signalerna/)).toBeInTheDocument()
    expect(screen.getByText(/Överlevnadsbias/)).toHaveClass('status-warn')
    const lines = mockCharts[0]!.series.filter((s) => s.type === 'line')
    await waitFor(() => expect(lines.map((l) => l.data.length)).toEqual([2, 2])) // referens och kapital
  })

  it('en okänd körning ger serverns fel', async () => {
    backend(() => Response.json({ detail: 'körningen x finns inte' }, { status: 404 }))
    render(<RunPanel id="20200101T000000Z-abcdef" />)
    expect(await screen.findByRole('alert')).toHaveTextContent('finns inte')
  })

  it('jämförelsen visar alla körningar i samma graf och nyckeltal sida vid sida', async () => {
    backend((url) =>
      Response.json(
        detail(url.split('/').at(-1)!, {
          strategy: url.endsWith('b63b3c') ? 'relativ_styrka' : 'momentum',
        }),
      ),
    )
    render(<ComparePanel ids={['20261226T193306Z-ed7db9', '20261226T193319Z-b63b3c']} />)
    expect(await screen.findByText(/2 körningar/)).toBeInTheDocument()
    const table = screen.getAllByRole('table')[0]!
    expect(
      within(table)
        .getAllByRole('columnheader')
        .map((h) => h.textContent),
    ).toEqual(['', 'momentum ·ed7db9', 'relativ_styrka ·b63b3c'])
    await waitFor(() =>
      expect(mockCharts[0]!.series.filter((s) => s.type === 'line')).toHaveLength(2),
    )
  })
})
