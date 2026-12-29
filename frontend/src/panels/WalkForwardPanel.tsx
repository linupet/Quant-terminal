import '../lab/monacoSetup'
import Editor from '@monaco-editor/react'
import { useEffect, useMemo, useState } from 'react'
import { api } from '../api/client'
import type {
  StrategyOut,
  WalkForwardDetailOut,
  WalkForwardJobOut,
  WalkForwardRequest,
} from '../api/schema'
import { toBenchmarkLine, type Point } from '../charts/convert'
import { EquityChart } from '../charts/EquityChart'
import { editorFont, jsonDefaults } from '../lab/monacoSetup'
import { useJob, type JobApi } from '../lab/useJob'
import {
  defaultWalkForwardConfig,
  parseWalkForwardConfig,
  walkForwardSchema,
} from '../lab/walkforwardConfig'
import { formatNumber, formatPercent, signClass } from '../lib/format'
import { HoldoutStatus } from './HoldoutStatus'
import { fieldErrors, paramSummary } from './runs'

const CONFIG_URI = 'inmemory://walkforward/installningar.json'

const JOB: JobApi<WalkForwardRequest, WalkForwardJobOut, WalkForwardDetailOut> = {
  start: (request) => api.startWalkForward(request),
  job: (id) => api.walkForwardJob(id),
  result: (id) => api.walkForward(id),
  wsPath: '/api/ws/walkforwards/',
  resultKey: 'walkforward_id',
  label: 'walk-forward',
}

/** Bara parametrarna som varierar i rutnätet, så att tabellen blir läsbar. */
function varying(params: Record<string, unknown>, grid: Record<string, unknown[]>): string {
  const keys = Object.entries(grid)
    .filter(([, v]) => new Set(v).size > 1)
    .map(([k]) => k)
  const shown = keys.length ? Object.fromEntries(keys.map((k) => [k, params[k]])) : params
  return paramSummary(shown as Record<string, string | number | boolean>)
}

function Result({ wf }: { wf: WalkForwardDetailOut }) {
  const lines = useMemo(() => {
    const equity: Point[] = wf.equity.map((p) => ({ time: p.day, value: p.equity }))
    const drawdown: Point[] = wf.equity.map((p) => ({ time: p.day, value: p.drawdown * 100 }))
    return { equity, drawdown, benchmark: toBenchmarkLine(wf.benchmark_equity) }
  }, [wf])
  const m = wf.metrics
  const efficiencyClass =
    wf.efficiency == null ? 'muted' : wf.efficiency >= 0.5 ? 'up' : 'status-warn'
  return (
    <div className="wf-result">
      <p className="wf-summary">
        <span className="amber">UTANFÖR URVALET</span> {m.start} till {m.end} · Sharpe{' '}
        {formatNumber(m.sharpe)} · CAGR{' '}
        <span className={signClass(m.cagr)}>{formatPercent(m.cagr, 1, true)}</span> · max DD{' '}
        <span className="down">{formatPercent(m.max_drawdown, 1)}</span> · Sharpe i träningen{' '}
        {formatNumber(wf.train_sharpe_mean)} ·{' '}
        <span
          className={efficiencyClass}
          title="Sharpe utanför urvalet delat med snittet i träningen"
        >
          effektivitet {formatNumber(wf.efficiency)}
        </span>{' '}
        · {wf.distinct_params} olika val på {wf.windows} fönster
      </p>
      {wf.warnings
        .filter((w) => !w.startsWith('Överlevnadsbias'))
        .map((w) => (
          <p key={w} className="status-warn">
            {w}
          </p>
        ))}
      <div className="wf-chart">
        <div className="legend">
          <span className="amber">━ utanför urvalet</span>
          {wf.benchmark && lines.benchmark.length > 0 && (
            <span className="muted">━ {wf.benchmark}</span>
          )}
          <span className="down">▬ drawdown</span>
        </div>
        <EquityChart
          equity={lines.equity}
          drawdown={lines.drawdown}
          benchmark={lines.benchmark}
          benchmarkName={wf.benchmark}
        />
      </div>
      <table className="data-table data-table-compact wf-windows" aria-label="Fönster">
        <thead>
          <tr>
            <th className="num">#</th>
            <th>TRÄNING</th>
            <th>TEST</th>
            <th>VALD VARIANT</th>
            <th className="num">SHARPE IN</th>
            <th className="num">SHARPE UT</th>
            <th className="num">AVK UT</th>
            <th className="num">MAX DD UT</th>
          </tr>
        </thead>
        <tbody>
          {wf.window_results.map((w) => (
            <tr key={w.index}>
              <td className="num">{w.index + 1}</td>
              <td className="muted">
                {w.train_start} – {w.train_end}
              </td>
              <td>
                {w.test_start} – {w.test_end}
              </td>
              <td className="amber">{varying(w.params, wf.grid)}</td>
              <td className="num">{formatNumber(w.train_sharpe)}</td>
              <td className={`num ${signClass(w.test_sharpe)}`}>{formatNumber(w.test_sharpe)}</td>
              <td className={`num ${signClass(w.test_total_return)}`}>
                {formatPercent(w.test_total_return, 1, true)}
              </td>
              <td className="num down">{formatPercent(w.test_max_drawdown, 1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted">
        {wf.id} · {formatNumber(wf.seconds, 1)} s · {wf.variants_tested_total} varianter av{' '}
        {wf.strategy} prövade totalt · kod {wf.code_hash.slice(0, 12)}
      </p>
    </div>
  )
}

/** Walk-forward (#72, #76): välj variant i träningen, pröva på data som valet inte har sett. */
export default function WalkForwardPanel({ strategy: initial }: { strategy?: string }) {
  const [strategies, setStrategies] = useState<StrategyOut[] | null>(null)
  const [name, setName] = useState(initial ?? 'momentum')
  const [text, setText] = useState('')
  const { state, start, show } = useJob(JOB)

  const strategy = strategies?.find((s) => s.name === name) ?? strategies?.[0]

  useEffect(() => {
    void api.strategies().then(setStrategies, () => setStrategies([]))
  }, [])

  const [seenInitial, setSeenInitial] = useState(initial)
  if (initial !== seenInitial) {
    setSeenInitial(initial)
    if (initial) setName(initial)
  }

  const [loadedFor, setLoadedFor] = useState<string | null>(null)
  if (strategy && loadedFor !== strategy.name) {
    setLoadedFor(strategy.name)
    setText(JSON.stringify(defaultWalkForwardConfig(strategy), null, 2))
  }
  useEffect(() => {
    if (!strategy) return
    let alive = true
    jsonDefaults.setDiagnosticsOptions({
      validate: true,
      schemas: [
        {
          uri: `schema://walkforward/${strategy.name}`,
          fileMatch: [CONFIG_URI],
          schema: walkForwardSchema(strategy),
        },
      ],
    })
    // Den senaste sparade analysen för strategin visas direkt.
    void api
      .walkForwards({ strategy: strategy.name, limit: 1 })
      .then((list) => (list[0] && alive ? api.walkForward(list[0].id) : null))
      .then((detail) => detail && alive && show(detail))
      .catch(() => {})
    return () => {
      alive = false
    }
  }, [strategy, show])

  const parsed = useMemo(() => parseWalkForwardConfig(text), [text])
  const running = state.phase === 'running'
  const errors =
    state.phase === 'failed' && strategy
      ? fieldErrors(
          state.error,
          strategy.params.map((p) => p.name),
        )
      : null
  const result =
    state.phase === 'done' && state.result.strategy === strategy?.name ? state.result : null

  if (!strategies) return <div className="notice">Laddar walk-forward …</div>
  if (!strategy)
    return (
      <div className="notice notice-error" role="alert">
        Inga strategier hittades.
      </div>
    )

  const progress = state.phase === 'running' ? state.job : null
  return (
    <div className="wf">
      <div className="chart-toolbar">
        <select
          aria-label="Strategi"
          value={strategy.name}
          onChange={(e) => setName(e.target.value)}
        >
          {strategies.map((s) => (
            <option key={s.name}>{s.name}</option>
          ))}
        </select>
        <button
          type="button"
          className="primary-button"
          disabled={!parsed.ok || running}
          onClick={() => parsed.ok && void start({ strategy: strategy.name, ...parsed.config })}
        >
          {running ? 'KÖR …' : 'KÖR WALK-FORWARD'}
        </button>
        {parsed.ok ? (
          <span className="muted">{parsed.variants} varianter per fönster</span>
        ) : (
          <span className="status-error" role="alert">
            {parsed.error}
          </span>
        )}
        {progress && (
          <span className="sweep-progress" aria-label="Förlopp">
            <span className="meter">
              <span style={{ width: `${(100 * progress.done) / Math.max(progress.total, 1)}%` }} />
            </span>
            {progress.done}/{progress.total}
          </span>
        )}
        <span className="status-spacer" />
        <HoldoutStatus strategy={strategy.name} />
        <button
          type="button"
          className="tool-button"
          onClick={() => setText(JSON.stringify(defaultWalkForwardConfig(strategy), null, 2))}
        >
          STANDARD
        </button>
      </div>
      <div className="wf-body">
        <section className="wf-config" aria-label="Inställningar">
          <div className="lab-heading">
            <span className="amber">INSTÄLLNINGAR (JSON)</span>
            <span className="muted">
              grid som i svepet · train_months · test_months · anchored · select_by
            </span>
          </div>
          <div className="lab-config">
            <Editor
              language="json"
              theme="quant"
              path={CONFIG_URI}
              value={text}
              onChange={(v) => setText(v ?? '')}
              options={{
                minimap: { enabled: false },
                fontFamily: editorFont(),
                fontSize: 12,
                scrollBeyondLastLine: false,
                ariaLabel: 'Walk-forwardens inställningar',
              }}
            />
          </div>
          <p className="muted wf-help">
            I varje fönster väljs den bästa varianten på träningsperioden och körs på testperioden
            direkt efter. Kurvan till höger består bara av testperioderna. Analysen slutar före den
            avskilda testperioden.
          </p>
        </section>
        <section className="wf-results" aria-label="Resultat">
          {errors && (
            <div className="notice notice-error" role="alert">
              {[
                ...Object.entries(errors.fields).map(([k, v]) => `${k}: ${v}`),
                ...errors.general,
              ].map((e) => (
                <p key={e}>{e}</p>
              ))}
            </div>
          )}
          {result ? (
            <Result wf={result} />
          ) : (
            !errors && (
              <div className="notice">
                <p>
                  Ingen walk-forward för {strategy.name} än. Tryck{' '}
                  <span className="amber">KÖR WALK-FORWARD</span>.
                </p>
              </div>
            )
          )}
        </section>
      </div>
    </div>
  )
}
