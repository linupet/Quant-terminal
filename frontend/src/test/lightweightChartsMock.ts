// Attrapp för lightweight-charts i tester: jsdom saknar canvas. Registrerar vad
// graferna får för data och inställningar, så att testerna kan kontrollera det.

export type MockSeries = { type: string; data: unknown[]; pane?: number; options: unknown }
export type MockChart = { options: Record<string, unknown>; series: MockSeries[]; removed: boolean }

export const mockCharts: MockChart[] = []

const def = (type: string) => ({ type })

export const ColorType = { Solid: 'solid' }
export const CrosshairMode = { Normal: 0 }
export const CandlestickSeries = def('candle')
export const HistogramSeries = def('histogram')
export const LineSeries = def('line')
export const AreaSeries = def('area')

export function createChart(_el: HTMLElement, options: Record<string, unknown>) {
  const chart: MockChart = { options, series: [], removed: false }
  mockCharts.push(chart)
  return {
    addSeries: (d: { type: string }, opts: unknown, pane?: number) => {
      const s: MockSeries = { type: d.type, data: [], pane, options: opts }
      chart.series.push(s)
      return {
        setData: (data: unknown[]) => {
          s.data = data
        },
        applyOptions: () => {},
      }
    },
    removeSeries: () => {},
    priceScale: () => ({ applyOptions: () => {} }),
    timeScale: () => ({ fitContent: () => {} }),
    panes: () => [{ setHeight: () => {} }, { setHeight: () => {} }],
    remove: () => {
      chart.removed = true
    },
  }
}
