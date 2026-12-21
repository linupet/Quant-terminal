// Typad klient för backendens data-API. Typerna genereras från OpenAPI-schemat (make api-types).
import type { PricesOut, QualityOut, SnapshotOut, StatusOut, Universe } from './schema'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

type Params = Record<string, string | number | boolean | undefined>

function detailMessage(body: unknown, status: number): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      return detail.map((d: { msg?: string }) => d.msg ?? JSON.stringify(d)).join('; ')
    }
  }
  return `HTTP ${status}`
}

export function createApi(fetchFn: typeof fetch = fetch, baseUrl = '') {
  async function get<T>(path: string, params: Params = {}): Promise<T> {
    const query = new URLSearchParams()
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined) query.set(key, String(value))
    }
    const qs = query.toString()
    const response = await fetchFn(`${baseUrl}${path}${qs ? `?${qs}` : ''}`)
    const body: unknown = await response.json().catch(() => null)
    if (!response.ok) throw new ApiError(response.status, detailMessage(body, response.status))
    return body as T
  }

  return {
    status: () => get<StatusOut>('/api/data/status'),
    snapshots: () => get<SnapshotOut[]>('/api/data/snapshots'),
    quality: (snapshot: string) =>
      get<QualityOut>(`/api/data/quality/${encodeURIComponent(snapshot)}`),
    universe: (name: string) => get<Universe>(`/api/data/universe/${encodeURIComponent(name)}`),
    prices: (opts: {
      tickers: string[]
      start?: string
      end?: string
      adjusted?: boolean
      snapshot?: string
    }) =>
      get<PricesOut>('/api/data/prices', {
        tickers: opts.tickers.join(','),
        start: opts.start,
        end: opts.end,
        adjusted: opts.adjusted,
        snapshot: opts.snapshot,
      }),
  }
}

export const api = createApi()
