import { createChart, LineSeries, type IChartApi, type ISeriesApi } from 'lightweight-charts'
import { useEffect, useRef } from 'react'
import type { Point } from './convert'
import { baseOptions, chartColors, fitOnResize } from './theme'

export type CompareLine = { name: string; points: Point[]; color: string }

/** Kapitalkurvor för flera körningar i samma graf. */
export function CompareChart({ lines }: { lines: CompareLine[] }) {
  const container = useRef<HTMLDivElement>(null)
  const chart = useRef<IChartApi | null>(null)
  const series = useRef<ISeriesApi<'Line'>[]>([])

  useEffect(() => {
    if (!container.current) return
    const api = createChart(container.current, baseOptions(chartColors()))
    chart.current = api
    const stopFit = fitOnResize(container.current, api)
    return () => {
      stopFit()
      api.remove()
      chart.current = null
      series.current = []
    }
  }, [])

  useEffect(() => {
    const api = chart.current
    if (!api) return
    for (const s of series.current) api.removeSeries(s)
    series.current = lines.map((l) => {
      const s = api.addSeries(LineSeries, {
        color: l.color,
        lineWidth: 2,
        priceLineVisible: false,
        title: l.name,
      })
      s.setData(l.points)
      return s
    })
    api.timeScale().fitContent()
  }, [lines])

  return <div ref={container} className="chart" data-testid="compare-chart" />
}
