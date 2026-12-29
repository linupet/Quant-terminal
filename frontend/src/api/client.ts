// Typad klient för backendens data- och backtest-API. Typerna genereras från OpenAPI-schemat (make api-types).
import type {
  EngineComparison,
  HoldoutOut,
  PricesOut,
  QualityOut,
  QuotesOut,
  Report,
  RunDetailOut,
  RunRequest,
  RunSummaryOut,
  SnapshotOut,
  StatusOut,
  StrategyOut,
  StrategySourceOut,
  SweepDetailOut,
  SweepJobOut,
  SweepRequest,
  SweepSummaryOut,
  Universe,
  WalkForwardDetailOut,
  WalkForwardJobOut,
  WalkForwardRequest,
  WalkForwardSummaryOut,
} from './schema'

export class ApiError extends Error {
  readonly status: number
  /** Serverns `detail`: en text, eller en lista med valideringsfel (med `loc`). */
  readonly detail: unknown

  constructor(status: number, message: string, detail?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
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

// fetch slås upp vid varje anrop, så att den går att byta ut (tester, polyfill).
const globalFetch: typeof fetch = (input, init) => fetch(input, init)

export function createApi(fetchFn: typeof fetch = globalFetch, baseUrl = '') {
  async function parse<T>(response: Response): Promise<T> {
    const body: unknown = await response.json().catch(() => null)
    if (!response.ok) {
      const detail =
        body && typeof body === 'object' && 'detail' in body
          ? (body as { detail: unknown }).detail
          : undefined
      throw new ApiError(response.status, detailMessage(body, response.status), detail)
    }
    return body as T
  }

  async function get<T>(path: string, params: Params = {}): Promise<T> {
    const query = new URLSearchParams()
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined) query.set(key, String(value))
    }
    const qs = query.toString()
    return parse<T>(await fetchFn(`${baseUrl}${path}${qs ? `?${qs}` : ''}`))
  }

  async function post<T>(path: string, body: unknown): Promise<T> {
    return parse<T>(
      await fetchFn(`${baseUrl}${path}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      }),
    )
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
    quotes: (universe = 'us_semiconductors') => get<QuotesOut>('/api/data/quotes', { universe }),
    strategies: () => get<StrategyOut[]>('/api/backtests/strategies'),
    backtests: (opts: { strategy?: string; limit?: number } = {}) =>
      get<RunSummaryOut[]>('/api/backtests', opts),
    backtest: (id: string) => get<RunDetailOut>(`/api/backtests/${encodeURIComponent(id)}`),
    runBacktest: (request: RunRequest) => post<RunDetailOut>('/api/backtests', request),
    report: (id: string) => get<Report>(`/api/backtests/${encodeURIComponent(id)}/report`),
    engineCheck: (id: string, capital?: number) =>
      post<EngineComparison>(
        `/api/backtests/${encodeURIComponent(id)}/engine-check`,
        capital ? { capital } : {},
      ),
    holdout: (strategy?: string) => get<HoldoutOut>('/api/backtests/holdout', { strategy }),
    strategySource: (name: string) =>
      get<StrategySourceOut>(`/api/backtests/strategies/${encodeURIComponent(name)}/source`),
    startSweep: (request: SweepRequest) => post<SweepJobOut>('/api/sweeps', request),
    sweepJob: (id: string) => get<SweepJobOut>(`/api/sweeps/jobs/${encodeURIComponent(id)}`),
    sweeps: (limit = 50) => get<SweepSummaryOut[]>('/api/sweeps', { limit }),
    sweep: (id: string) => get<SweepDetailOut>(`/api/sweeps/${encodeURIComponent(id)}`),
    startWalkForward: (request: WalkForwardRequest) =>
      post<WalkForwardJobOut>('/api/walkforwards', request),
    walkForwardJob: (id: string) =>
      get<WalkForwardJobOut>(`/api/walkforwards/jobs/${encodeURIComponent(id)}`),
    walkForwards: (opts: { strategy?: string; limit?: number } = {}) =>
      get<WalkForwardSummaryOut[]>('/api/walkforwards', opts),
    walkForward: (id: string) =>
      get<WalkForwardDetailOut>(`/api/walkforwards/${encodeURIComponent(id)}`),
  }
}

export const api = createApi()
