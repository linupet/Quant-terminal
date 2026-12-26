import { describe, expect, it } from 'vitest'
import { formatClock, formatNumber, formatPercent, formatTime, shortId, signClass } from './format'

describe('formatering', () => {
  it('tal med svenska tecken', () => {
    expect(formatNumber(1234567.891)).toBe('1\u00a0234\u00a0567,89')
    expect(formatNumber(0.5, 0)).toBe('1')
    expect(formatNumber(null)).toBe('–')
    expect(formatNumber(Number.NaN)).toBe('–')
  })

  it('procent med och utan tecken', () => {
    expect(formatPercent(0.1234)).toBe('12,34\u00a0%')
    expect(formatPercent(0.05, 1, true)).toBe('+5,0\u00a0%')
    expect(formatPercent(-0.05, 1, true)).toBe('−5,0\u00a0%')
    expect(formatPercent(undefined)).toBe('–')
  })

  it('klass för tecken', () => {
    expect(signClass(0.1)).toBe('up')
    expect(signClass(-0.1)).toBe('down')
    expect(signClass(0)).toBe('')
    expect(signClass(null)).toBe('')
  })

  it('tid i svensk tidszon, även över sommartid', () => {
    expect(formatTime('2026-12-26T02:00:00Z')).toBe('2026-12-26 03:00')
    expect(formatTime('2026-07-01T02:00:00Z')).toBe('2026-07-01 04:00')
    expect(formatTime('inte ett datum')).toBe('–')
    expect(formatClock(new Date('2026-07-01T14:00:00Z'), 'America/New_York')).toBe('10:00')
  })

  it('kortar id', () => {
    expect(shortId('20261226T153102Z-085715')).toBe('1226-1531')
    expect(shortId('annat')).toBe('annat')
    expect(shortId(null)).toBe('–')
  })
})
