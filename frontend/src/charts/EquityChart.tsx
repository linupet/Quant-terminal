import {
  AreaSeries,
  createChart,
  LineSeries,
  type IChartApi,
  type ISeriesApi,
} from 'lightweight-charts'
import { useEffect, useRef } from 'react'
import { baseOptions, chartColors, fitOnResize } from './theme'
import type { Point } from './convert'

type Props = {
  equity: Point[]
  drawdown: Point[]
  benchmark?: Point[]
  benchmarkName?: string | null
  /** Fler körningar att jämföra (#59). */
  extra?: { name: string; points: Point[]; color: string }[]
}

type Series = {
  equity: ISeriesApi<'Line'>
  benchmark: ISeriesApi<'Line'>
  drawdown: ISeriesApi<'Area'>
  extra: ISeriesApi<'Line'>[]
}

/** Kapitalkurva (bärnsten) med referensen (grå) och drawdown i ett eget fält under. */
export function EquityChart({
  equity,
  drawdown,
  benchmark = [],
  benchmarkName,
  extra = [],
}: Props) {
  const container = useRef<HTMLDivElement>(null)
  const chart = useRef<IChartApi | null>(null)
  const series = useRef<Series | null>(null)

  useEffect(() => {
    if (!container.current) return
    const c = chartColors()
    const api = createChart(container.current, {
      ...baseOptions(c),
      localization: {
        locale: 'sv-SE',
        priceFormatter: (p: number) => p.toLocaleString('sv-SE', { maximumFractionDigits: 2 }),
      },
    })
    const bench = api.addSeries(LineSeries, {
      color: c.muted,
      lineWidth: 1,
      priceLineVisible: false,
      title: '',
    })
    const eq = api.addSeries(LineSeries, { color: c.amber, lineWidth: 2, priceLineVisible: false })
    const dd = api.addSeries(
      AreaSeries,
      {
        lineColor: c.down,
        topColor: `${c.down}10`,
        bottomColor: `${c.down}55`,
        lineWidth: 1,
        priceLineVisible: false,
        priceFormat: { type: 'custom', formatter: (p: number) => `${p.toFixed(1)} %` },
      },
      1,
    )
    api.panes()[1]?.setHeight(110)
    chart.current = api
    const stopFit = fitOnResize(container.current, api)
    series.current = { equity: eq, benchmark: bench, drawdown: dd, extra: [] }
    return () => {
      stopFit()
      api.remove()
      chart.current = null
      series.current = null
    }
  }, [])

  useEffect(() => {
    const s = series.current
    const api = chart.current
    if (!s || !api) return
    s.equity.setData(equity)
    s.drawdown.setData(drawdown)
    s.benchmark.setData(benchmark)
    s.benchmark.applyOptions({ title: benchmarkName ?? '' })
    for (const old of s.extra) api.removeSeries(old)
    s.extra = extra.map((e) => {
      const line = api.addSeries(LineSeries, {
        color: e.color,
        lineWidth: 1,
        priceLineVisible: false,
        title: e.name,
      })
      line.setData(e.points)
      return line
    })
    api.timeScale().fitContent()
  }, [equity, drawdown, benchmark, benchmarkName, extra])

  return <div ref={container} className="chart" data-testid="equity-chart" />
}
