import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ChartPanel } from '../panels/ChartPanel'
import { mockCharts } from '../test/lightweightChartsMock'
import { EquityChart } from './EquityChart'

const PRICES = {
  snapshot: '20261226T153102Z-085715',
  adjusted: true,
  series: {
    NVDA: {
      day: ['2026-12-22', '2026-12-23', '2026-12-24'],
      open: [100, 102, 104],
      high: [103, 105, 106],
      low: [99, 101, 100],
      close: [102, 104, 101],
      volume: [1e6, 2e6, 3e6],
    },
  },
  missing: [],
}

type Route = (url: string) => Response

function backend(route: Route) {
  const fetchFn = vi.fn(async (input: RequestInfo | URL) => route(String(input)))
  vi.stubGlobal('fetch', fetchFn)
  return fetchFn
}

/** Adresserna som har anropats, i ordning. */
function urls(fetchFn: ReturnType<typeof backend>): string[] {
  return fetchFn.mock.calls.map((c) => String(c[0]))
}

const lastPrices = (fetchFn: ReturnType<typeof backend>) =>
  urls(fetchFn)
    .filter((u) => u.startsWith('/api/data/prices'))
    .at(-1)

beforeEach(() => {
  mockCharts.length = 0
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('grafpanelen', () => {
  it('visar priser, sammanfattning och attributionen till TradingView', async () => {
    const fetchFn = backend((url) =>
      url.startsWith('/api/data/prices')
        ? Response.json(PRICES)
        : Response.json({}, { status: 404 }),
    )
    render(<ChartPanel ticker="NVDA" today={new Date('2026-12-24T12:00:00Z')} />)
    expect(await screen.findByText('101,00')).toBeInTheDocument()
    expect(screen.getByText('−2,88 %')).toHaveClass('down') // 101 / 104 − 1
    expect(screen.getByText('t.o.m. 2026-12-24')).toBeInTheDocument()
    expect(urls(fetchFn)).toContain('/api/data/prices?tickers=NVDA&start=2025-12-24&adjusted=true')
    const chart = mockCharts[0]!
    expect((chart.options.layout as { attributionLogo: boolean }).attributionLogo).toBe(true)
    // Grafen får sin data i en effekt efter renderingen, så vänta in den.
    const candles = chart.series.find((s) => s.type === 'candle')!
    await waitFor(() => expect(candles.data).toHaveLength(3))
    expect(chart.series.find((s) => s.type === 'histogram')!.data).toHaveLength(3)
  })

  it('byter period och ojusterade priser', async () => {
    const fetchFn = backend(() => Response.json(PRICES))
    const user = userEvent.setup()
    render(<ChartPanel ticker="NVDA" today={new Date('2026-12-24T12:00:00Z')} />)
    await screen.findByText('101,00')
    await user.click(screen.getByRole('button', { name: '1M' }))
    await waitFor(() =>
      expect(lastPrices(fetchFn)).toBe(
        '/api/data/prices?tickers=NVDA&start=2026-11-24&adjusted=true',
      ),
    )
    await user.click(screen.getByRole('button', { name: 'MAX' }))
    await waitFor(() =>
      expect(lastPrices(fetchFn)).toBe('/api/data/prices?tickers=NVDA&adjusted=true'),
    )
    await user.click(screen.getByRole('button', { name: 'RÅ' }))
    await waitFor(() =>
      expect(lastPrices(fetchFn)).toBe('/api/data/prices?tickers=NVDA&adjusted=false'),
    )
    expect(screen.getByRole('button', { name: 'RÅ' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('tom datasjö ger serverns förklaring', async () => {
    backend(() =>
      Response.json(
        { detail: 'datasjön har ingen godkänd version än. Kör: qt data sync' },
        { status: 404 },
      ),
    )
    render(<ChartPanel ticker="NVDA" />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Kör: qt data sync')
  })

  it('en ticker utan data säger det', async () => {
    backend(() => Response.json({ ...PRICES, series: {}, missing: ['XYZ'] }))
    render(<ChartPanel ticker="XYZ" />)
    expect(await screen.findByText('Ingen data för XYZ i datasjön.')).toBeInTheDocument()
  })

  it('grafen tas bort när panelen stängs', async () => {
    backend(() => Response.json(PRICES))
    const { unmount } = render(<ChartPanel ticker="NVDA" />)
    await screen.findByText('101,00')
    unmount()
    expect(mockCharts[0]!.removed).toBe(true)
  })
})

describe('kapitalkurvan', () => {
  it('kapital och referens i övre fältet, drawdown i nedre', () => {
    render(
      <EquityChart
        equity={[{ time: '2026-01-02', value: 1 }]}
        drawdown={[{ time: '2026-01-02', value: 0 }]}
        benchmark={[{ time: '2026-01-02', value: 1 }]}
        benchmarkName="SMH"
        extra={[{ name: 'jämförelse', color: '#fff', points: [{ time: '2026-01-02', value: 1 }] }]}
      />,
    )
    const series = mockCharts[0]!.series
    expect(series.filter((s) => s.type === 'line')).toHaveLength(3)
    const dd = series.find((s) => s.type === 'area')!
    expect(dd.pane).toBe(1)
    expect(dd.data).toEqual([{ time: '2026-01-02', value: 0 }])
  })
})
