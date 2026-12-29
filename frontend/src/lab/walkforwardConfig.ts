// Walk-forwardens inställningar som JSON (#76): rutnätet som i svepet, plus fönstren.
import type { StrategyOut } from '../api/schema'
import { defaultSweepConfig, parseSweepConfig, sweepSchema, type SweepConfig } from './sweepConfig'

export const SELECT_BY = ['sharpe', 'sortino', 'cagr', 'calmar', 'total_return', 'max_drawdown']

export type WalkForwardConfig = SweepConfig & {
  train_months?: number
  test_months?: number
  anchored?: boolean
  select_by?: string
}

export function defaultWalkForwardConfig(strategy: StrategyOut): WalkForwardConfig {
  return {
    ...defaultSweepConfig(strategy),
    train_months: 36,
    test_months: 12,
    anchored: false,
    select_by: 'sharpe',
  }
}

/** Svepets schema plus fönstren. */
export function walkForwardSchema(strategy: StrategyOut): Record<string, unknown> {
  const base = sweepSchema(strategy)
  return {
    ...base,
    properties: {
      ...(base.properties as Record<string, unknown>),
      train_months: {
        type: 'integer',
        minimum: 1,
        maximum: 240,
        description: 'Träningsperiodens längd i månader',
      },
      test_months: {
        type: 'integer',
        minimum: 1,
        maximum: 120,
        description: 'Testperiodens längd i månader, och hur långt fönstret flyttas',
      },
      anchored: {
        type: 'boolean',
        description: 'Växande träning från start i stället för rullande',
      },
      select_by: { enum: SELECT_BY, description: 'Nyckeltalet som varianten väljs på' },
    },
  }
}

export type ParsedWalkForward =
  { ok: true; config: WalkForwardConfig; variants: number } | { ok: false; error: string }

export function parseWalkForwardConfig(text: string): ParsedWalkForward {
  const parsed = parseSweepConfig(text)
  if (!parsed.ok) return parsed
  const config = parsed.config as WalkForwardConfig
  for (const key of ['train_months', 'test_months'] as const) {
    const v = config[key]
    if (v !== undefined && (!Number.isInteger(v) || v < 1)) {
      return { ok: false, error: `"${key}" ska vara ett heltal, minst 1` }
    }
  }
  if (config.select_by !== undefined && !SELECT_BY.includes(config.select_by)) {
    return { ok: false, error: `"select_by" ska vara ett av ${SELECT_BY.join(', ')}` }
  }
  return { ok: true, config, variants: parsed.variants }
}
