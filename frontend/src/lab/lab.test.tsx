import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { StrategyOut, SweepDetailOut } from '../api/schema'
import LabPanel from '../panels/LabPanel'
import type { WorkspaceApi } from '../workspace/types'
import { WorkspaceContext } from '../workspace/WorkspaceContext'
import {
  countVariants,
  defaultSweepConfig,
  parseSweepConfig,
  suggestValues,
  sweepSchema,
} from './sweepConfig'

const MOMENTUM: StrategyOut = {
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
      name: 'skip',
      type: 'int',
      default: 21,
      description: 'Uppehåll',
      minimum: 0,
      maximum: 250,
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
}

const RELATIVE: StrategyOut = {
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
      default: 0.02,
      description: 'Band',
      minimum: 0,
      maximum: 0.5,
      choices: [],
    },
    {
      name: 'sma_days',
      type: 'int',
      default: 200,
      description: 'Medelvärde',
      minimum: 5,
      maximum: 1000,
      choices: [],
    },
  ],
}

describe('svepets inställningar', () => {
  it('tre värden runt standardvärdet inom gränserna', () => {
    expect(suggestValues(MOMENTUM.params[0]!)).toEqual([126, 252, 378])
    expect(suggestValues({ ...MOMENTUM.params[0]!, maximum: 300 })).toEqual([126, 252, 300])
    expect(suggestValues(RELATIVE.params[1]!)).toEqual([0.01, 0.02, 0.03])
    expect(suggestValues(RELATIVE.params[0]!)).toEqual(['relativ'])
    expect(suggestValues({ ...MOMENTUM.params[1]!, default: 0 })).toEqual([0])
  })

  it('standardsvep varierar två talparametrar och håller resten fasta', () => {
    expect(defaultSweepConfig(MOMENTUM)).toMatchObject({
      grid: { lookback: [126, 252, 378], skip: [11, 21, 32] },
      params: { top_n: 5 },
      benchmark: 'SMH',
    })
    expect(defaultSweepConfig(RELATIVE)).toMatchObject({
      grid: { band: [0.01, 0.02, 0.03], sma_days: [100, 200, 300] },
      params: { mode: 'relativ' },
    })
  })

  it('schemat beskriver parametrarnas typer och gränser', () => {
    const schema = sweepSchema(RELATIVE) as {
      properties: Record<string, { properties: Record<string, unknown> }>
    }
    expect(schema.properties.grid!.properties.sma_days).toEqual({
      type: 'array',
      minItems: 1,
      items: { description: 'Medelvärde', type: 'integer', minimum: 5, maximum: 1000 },
    })
    expect(schema.properties.params!.properties.mode).toEqual({
      description: 'Läge',
      enum: ['relativ', 'absolut'],
    })
  })

  it('tolkning med begripliga fel', () => {
    expect(parseSweepConfig('{"grid": {"a": [1, 2, 2], "b": [1, 2, 3]}}')).toMatchObject({
      ok: true,
      variants: 6,
    })
    expect(parseSweepConfig('{inte json')).toMatchObject({
      ok: false,
      error: expect.stringContaining('Ogiltig JSON'),
    })
    expect(parseSweepConfig('[]')).toMatchObject({ ok: false })
    expect(parseSweepConfig('{"grid": {}}')).toMatchObject({
      ok: false,
      error: expect.stringContaining('minst en parameter'),
    })
    expect(parseSweepConfig('{"grid": {"a": []}}')).toMatchObject({
      ok: false,
      error: expect.stringContaining('grid.a'),
    })
    expect(
      parseSweepConfig(
        JSON.stringify({
          grid: {
            a: Array.from({ length: 400 }, (_, i) => i),
            b: Array.from({ length: 300 }, (_, i) => i),
          },
        }),
      ),
    ).toMatchObject({
      ok: false,
      error: expect.stringContaining('fler än gränsen'),
    })
    expect(countVariants({ a: [1, 2], b: [true, false], c: ['x'] })).toBe(4)
  })
})

// --- Panelen ---

const DETAIL: SweepDetailOut = {
  id: '20261226T220000Z-aaaaaa',
  created_at: '2026-12-26T22:00:00Z',
  strategy: 'momentum',
  snapshot: '20261226T153102Z-085715',
  variants: 2,
  failed: 0,
  seconds: 1.5,
  workers: 2,
  variants_tested_total: 25,
  best: null,
  warnings: [
    '25 varianter av momentum har prövats. Risk för överanpassning: den bästa varianten ser bättre ut än den är.',
  ],
  grid: { top_n: [3, 5] },
  engine_config: {},
  start: null,
  end: null,
  rows: [
    {
      variant: 0,
      params: { lookback: 252, skip: 21, top_n: 3 },
      metrics: { sharpe: 0.9, cagr: 0.2, max_drawdown: -0.3, turnover_per_year: 5, alpha: 0.05 },
      error: null,
    },
    {
      variant: 1,
      params: { lookback: 252, skip: 21, top_n: 5 },
      metrics: { sharpe: 1.1, cagr: 0.25, max_drawdown: -0.25, turnover_per_year: 4, alpha: 0.07 },
      error: null,
    },
  ],
}

type Sent = { url: string; init?: RequestInit }

function backend(sent: Sent[], jobStatus: 'running' | 'done' = 'done') {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input).split('?')[0]!
      sent.push({ url, init })
      if (url === '/api/backtests/strategies') return Response.json([MOMENTUM, RELATIVE])
      if (url.endsWith('/source')) {
        return Response.json({
          name: 'momentum',
          module: 'm',
          path: 'quant_terminal/backtest/strategies/momentum.py',
          code_hash: 'f'.repeat(64),
          source: 'class SectorMomentum:\n    pass\n',
        })
      }
      if (url === '/api/sweeps' && init?.method === 'POST') {
        return Response.json(
          {
            id: 'a'.repeat(32),
            strategy: 'momentum',
            status: 'running',
            done: 0,
            total: 2,
            started_at: '',
            finished_at: null,
            sweep_id: null,
            error: null,
          },
          { status: 202 },
        )
      }
      if (url === '/api/sweeps') return Response.json([])
      if (url.startsWith('/api/sweeps/jobs/')) {
        return Response.json({
          id: 'a'.repeat(32),
          strategy: 'momentum',
          status: jobStatus,
          done: 2,
          total: 2,
          started_at: '',
          finished_at: '',
          sweep_id: DETAIL.id,
          error: null,
        })
      }
      if (url === `/api/sweeps/${DETAIL.id}`) return Response.json(DETAIL)
      if (url === '/api/backtests' && init?.method === 'POST')
        return Response.json({ id: '20261226T220100Z-bbbbbb' }, { status: 201 })
      return Response.json({ detail: 'saknas' }, { status: 404 })
    }),
  )
}

/** WebSocket-attrapp som skickar förlopp och sedan klart, eller fallerar direkt. */
function fakeSocket(mode: 'ok' | 'fail') {
  const urls: string[] = []
  class FakeWebSocket {
    onmessage: ((e: { data: string }) => void) | null = null
    onerror: (() => void) | null = null
    onclose: (() => void) | null = null
    constructor(url: string) {
      urls.push(url)
      setTimeout(() => {
        if (mode === 'fail') {
          this.onerror?.()
          return
        }
        for (const msg of [
          { type: 'progress', id: 'a'.repeat(32), status: 'running', done: 1, total: 2 },
          { type: 'progress', id: 'a'.repeat(32), status: 'running', done: 2, total: 2 },
          { type: 'done', sweep_id: DETAIL.id },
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

function renderLab() {
  const workspace: WorkspaceApi = { openPanel: vi.fn(), resetLayout: vi.fn() }
  render(
    <WorkspaceContext.Provider value={workspace}>
      <div style={{ width: 1400, height: 800 }}>
        <LabPanel strategy="momentum" />
      </div>
    </WorkspaceContext.Provider>,
  )
  return { workspace, user: userEvent.setup() }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('strategilabbet', () => {
  it('visar källkoden skrivskyddad och standardsvepet', async () => {
    backend([])
    fakeSocket('ok')
    renderLab()
    const source = await screen.findByLabelText('Strategins källkod')
    await waitFor(() => expect(source).toHaveValue('class SectorMomentum:\n    pass\n'))
    expect(source).toHaveAttribute('readonly')
    expect(screen.getByText(/momentum\.py · ffffffffffff · skrivskyddad/)).toBeInTheDocument()
    const config = JSON.parse(
      (screen.getByLabelText('Svepets inställningar') as HTMLTextAreaElement).value,
    )
    expect(config.grid).toEqual({ lookback: [126, 252, 378], skip: [11, 21, 32] })
    expect(screen.getByText('9 varianter')).toBeInTheDocument()
  })

  it('kör ett svep med förlopp över WebSocket och visar resultatet', async () => {
    const sent: Sent[] = []
    backend(sent)
    const urls = fakeSocket('ok')
    const { workspace, user } = renderLab()
    await screen.findByText('9 varianter')
    await user.click(screen.getByRole('button', { name: 'KÖR SVEP' }))
    expect(await screen.findByText(/2 varianter · 1,5 s · 2 processer/)).toBeInTheDocument()
    expect(urls[0]).toMatch(/\/api\/ws\/sweeps\/a{32}$/)
    const post = sent.find((s) => s.url === '/api/sweeps' && s.init?.method === 'POST')!
    expect(JSON.parse(String(post.init!.body))).toMatchObject({
      strategy: 'momentum',
      grid: { lookback: [126, 252, 378] },
      params: { top_n: 5 },
    })
    expect(screen.getByText(/Risk för överanpassning/)).toBeInTheDocument()
    // Välj en variant och kör den som en vanlig backtest.
    await user.click(await screen.findByText('lookback=252 skip=21 top_n=5'))
    await user.click(screen.getByRole('button', { name: 'KÖR VALD VARIANT' }))
    await waitFor(() =>
      expect(workspace.openPanel).toHaveBeenCalledWith('run', { id: '20261226T220100Z-bbbbbb' }),
    )
    const run = sent.find((s) => s.url === '/api/backtests' && s.init?.method === 'POST')!
    expect(JSON.parse(String(run.init!.body))).toMatchObject({
      strategy: 'momentum',
      params: { top_n: 5 },
      benchmark: 'SMH',
    })
  })

  it('frågar servern om WebSocket inte går att öppna', async () => {
    backend([])
    fakeSocket('fail')
    const { user } = renderLab()
    await screen.findByText('9 varianter')
    await user.click(screen.getByRole('button', { name: 'KÖR SVEP' }))
    expect(
      await screen.findByText(/2 varianter · 1,5 s/, {}, { timeout: 3000 }),
    ).toBeInTheDocument()
  })

  it('ogiltig JSON förklaras och svepet kan inte startas', async () => {
    backend([])
    fakeSocket('ok')
    const { user } = renderLab()
    const config = await screen.findByLabelText('Svepets inställningar')
    await user.clear(config)
    await user.type(config, '{{"grid": {{}}')
    expect(screen.getByRole('alert')).toHaveTextContent('minst en parameter')
    expect(screen.getByRole('button', { name: 'KÖR SVEP' })).toBeDisabled()
  })
})
