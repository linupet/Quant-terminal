import { useEffect, useMemo, useState } from 'react'
import { api } from '../api/client'
import type { RunDetailOut } from '../api/schema'
import { CompareChart } from '../charts/CompareChart'
import { toEquityLine } from '../charts/convert'
import { chartColors } from '../charts/theme'
import { MetricsTable } from './MetricsTable'
import { paramSummary } from './runs'

/** Strategi och slutet av id:t, som är unikt även för körningar från samma minut. */
const label = (r: RunDetailOut) => `${r.strategy} ·${r.id.slice(-6)}`

function palette(): string[] {
  const c = chartColors()
  return [c.amber, '#6cb6ff', c.up, '#ffd166', c.down, '#c792ea', '#80cbc4']
}

type Load = { key: string; runs: RunDetailOut[]; errors: string[] }

/** Jämförelse av två eller fler körningar: kapitalkurvor i samma graf och nyckeltal sida vid sida. */
export function ComparePanel({ ids }: { ids: string[] }) {
  const key = ids.join(',')
  const [load, setLoad] = useState<Load>({ key: '', runs: [], errors: [] })

  useEffect(() => {
    let alive = true
    void Promise.allSettled(ids.map((id) => api.backtest(id))).then((results) => {
      if (!alive) return
      setLoad({
        key,
        runs: results.flatMap((r) => (r.status === 'fulfilled' ? [r.value] : [])),
        errors: results.flatMap((r, i) =>
          r.status === 'rejected' ? [`${ids[i]}: ${String(r.reason)}`] : [],
        ),
      })
    })
    return () => {
      alive = false
    }
  }, [ids, key])

  const loaded = load.key === key
  const lines = useMemo(() => {
    const colors = palette()
    return load.runs.map((r, i) => ({
      name: label(r),
      points: toEquityLine(r.equity),
      color: colors[i % colors.length]!,
    }))
  }, [load.runs])

  if (!loaded) return <div className="notice">Hämtar körningar …</div>

  return (
    <div className="run-panel">
      <div className="chart-toolbar">
        <span className="amber chart-ticker">JÄMFÖRELSE</span>
        <span className="muted">
          {load.runs.length} körningar · kapitalet startar på 1,0 för var och en
        </span>
      </div>
      {load.errors.length > 0 && (
        <div className="notice notice-error" role="alert">
          {load.errors.map((e) => (
            <p key={e}>{e}</p>
          ))}
        </div>
      )}
      <div className="run-body run-body-wide">
        <div className="run-chart">
          <div className="legend">
            {lines.map((l) => (
              <span key={l.name} style={{ color: l.color }}>
                ━ {l.name}
              </span>
            ))}
          </div>
          <CompareChart lines={lines} />
        </div>
        <div className="run-side">
          <h2 className="panel-heading">Nyckeltal</h2>
          <MetricsTable
            columns={load.runs.map((r) => ({
              label: label(r),
              metrics: r.metrics,
            }))}
          />
          <h2 className="panel-heading">Parametrar</h2>
          <table className="data-table data-table-compact">
            <tbody>
              {load.runs.map((r, i) => (
                <tr key={r.id}>
                  <td style={{ color: lines[i]?.color }}>{label(r)}</td>
                  <td className="muted">{paramSummary(r.params)}</td>
                  <td className="muted">
                    {r.metrics ? `${r.metrics.start} – ${r.metrics.end}` : ''}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
