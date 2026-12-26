import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { api } from '../api/client'
import type { ParamOut, StrategyOut } from '../api/schema'
import { useWorkspace } from '../workspace/WorkspaceContext'
import {
  buildRequest,
  DEFAULT_ENGINE,
  defaultParams,
  fieldErrors,
  type EngineFields,
  type FieldErrors,
} from './runs'

const NO_ERRORS: FieldErrors = { fields: {}, general: [] }

function ParamInput({
  param,
  value,
  error,
  onChange,
}: {
  param: ParamOut
  value: string | boolean
  error?: string
  onChange: (v: string | boolean) => void
}) {
  const id = `param-${param.name}`
  const limits = [
    param.minimum !== null ? `min ${param.minimum}` : '',
    param.maximum !== null ? `max ${param.maximum}` : '',
  ]
    .filter(Boolean)
    .join(', ')
  let input
  if (param.type === 'bool') {
    input = (
      <input
        id={id}
        type="checkbox"
        checked={Boolean(value)}
        onChange={(e) => onChange(e.target.checked)}
      />
    )
  } else if (param.choices.length) {
    input = (
      <select id={id} value={String(value)} onChange={(e) => onChange(e.target.value)}>
        {param.choices.map((c) => (
          <option key={c}>{c}</option>
        ))}
      </select>
    )
  } else {
    input = (
      <input
        id={id}
        inputMode={param.type === 'str' ? 'text' : 'decimal'}
        value={String(value)}
        aria-invalid={Boolean(error)}
        aria-describedby={`${id}-help`}
        onChange={(e) => onChange(e.target.value)}
      />
    )
  }
  return (
    <div className={`field ${error ? 'field-error' : ''}`}>
      <label htmlFor={id}>{param.name}</label>
      {input}
      <span id={`${id}-help`} className={error ? 'status-error' : 'muted'}>
        {error ?? `${param.description}${limits ? ` (${limits})` : ''}`}
      </span>
    </div>
  )
}

const ENGINE_LABELS: [keyof EngineFields, string, string][] = [
  ['start', 'Start', 'Första handelsdag, ÅÅÅÅ-MM-DD (tom = hela historiken)'],
  ['end', 'Slut', 'Sista dag, ÅÅÅÅ-MM-DD (tom = senaste)'],
  ['delay_days', 'Fördröjning', 'Handelsdagar mellan signal och handel (minst 1)'],
  ['commission_bps', 'Courtage', 'Baspunkter på handlad andel'],
  ['slippage_bps', 'Slippage', 'Baspunkter på handlad andel'],
  ['max_gross', 'Max exponering', 'Högsta summa av absoluta vikter'],
  ['benchmark', 'Referens', 'Till exempel SMH (tom = ingen)'],
]

/** Ny backtest: formulär byggt från strategins parametrar, med serverns felmeddelanden vid fälten. */
export function BacktestPanel({ strategy: initial }: { strategy?: string }) {
  const { openPanel } = useWorkspace()
  const [strategies, setStrategies] = useState<StrategyOut[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [name, setName] = useState(initial ?? '')
  const [params, setParams] = useState<Record<string, string | boolean>>({})
  const [engine, setEngine] = useState<EngineFields>(DEFAULT_ENGINE)
  const [errors, setErrors] = useState<FieldErrors>(NO_ERRORS)
  const [running, setRunning] = useState(false)
  const [lastRun, setLastRun] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    api
      .strategies()
      .then((list) => alive && setStrategies(list))
      .catch((e: unknown) => alive && setLoadError(e instanceof Error ? e.message : String(e)))
    return () => {
      alive = false
    }
  }, [])

  const strategy = useMemo(
    () => strategies?.find((s) => s.name === (name || initial)) ?? strategies?.[0],
    [strategies, name, initial],
  )

  // Nya standardvärden när strategin byts (även när kommandot BT byter strategi).
  const [paramsFor, setParamsFor] = useState<string | null>(null)
  if (strategy && paramsFor !== strategy.name) {
    setParamsFor(strategy.name)
    setParams(defaultParams(strategy))
    setEngine((e) => ({ ...e, allow_short: strategy.allow_short }))
    setErrors(NO_ERRORS)
  }
  // Kommandot BT <strategi> på en öppen panel byter strategi. Användarens eget val i
  // listan ändrar inte parametern, så det skrivs aldrig över.
  const [seenInitial, setSeenInitial] = useState(initial)
  if (initial !== seenInitial) {
    setSeenInitial(initial)
    if (initial) setName(initial)
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!strategy) return
    setRunning(true)
    setErrors(NO_ERRORS)
    try {
      const run = await api.runBacktest(buildRequest(strategy, params, engine))
      setLastRun(run.id)
      openPanel('run', { id: run.id })
    } catch (err) {
      setErrors(
        fieldErrors(
          err,
          strategy.params.map((p) => p.name),
        ),
      )
    } finally {
      setRunning(false)
    }
  }

  if (loadError) {
    return (
      <div className="notice notice-error" role="alert">
        <p>Kunde inte hämta strategierna: {loadError}</p>
      </div>
    )
  }
  if (!strategies || !strategy) return <div className="notice">Hämtar strategier …</div>

  return (
    <form className="backtest-form" onSubmit={(e) => void submit(e)} noValidate>
      <div className="field">
        <label htmlFor="strategy">Strategi</label>
        <select id="strategy" value={strategy.name} onChange={(e) => setName(e.target.value)}>
          {strategies.map((s) => (
            <option key={s.name} value={s.name}>
              {s.name}
            </option>
          ))}
        </select>
        <span className="muted">
          {strategy.description}
          {strategy.allow_short ? ' · blankar' : ''}
        </span>
      </div>

      <h2 className="panel-heading">Parametrar</h2>
      {strategy.params.map((p) => (
        <ParamInput
          key={p.name}
          param={p}
          value={params[p.name] ?? String(p.default)}
          error={errors.fields[p.name]}
          onChange={(v) => setParams((prev) => ({ ...prev, [p.name]: v }))}
        />
      ))}

      <h2 className="panel-heading">Period och motor</h2>
      {ENGINE_LABELS.map(([key, label, help]) => (
        <div key={key} className={`field ${errors.fields[key] ? 'field-error' : ''}`}>
          <label htmlFor={`engine-${key}`}>{label}</label>
          <input
            id={`engine-${key}`}
            value={String(engine[key])}
            aria-invalid={Boolean(errors.fields[key])}
            onChange={(e) => setEngine((prev) => ({ ...prev, [key]: e.target.value }))}
          />
          <span className={errors.fields[key] ? 'status-error' : 'muted'}>
            {errors.fields[key] ?? help}
          </span>
        </div>
      ))}
      <div className="field">
        <label htmlFor="engine-allow_short">Blankning</label>
        <input
          id="engine-allow_short"
          type="checkbox"
          checked={engine.allow_short}
          onChange={(e) => setEngine((prev) => ({ ...prev, allow_short: e.target.checked }))}
        />
        <span className="muted">
          Tillåt negativa vikter (sätts alltid för strategier som blankar)
        </span>
      </div>

      {errors.general.map((g) => (
        <p key={g} className="status-error" role="alert">
          {g}
        </p>
      ))}
      <div className="form-actions">
        <button type="submit" className="primary-button" disabled={running}>
          {running ? 'KÖR …' : 'KÖR BACKTEST'}
        </button>
        <button
          type="button"
          className="tool-button"
          onClick={() => {
            setParams(defaultParams(strategy))
            setEngine({ ...DEFAULT_ENGINE, allow_short: strategy.allow_short })
            setErrors(NO_ERRORS)
          }}
        >
          STANDARDVÄRDEN
        </button>
        {lastRun && <span className="muted">Senaste: {lastRun}</span>}
      </div>
    </form>
  )
}
