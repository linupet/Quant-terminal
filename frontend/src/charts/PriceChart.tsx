import {
  CandlestickSeries,
  createChart,
  HistogramSeries,
  type IChartApi,
  type ISeriesApi,
} from 'lightweight-charts'
import { useEffect, useRef } from 'react'
import { baseOptions, chartColors, fitOnResize } from './theme'
import type { Bar, Candle } from './convert'

type Props = { candles: Candle[]; volume: Bar[] }

/** Candlesticks med volym i nedre delen. Grafen skapas en gång och får ny data vid ändring. */
export function PriceChart({ candles, volume }: Props) {
  const container = useRef<HTMLDivElement>(null)
  const chart = useRef<IChartApi | null>(null)
  const series = useRef<{
    price: ISeriesApi<'Candlestick'>
    volume: ISeriesApi<'Histogram'>
  } | null>(null)

  useEffect(() => {
    if (!container.current) return
    const c = chartColors()
    const api = createChart(container.current, baseOptions(c))
    const price = api.addSeries(CandlestickSeries, {
      upColor: c.up,
      downColor: c.down,
      borderUpColor: c.up,
      borderDownColor: c.down,
      wickUpColor: c.up,
      wickDownColor: c.down,
    })
    const vol = api.addSeries(HistogramSeries, {
      priceScaleId: 'volume',
      priceFormat: { type: 'volume' },
      lastValueVisible: false,
      priceLineVisible: false,
    })
    api.priceScale('volume').applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } })
    api.priceScale('right').applyOptions({ scaleMargins: { top: 0.05, bottom: 0.25 } })
    chart.current = api
    const stopFit = fitOnResize(container.current, api)
    series.current = { price, volume: vol }
    return () => {
      stopFit()
      api.remove()
      chart.current = null
      series.current = null
    }
  }, [])

  useEffect(() => {
    if (!series.current) return
    const c = chartColors()
    series.current.price.setData(candles)
    // Volymstaplarna dämpas så att priserna syns tydligast.
    series.current.volume.setData(
      volume.map((b) => ({ ...b, color: `${b.color === c.down ? c.down : c.up}55` })),
    )
    chart.current?.timeScale().fitContent()
  }, [candles, volume])

  return <div ref={container} className="chart" data-testid="price-chart" />
}
