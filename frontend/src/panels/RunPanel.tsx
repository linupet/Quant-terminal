import { useEffect, useMemo, useState } from 'react'
import { api } from '../api/client'
import type { RunDetailOut } from '../api/schema'
import { toBenchmarkLine, toDrawdown, toEquityLine } from '../charts/convert'
import { EquityChart } from '../charts/EquityChart'
import { formatPercent, formatTime } from '../lib/format'
import { useWorkspace } from '../workspace/WorkspaceContext'
import { EngineCheck } from './EngineCheck'
import { HoldoutStatus } from './HoldoutStatus'
import { MetricsTable } from './MetricsTable'
import { paramSummary } from './runs'

type Load = { id: string; run?: RunDetailOut; error?: string }

/** En körning: nyckeltal, kapitalkurva mot referensen, slutinnehav och inställningar. */
export function RunPanel({ id }: { id: string }) {
  const [load, setLoad] = useState<Load>({ id })
  const { openPanel } = useWorkspace()

  useEffect(() => {
    let alive = true
    api
      .backtest(id)
      .then((run) => alive && setLoad({ id, run }))
      .catch(
        (e: unknown) => alive && setLoad({ id, error: e instanceof Error ? e.message : String(e) }),
      )
    return () => {
      alive = false
    }
  }, [id])

  const run = load.id === id ? load.run : undefined
  const lines = useMemo(
    () =>
      run
        ? {
            equity: toEquityLine(run.equity),
            drawdown: toDrawdown(run.equity),
            benchmark: toBenchmarkLine(run.benchmark_equity),
          }
        : { equity: [], drawdown: [], benchmark: [] },
    [run],
  )

  if (load.error) {
    return (
      <div className="notice notice-error" role="alert">
        <p>{load.error}</p>
      </div>
    )
  }
  if (!run) return <div className="notice">Hämtar körningen …</div>

  const c = run.engine_config
  return (
    <div className="run-panel">
      <div className="chart-toolbar">
        <span className="amber chart-ticker">{run.strategy.toUpperCase()}</span>
        <span className="muted">{paramSummary(run.params)}</span>
        <span className="status-spacer" />
        {run.status === 'done' && (
          <button
            type="button"
            className="tool-button"
            onClick={() => openPanel('report', { id: run.id })}
            title="Månader, drawdowns, bidrag och affärer"
          >
            RAPPORT
          </button>
        )}
        <span className={run.status === 'failed' ? 'status-error' : 'muted'}>{run.status}</span>
        <span className="muted">{formatTime(run.created_at)}</span>
      </div>
      {run.error && (
        <div className="notice notice-error" role="alert">
          <p>{run.error}</p>
        </div>
      )}
      <div className="run-body">
        <div className="run-chart">
          <div className="legend">
            <span className="amber">━ {run.strategy}</span>
            {run.benchmark && run.benchmark_equity.length > 0 && (
              <span className="muted">━ {run.benchmark}</span>
            )}
            <span className="down">▬ drawdown</span>
          </div>
          <EquityChart
            equity={lines.equity}
            drawdown={lines.drawdown}
            benchmark={lines.benchmark}
            benchmarkName={run.benchmark}
          />
        </div>
        <div className="run-side">
          <h2 className="panel-heading">Nyckeltal</h2>
          {run.metrics ? (
            <>
              <p className="muted">
                {run.metrics.start} till {run.metrics.end} ({run.metrics.days} dagar)
              </p>
              <MetricsTable columns={[{ label: run.id, metrics: run.metrics }]} />
              {run.metrics.notes.map((n) => (
                <p key={n} className="muted">
                  Obs: {n}
                </p>
              ))}
            </>
          ) : (
            <p className="muted">Inga nyckeltal.</p>
          )}
          <h2 className="panel-heading">Slutinnehav</h2>
          {run.holdings.length ? (
            <table className="data-table data-table-compact">
              <tbody>
                {run.holdings.map((h) => (
                  <tr key={h.ticker}>
                    <td className="amber">{h.ticker}</td>
                    <td className="num">{formatPercent(h.weight, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="muted">Inga innehav (kassa).</p>
          )}
          <h2 className="panel-heading">Inställningar</h2>
          <dl className="kv">
            <dt>DATA</dt>
            <dd>
              {run.universe}, {run.snapshot}
            </dd>
            <dt>PERIOD</dt>
            <dd>
              {run.start ?? 'början'} till {run.end ?? 'slutet'}
              {run.start
                ? run.warmup
                  ? ' (data före start för signalerna)'
                  : ' (data klippt vid start)'
                : ''}
            </dd>
            <dt>HANDEL</dt>
            <dd>{c.delay_days} dag efter signal</dd>
            <dt>KOSTNADER</dt>
            <dd>
              courtage {c.commission_bps} bp, slippage {c.slippage_bps} bp
            </dd>
            <dt>EXPONERING</dt>
            <dd>
              max {c.max_gross}, blankning {c.allow_short ? 'ja' : 'nej'}
            </dd>
            <dt>MOTOR</dt>
            <dd>
              {run.engine === 'nautilus'
                ? `NautilusTrader, hela aktier, ${(run.capital ?? 0).toLocaleString('sv-SE')} USD`
                : 'vektoriserad'}
            </dd>
            <dt>TESTPERIOD</dt>
            <dd>
              {run.holdout ? (
                <span className="status-warn">ingår (titt registrerad) </span>
              ) : (
                'ingår inte · '
              )}
              <HoldoutStatus strategy={run.strategy} used={run.holdout} />
            </dd>
            <dt>AFFÄRER</dt>
            <dd>{run.trades}</dd>
            <dt>KOD</dt>
            <dd className="muted">
              git {run.git_commit?.slice(0, 12) ?? 'okänd'} · strategi {run.code_hash.slice(0, 12)}{' '}
              · motor {run.engine_hash.slice(0, 12)}
            </dd>
            <dt>ID</dt>
            <dd className="muted">{run.id}</dd>
          </dl>
          {run.warnings.map((w) => (
            <p key={w} className="status-warn">
              {w}
            </p>
          ))}
          {run.status === 'done' && (
            <>
              <h2 className="panel-heading">Motorjämförelse</h2>
              <EngineCheck key={run.id} runId={run.id} saved={run.engine_check ?? null} />
            </>
          )}
        </div>
      </div>
    </div>
  )
}
