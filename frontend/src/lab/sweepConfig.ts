// Svepets inställningar som JSON i labbet: standardvärden, schema och tolkning.
// Rena funktioner med tester.
import type { ParamOut, StrategyOut } from '../api/schema'

export type Scalar = number | boolean | string

export type SweepConfig = {
  grid: Record<string, Scalar[]>
  params?: Record<string, Scalar>
  start?: string | null
  end?: string | null
  delay_days?: number
  commission_bps?: number
  slippage_bps?: number
  max_gross?: number
  allow_short?: boolean
  benchmark?: string | null
  workers?: number
}

const MAX_VARIANTS = 100_000

function clamp(p: ParamOut, x: number): number {
  const lo = p.minimum ?? -Infinity
  const hi = p.maximum ?? Infinity
  return Math.min(hi, Math.max(lo, x))
}

/** Tre värden runt standardvärdet (hälften, standard, en och en halv gång), inom gränserna. */
export function suggestValues(p: ParamOut): Scalar[] {
  const d = Number(p.default)
  if ((p.type !== 'int' && p.type !== 'float') || !Number.isFinite(d) || d === 0) return [p.default]
  const round = (x: number) => (p.type === 'int' ? Math.round(x) : Math.round(x * 1e4) / 1e4)
  return [...new Set([round(clamp(p, d * 0.5)), d, round(clamp(p, d * 1.5))])].sort((a, b) => a - b)
}

/** Standardsvep: de två första talparametrarna varieras, övriga hålls fasta. */
export function defaultSweepConfig(strategy: StrategyOut): SweepConfig {
  const numeric = strategy.params.filter((p) => p.type === 'int' || p.type === 'float').slice(0, 2)
  const grid: Record<string, Scalar[]> = {}
  const params: Record<string, Scalar> = {}
  for (const p of strategy.params) {
    if (numeric.includes(p)) grid[p.name] = suggestValues(p)
    else params[p.name] = p.default
  }
  if (Object.keys(grid).length === 0 && strategy.params[0]) {
    const first = strategy.params[0]
    grid[first.name] = [first.default]
    delete params[first.name]
  }
  return {
    grid,
    params,
    start: null,
    end: null,
    delay_days: 1,
    commission_bps: 1,
    slippage_bps: 5,
    max_gross: 1,
    benchmark: 'SMH',
  }
}

function itemSchema(p: ParamOut): Record<string, unknown> {
  const base: Record<string, unknown> = { description: p.description }
  if (p.type === 'bool') return { ...base, type: 'boolean' }
  if (p.type === 'str')
    return p.choices.length ? { ...base, enum: p.choices } : { ...base, type: 'string' }
  return {
    ...base,
    type: p.type === 'int' ? 'integer' : 'number',
    ...(p.minimum !== null ? { minimum: p.minimum } : {}),
    ...(p.maximum !== null ? { maximum: p.maximum } : {}),
  }
}

const DATE = {
  type: ['string', 'null'],
  pattern: '^\\d{4}-\\d{2}-\\d{2}$',
  description: 'ÅÅÅÅ-MM-DD',
}

/** JSON-schema för editorn: okända parametrar, fel typ och värden utanför gränserna markeras. */
export function sweepSchema(strategy: StrategyOut): Record<string, unknown> {
  const items = Object.fromEntries(strategy.params.map((p) => [p.name, itemSchema(p)]))
  return {
    type: 'object',
    additionalProperties: false,
    required: ['grid'],
    properties: {
      grid: {
        type: 'object',
        description: 'Parametrar att svepa: varje parameter får en lista med värden',
        additionalProperties: false,
        minProperties: 1,
        properties: Object.fromEntries(
          Object.entries(items).map(([k, v]) => [k, { type: 'array', minItems: 1, items: v }]),
        ),
      },
      params: {
        type: 'object',
        description: 'Fasta parametrar',
        additionalProperties: false,
        properties: items,
      },
      start: { ...DATE, description: 'Första handelsdag (äldre data används för signalerna)' },
      end: DATE,
      delay_days: { type: 'integer', minimum: 1, maximum: 20 },
      commission_bps: { type: 'number', minimum: 0, maximum: 1000 },
      slippage_bps: { type: 'number', minimum: 0, maximum: 1000 },
      max_gross: { type: 'number', exclusiveMinimum: 0, maximum: 10 },
      allow_short: { type: 'boolean' },
      benchmark: { type: ['string', 'null'] },
      workers: {
        type: 'integer',
        minimum: 1,
        maximum: 64,
        description: 'Antal processer (standard: alla kärnor)',
      },
    },
  }
}

export type ParsedSweep =
  { ok: true; config: SweepConfig; variants: number } | { ok: false; error: string }

/** Antal varianter i rutnätet (unika värden per parameter, multiplicerat). */
export function countVariants(grid: Record<string, Scalar[]>): number {
  return Object.values(grid).reduce((n, values) => n * new Set(values).size, 1)
}

/** Tolkar editorns text. Fel i JSON eller form förklaras; värdena kontrolleras av servern. */
export function parseSweepConfig(text: string): ParsedSweep {
  let raw: unknown
  try {
    raw = JSON.parse(text)
  } catch (e) {
    return { ok: false, error: `Ogiltig JSON: ${e instanceof Error ? e.message : String(e)}` }
  }
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    return { ok: false, error: 'Inställningarna ska vara ett objekt med minst "grid"' }
  }
  const grid = (raw as { grid?: unknown }).grid
  if (
    typeof grid !== 'object' ||
    grid === null ||
    Array.isArray(grid) ||
    Object.keys(grid).length === 0
  ) {
    return {
      ok: false,
      error: '"grid" ska vara ett objekt med minst en parameter, till exempel {"top_n": [3, 5, 8]}',
    }
  }
  for (const [name, values] of Object.entries(grid)) {
    if (!Array.isArray(values) || values.length === 0) {
      return { ok: false, error: `"grid.${name}" ska vara en lista med minst ett värde` }
    }
  }
  const config = raw as SweepConfig
  const variants = countVariants(config.grid)
  if (variants > MAX_VARIANTS) {
    return { ok: false, error: `${variants} varianter är fler än gränsen ${MAX_VARIANTS}` }
  }
  return { ok: true, config, variants }
}
