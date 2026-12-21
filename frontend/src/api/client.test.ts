import { describe, expect, it, vi } from 'vitest'
import { ApiError, createApi } from './client'
import type { PricesOut } from './schema'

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
    await expect(api.status()).rejects.toEqual(
      new ApiError(404, 'datasjön har ingen godkänd version än'),
    )
  })

  it('sammanfogar valideringsfel', async () => {
    const api = createApi(mockFetch(422, { detail: [{ msg: 'fel A' }, { msg: 'fel B' }] }))
    await expect(api.snapshots()).rejects.toThrow('fel A; fel B')
  })
})
