import { describe, expect, it } from 'vitest'
import type { PriceSeries } from '../api/schema'
import {
  periodStart,
  summarize,
  toBenchmarkLine,
  toCandles,
  toDrawdown,
  toEquityLine,
  toVolume,
} from './convert'

const SERIES: PriceSeries = {
  day: ['2026-12-21', '2026-12-22', '2026-12-23', '2026-12-24'],
  open: [10, 11, null, 12],
  high: [11, 12, 13, 13],
  low: [9, 10, 11, 11],
  close: [10.5, 11.5, 12, 11],
  volume: [100, 200, null, 400],
}

describe('omvandling till grafdata', () => {
  it('candlesticks hoppar över dagar utan fullständiga priser', () => {
    expect(toCandles(SERIES)).toEqual([
      { time: '2026-12-21', open: 10, high: 11, low: 9, close: 10.5 },
      { time: '2026-12-22', open: 11, high: 12, low: 10, close: 11.5 },
      { time: '2026-12-24', open: 12, high: 13, low: 11, close: 11 },
    ])
  })

  it('volym färgas efter dagens riktning', () => {
    expect(toVolume(SERIES, 'G', 'R')).toEqual([
      { time: '2026-12-21', value: 100, color: 'G' },
      { time: '2026-12-22', value: 200, color: 'G' },
      { time: '2026-12-24', value: 400, color: 'R' },
    ])
  })

  it('sammanfattning: senaste kurs, dagsförändring och periodens avkastning', () => {
    const s = summarize(toCandles(SERIES))!
    expect(s.last).toBe(11)
    expect(s.lastDay).toBe('2026-12-24')
    expect(s.change).toBeCloseTo(11 / 11.5 - 1)
    expect(s.periodReturn).toBeCloseTo(11 / 10.5 - 1)
    expect(summarize([])).toBeNull()
    expect(summarize(toCandles(SERIES).slice(0, 1))).toMatchObject({
      change: null,
      periodReturn: null,
    })
  })

  it('kapitalkurva, drawdown i procent och referens', () => {
    const points = [
      { day: '2026-01-02', equity: 1, drawdown: 0 },
      { day: '2026-01-05', equity: 0.9, drawdown: -0.1 },
    ]
    expect(toEquityLine(points)).toEqual([
      { time: '2026-01-02', value: 1 },
      { time: '2026-01-05', value: 0.9 },
    ])
    expect(toDrawdown(points).map((p) => p.value)).toEqual([0, -10])
    expect(toBenchmarkLine([{ day: '2026-01-02', equity: 1 }])).toEqual([
      { time: '2026-01-02', value: 1 },
    ])
  })
})

describe('perioder', () => {
  const end = new Date('2026-12-24T12:00:00Z')

  it.each([
    ['1M', '2026-11-24'],
    ['3M', '2026-09-24'],
    ['6M', '2026-06-24'],
    ['1Y', '2025-12-24'],
    ['5Y', '2021-12-24'],
  ] as const)('%s', (period, start) => {
    expect(periodStart(period, end)).toBe(start)
  })

  it('MAX har ingen startdag', () => {
    expect(periodStart('MAX', end)).toBeUndefined()
  })

  it('kortare månad ger sista dagen i månaden', () => {
    expect(periodStart('1M', new Date('2026-03-31T00:00:00Z'))).toBe('2026-02-28')
    expect(periodStart('1M', new Date('2028-03-31T00:00:00Z'))).toBe('2028-02-29')
  })
})
