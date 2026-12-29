import { useState } from 'react'
import { api, ApiError } from '../api/client'
import type { EngineComparison, EngineSide } from '../api/schema'
import { formatNumber, formatPercent } from '../lib/format'

function engineName(e: string): string {
  return e === 'nautilus' ? 'NAUTILUS' : 'VEKTOR'
}

function Table({ check }: { check: EngineComparison }) {
  const rows: [string, (s: EngineSide) => string][] = [
    ['Total avkastning', (s) => formatPercent(s.total_return, 2)],
    ['CAGR', (s) => formatPercent(s.cagr, 2)],
    ['Sharpe', (s) => formatNumber(s.sharpe)],
    ['Kostnader', (s) => formatPercent(s.costs, 2)],
    ['Omsättning', (s) => formatNumber(s.turnover)],
  ]
  return (
    <table className="data-table data-table-compact" aria-label="Motorjämförelse">
      <thead>
        <tr>
          <th />
          <th className="num">{engineName(check.base.engine)}</th>
          <th className="num">{engineName(check.other.engine)}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, get]) => (
          <tr key={label}>
            <td>{label}</td>
            <td className="num">{get(check.base)}</td>
            <td className="num">{get(check.other)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** Jämförelse med den andra motorn (#74, #76): sparad, eller körs med knappen. */
export function EngineCheck({ runId, saved }: { runId: string; saved: EngineComparison | null }) {
  const [check, setCheck] = useState<EngineComparison | null>(saved)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function run() {
    setBusy(true)
    setError(null)
    try {
      setCheck(await api.engineCheck(runId))
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 503
          ? 'NautilusTrader finns inte i den här miljön. Det ingår i Docker-avbilden (make up).'
          : e instanceof Error
            ? e.message
            : String(e),
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="engine-check">
      <p>
        <button type="button" className="tool-button" disabled={busy} onClick={() => void run()}>
          {busy ? 'JÄMFÖR …' : check ? 'JÄMFÖR IGEN' : 'JÄMFÖR MOTORER'}
        </button>{' '}
        <span className="muted">kör om i den andra motorn, med hela aktier och kassa</span>
      </p>
      {error && (
        <p className="status-error" role="alert">
          {error}
        </p>
      )}
      {check && (
        <>
          <Table check={check} />
          <p className="muted">
            Korrelation per dag{' '}
            {check.correlation == null ? '–' : formatNumber(check.correlation, 5)}, största skillnad
            i kapitalkurvan {formatPercent(check.max_equity_difference, 2)}
            {check.capital ? `, startkapital ${check.capital.toLocaleString('sv-SE')} USD` : ''}.
          </p>
          {check.ok ? (
            <p className="up">Inom gränserna: motorerna ger samma bild.</p>
          ) : (
            <div className="status-warn" role="status">
              <p>Motorerna skiljer sig mer än gränserna tillåter:</p>
              <ul>
                {(check.problems ?? []).map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ul>
              <p className="muted">Vanliga orsaker:</p>
              <ul className="muted">
                {(check.causes ?? []).map((c) => (
                  <li key={c}>{c}</li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </div>
  )
}
