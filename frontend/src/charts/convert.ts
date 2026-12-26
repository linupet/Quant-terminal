// Omvandling från API-svar till Lightweight Charts dataformat. Rena funktioner med tester.
import type { BenchmarkPointOut, EquityPointOut, PriceSeries } from '../api/schema'

export type Candle = { time: string; open: number; high: number; low: number; close: number }
export type Bar = { time: string; value: number; color?: string }
export type Point = { time: string; value: number }

function num(x: number | null | undefined): x is number {
  return typeof x === 'number' && Number.isFinite(x)
}

/** Candlesticks. Dagar utan fullständiga priser hoppas över. */
export function toCandles(s: PriceSeries): Candle[] {
  const out: Candle[] = []
  s.day.forEach((time, i) => {
    const [open, high, low, close] = [s.open[i], s.high[i], s.low[i], s.close[i]]
    if (num(open) && num(high) && num(low) && num(close)) out.push({ time, open, high, low, close })
  })
  return out
}

/** Volym som staplar, färgade efter om dagen stängde upp eller ner. */
export function toVolume(s: PriceSeries, up: string, down: string): Bar[] {
  const out: Bar[] = []
  s.day.forEach((time, i) => {
    const v = s.volume[i]
    const [open, close] = [s.open[i], s.close[i]]
    if (num(v))
      out.push({ time, value: v, color: num(open) && num(close) && close < open ? down : up })
  })
  return out
}

export type Period = '1M' | '3M' | '6M' | '1Y' | '5Y' | 'MAX'
export const PERIODS: readonly Period[] = ['1M', '3M', '6M', '1Y', '5Y', 'MAX']

const MONTHS: Record<Exclude<Period, 'MAX'>, number> = {
  '1M': 1,
  '3M': 3,
  '6M': 6,
  '1Y': 12,
  '5Y': 60,
}

/** Första dag för en period räknat bakåt från `end` (ÅÅÅÅ-MM-DD), eller undefined för MAX. */
export function periodStart(period: Period, end: Date): string | undefined {
  if (period === 'MAX') return undefined
  const d = new Date(Date.UTC(end.getUTCFullYear(), end.getUTCMonth(), end.getUTCDate()))
  const day = d.getUTCDate()
  d.setUTCDate(1)
  d.setUTCMonth(d.getUTCMonth() - MONTHS[period])
  // Samma dag i månaden, eller sista dagen om månaden är kortare (31 mars - 1M = 28/29 feb).
  const last = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)).getUTCDate()
  d.setUTCDate(Math.min(day, last))
  return d.toISOString().slice(0, 10)
}

export type Summary = {
  last: number
  change: number | null // senaste dagens förändring
  periodReturn: number | null // från första till sista dagen i serien
  lastDay: string
}

/** Senaste kurs, dagsförändring och avkastning över den visade perioden. */
export function summarize(candles: Candle[]): Summary | null {
  const last = candles.at(-1)
  if (!last) return null
  const prev = candles.at(-2)
  const first = candles[0]!
  return {
    last: last.close,
    lastDay: last.time,
    change: prev ? last.close / prev.close - 1 : null,
    periodReturn: candles.length > 1 ? last.close / first.close - 1 : null,
  }
}

export function toEquityLine(points: EquityPointOut[]): Point[] {
  return points.map((p) => ({ time: p.day, value: p.equity }))
}

/** Drawdown i procent (0 till −100), för ett eget fält under kapitalkurvan. */
export function toDrawdown(points: EquityPointOut[]): Point[] {
  return points.map((p) => ({ time: p.day, value: p.drawdown * 100 }))
}

export function toBenchmarkLine(points: BenchmarkPointOut[]): Point[] {
  return points.map((p) => ({ time: p.day, value: p.equity }))
}
