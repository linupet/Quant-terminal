// Rena hjälpfunktioner för rapportpanelen (#75): värmekartan, färgskalan och rullande linjer.
import type { PeriodReturn, Report, RollingPoint } from '../api/schema'
import type { Point } from '../charts/convert'

export const MONTHS = [
  'jan',
  'feb',
  'mar',
  'apr',
  'maj',
  'jun',
  'jul',
  'aug',
  'sep',
  'okt',
  'nov',
  'dec',
] as const

export type HeatRow = {
  year: number
  months: (number | null)[] // tolv värden, null för månader utan data
  total: number
  benchmark: number | null
}

/** År gånger månader, med årets avkastning och referensens. Äldst först. */
export function monthGrid(report: Pick<Report, 'monthly' | 'yearly'>): HeatRow[] {
  const byYear = new Map<number, (number | null)[]>()
  for (const p of report.monthly) {
    if (p.month == null) continue
    const row = byYear.get(p.year) ?? Array<number | null>(12).fill(null)
    row[p.month - 1] = p.strategy
    byYear.set(p.year, row)
  }
  return report.yearly.map((y: PeriodReturn) => ({
    year: y.year,
    months: byYear.get(y.year) ?? Array<number | null>(12).fill(null),
    total: y.strategy,
    benchmark: y.benchmark,
  }))
}

// Färgerna blandas med panelens bakgrund. Högsta täckningen är vald så att texten
// (--text) har minst 4,5:1 i kontrast även i de starkaste cellerna (se report.test.ts).
export const HEAT_MAX_ALPHA = 0.42
const PANEL: RGB = [10, 10, 10]
const UP: RGB = [61, 220, 132]
const DOWN: RGB = [255, 92, 92]
export const TEXT: RGB = [230, 230, 230]

export type RGB = [number, number, number]

/** Bakgrundens färg för ett värde, där `scale` ger full färg (t.ex. 0,10 för en månad). */
export function heatRgb(value: number | null, scale: number): RGB {
  if (value == null || !Number.isFinite(value) || value === 0) return PANEL
  const alpha = Math.min(Math.abs(value) / scale, 1) * HEAT_MAX_ALPHA
  const color = value > 0 ? UP : DOWN
  return color.map((c, i) => Math.round(alpha * c + (1 - alpha) * PANEL[i]!)) as RGB
}

export function heatColor(value: number | null, scale: number): string {
  const [r, g, b] = heatRgb(value, scale)
  return `rgb(${r}, ${g}, ${b})`
}

function luminance([r, g, b]: RGB): number {
  const lin = (c: number) => {
    const s = c / 255
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  }
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
}

/** Kontrast enligt WCAG 2 mellan två färger. */
export function contrast(a: RGB, b: RGB): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number]
  return (hi + 0.05) / (lo + 0.05)
}

/** Rullande Sharpe som två linjer. Dagar där fönstret inte är fullt hoppas över. */
export function rollingLines(rolling: RollingPoint[]): { short: Point[]; long: Point[] } {
  const short: Point[] = []
  const long: Point[] = []
  for (const p of rolling) {
    if (p.sharpe_6m != null && Number.isFinite(p.sharpe_6m))
      short.push({ time: p.day, value: p.sharpe_6m })
    if (p.sharpe_12m != null && Number.isFinite(p.sharpe_12m))
      long.push({ time: p.day, value: p.sharpe_12m })
  }
  return { short, long }
}
