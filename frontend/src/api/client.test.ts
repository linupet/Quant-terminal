import { describe, expect, it, vi } from 'vitest'
import { ApiError, createApi } from './client'
import type { PricesOut, RunRequest } from './schema'

function mockFetch(status: number, body: unknown) {
  return vi.fn(async () => new Response(JSON.stringify(body), { status }))
}

describe('data-API-klienten', () => {
  it('bygger prisanropet och returnerar typad data', async () => {
    const body: PricesOut = {
      snapshot: '20261221T213405Z-2def37',
      adjusted: true,
      series: {
        NVDA: { day: ['2026-12-18'], open: [1], high: [2], low: [0.5], close: [1.5], volume: [10] },
      },
      missing: [],
    }
    const fetchFn = mockFetch(200, body)
    const api = createApi(fetchFn)

    const result = await api.prices({ tickers: ['NVDA', 'AMD'], start: '2026-01-01' })

    expect(fetchFn).toHaveBeenCalledWith('/api/data/prices?tickers=NVDA%2CAMD&start=2026-01-01')
    expect(result.series.NVDA?.close).toEqual([1.5])
  })

  it('kodar snapshot-id i sökvägen', async () => {
    const fetchFn = mockFetch(200, {
      snapshot: 'x',
      status: 'grön',
      rows: 0,
      tickers: 0,
      findings: [],
    })
    await createApi(fetchFn).quality('../etc')
    expect(fetchFn).toHaveBeenCalledWith('/api/data/quality/..%2Fetc')
  })

  it('ger ApiError med serverns felmeddelande', async () => {
    const api = createApi(mockFetch(404, { detail: 'datasjön har ingen godkänd version än' }))
    const error = await api.status().catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      status: 404,
      message: 'datasjön har ingen godkänd version än',
      detail: 'datasjön har ingen godkänd version än',
    })
  })

  it('behåller valideringsfelens struktur för formulären', async () => {
    const detail = [
      { loc: ['body', 'delay_days'], msg: 'Input should be greater than or equal to 1' },
    ]
    const api = createApi(mockFetch(422, { detail }))
    const error = await api.snapshots().catch((e: unknown) => e)
    expect(error).toMatchObject({ status: 422, detail })
  })

  it('sammanfogar valideringsfel', async () => {
    const api = createApi(mockFetch(422, { detail: [{ msg: 'fel A' }, { msg: 'fel B' }] }))
    await expect(api.snapshots()).rejects.toThrow('fel A; fel B')
  })
})

describe('backtest-API-klienten', () => {
  it('listar körningar med filter', async () => {
    const fetchFn = mockFetch(200, [])
    await createApi(fetchFn).backtests({ strategy: 'momentum', limit: 5 })
    expect(fetchFn).toHaveBeenCalledWith('/api/backtests?strategy=momentum&limit=5')
  })

  it('skickar en körning som JSON', async () => {
    const fetchFn = mockFetch(201, { id: '20261226T193500Z-3f9a1c' })
    const request: RunRequest = { strategy: 'momentum', params: { top_n: 5 } }
    const result = await createApi(fetchFn).runBacktest(request)
    expect(result.id).toBe('20261226T193500Z-3f9a1c')
    expect(fetchFn).toHaveBeenCalledWith('/api/backtests', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(request),
    })
  })

  it('ger begripligt fel för felaktiga parametrar', async () => {
    const api = createApi(mockFetch(422, { detail: 'momentum: okända parametrar topn' }))
    await expect(api.runBacktest({ strategy: 'momentum', params: { topn: 5 } })).rejects.toThrow(
      'okända parametrar topn',
    )
  })
})
