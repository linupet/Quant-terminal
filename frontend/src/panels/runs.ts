// Hjälpfunktioner för backtestpanelerna. Rena funktioner med tester.
import { ApiError } from '../api/client'
import type { MetricsOut, ParamOut, RunRequest, StrategyOut } from '../api/schema'
import { formatNumber, formatPercent } from '../lib/format'

export type ParamValue = number | boolean | string

/** Parametrar i kort form: "lookback=252 skip=21 top_n=5". */
export function paramSummary(params: Record<string, ParamValue>): string {
  return Object.entries(params)
    .map(([k, v]) => `${k}=${String(v)}`)
    .join(' ')
}

export type MetricRow = {
  key: keyof MetricsOut
  label: string
  kind: 'pct' | 'num' | 'int' | 'times'
}

export const METRIC_ROWS: MetricRow[] = [
  { key: 'total_return', label: 'Total avkastning', kind: 'pct' },
  { key: 'cagr', label: 'CAGR', kind: 'pct' },
  { key: 'volatility', label: 'Volatilitet', kind: 'pct' },
  { key: 'sharpe', label: 'Sharpe', kind: 'num' },
  { key: 'sortino', label: 'Sortino', kind: 'num' },
  { key: 'max_drawdown', label: 'Max drawdown', kind: 'pct' },
  { key: 'max_drawdown_days', label: 'Längsta tid under topp (dagar)', kind: 'int' },
  { key: 'calmar', label: 'Calmar', kind: 'num' },
  { key: 'turnover_per_year', label: 'Omsättning per år', kind: 'times' },
  { key: 'costs_per_year', label: 'Kostnader per år', kind: 'pct' },
  { key: 'win_rate', label: 'Andel vinstdagar', kind: 'pct' },
]

export const BENCHMARK_ROWS: MetricRow[] = [
  { key: 'beta', label: 'Beta', kind: 'num' },
  { key: 'alpha', label: 'Alfa (per år)', kind: 'pct' },
  { key: 'tracking_error', label: 'Tracking error', kind: 'pct' },
  { key: 'information_ratio', label: 'Information ratio', kind: 'num' },
]

export function formatMetric(row: MetricRow, value: unknown): string {
  const v = typeof value === 'number' ? value : null
  switch (row.kind) {
    case 'pct':
      return formatPercent(v, 2)
    case 'int':
      return formatNumber(v, 0)
    case 'times':
      return v === null ? '–' : `${formatNumber(v, 2)}\u00a0ggr`
    case 'num':
      return formatNumber(v, 2)
  }
}

// --- Formuläret ---

export type EngineFields = {
  start: string
  end: string
  delay_days: string
  commission_bps: string
  slippage_bps: string
  max_gross: string
  allow_short: boolean
  benchmark: string
}

export const DEFAULT_ENGINE: EngineFields = {
  start: '',
  end: '',
  delay_days: '1',
  commission_bps: '1',
  slippage_bps: '5',
  max_gross: '1',
  allow_short: false,
  benchmark: 'SMH',
}

/** Formulärets startvärden för en strategi: parametrarnas standardvärden som text. */
export function defaultParams(strategy: StrategyOut): Record<string, string | boolean> {
  return Object.fromEntries(
    strategy.params.map((p) => [
      p.name,
      p.type === 'bool' ? Boolean(p.default) : String(p.default),
    ]),
  )
}

/** Värdet ur ett fält i den typ parametern har. Ogiltiga tal skickas som text, så att
 * servern svarar med samma felmeddelande som kommandoraden. */
function paramValue(p: ParamOut, raw: string | boolean): ParamValue {
  if (p.type === 'bool') return Boolean(raw)
  const text = String(raw).trim().replace(',', '.')
  if (p.type === 'int' || p.type === 'float') {
    const n = Number(text)
    return text !== '' && Number.isFinite(n) ? n : String(raw)
  }
  return String(raw)
}

export function buildRequest(
  strategy: StrategyOut,
  params: Record<string, string | boolean>,
  engine: EngineFields,
): RunRequest {
  const num = (s: string) => Number(s.trim().replace(',', '.'))
  return {
    strategy: strategy.name,
    params: Object.fromEntries(
      strategy.params.map((p) => [p.name, paramValue(p, params[p.name] ?? p.default)]),
    ),
    start: engine.start || null,
    end: engine.end || null,
    delay_days: num(engine.delay_days),
    commission_bps: num(engine.commission_bps),
    slippage_bps: num(engine.slippage_bps),
    max_gross: num(engine.max_gross),
    allow_short: engine.allow_short,
    benchmark: engine.benchmark.trim() ? engine.benchmark.trim().toUpperCase() : null,
  }
}

export type FieldErrors = { fields: Record<string, string>; general: string[] }

/**
 * Fördelar ett fel från API:t på formulärets fält. Valideringsfel har `loc`
 * (["body", "delay_days"] eller ["body", "params", "top_n"]); strategins egna fel
 * börjar med parameterns namn ("top_n: 0 är mindre än minsta tillåtna 1").
 */
export function fieldErrors(error: unknown, paramNames: string[]): FieldErrors {
  const out: FieldErrors = { fields: {}, general: [] }
  if (!(error instanceof ApiError)) {
    out.general.push(error instanceof Error ? error.message : String(error))
    return out
  }
  const { detail } = error
  if (Array.isArray(detail)) {
    for (const d of detail as { loc?: (string | number)[]; msg?: string }[]) {
      const field = String(d.loc?.at(-1) ?? '')
      if (field && field !== 'body') out.fields[field] = d.msg ?? 'ogiltigt värde'
      else out.general.push(d.msg ?? error.message)
    }
    return out
  }
  const text = typeof detail === 'string' ? detail : error.message
  const m = /^([a-z_][a-z0-9_]*): (.+)$/i.exec(text)
  if (m && paramNames.includes(m[1]!)) {
    out.fields[m[1]!] = m[2]!
  } else if (/^start måste/.test(text)) {
    out.fields.start = text
  } else {
    out.general.push(text)
  }
  return out
}
