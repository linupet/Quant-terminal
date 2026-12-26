import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { BudgetOut, QualityOut, SnapshotOut } from '../api/schema'
import { formatNumber, formatTime } from '../lib/format'
import { usePolling } from '../lib/usePolling'

const POLL_MS = 30_000

const QUALITY_CLASS: Record<string, string> = {
  grön: 'status-ok',
  gul: 'status-warn',
  röd: 'status-error',
}

function Quality({ value }: { value: string | null | undefined }) {
  return (
    <span className={QUALITY_CLASS[value ?? ''] ?? 'muted'}>
      {(value ?? 'okänd').toUpperCase()}
    </span>
  )
}

function Meter({ used, budget }: { used: number; budget: number }) {
  const share = budget > 0 ? Math.min(used / budget, 1) : 0
  const cls = share >= 1 ? 'meter-error' : share >= 0.75 ? 'meter-warn' : ''
  return (
    <span
      className={`meter ${cls}`}
      role="meter"
      aria-valuemin={0}
      aria-valuemax={budget}
      aria-valuenow={used}
    >
      <span style={{ width: `${share * 100}%` }} />
    </span>
  )
}

function BudgetTable({ budget }: { budget: BudgetOut[] }) {
  return (
    <table className="data-table data-table-compact">
      <thead>
        <tr>
          <th>KÄLLA</th>
          <th className="num">TIMME</th>
          <th />
          <th className="num">DYGN</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {budget.map((b) => (
          <tr key={b.source}>
            <td className="amber">{b.source.toUpperCase()}</td>
            <td className="num">
              {b.hour_used}/{b.hour_budget}
            </td>
            <td>
              <Meter used={b.hour_used} budget={b.hour_budget} />
            </td>
            <td className="num">
              {b.day_used}/{b.day_budget}
            </td>
            <td>
              <Meter used={b.day_used} budget={b.day_budget} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** Datasjön: aktuell version, synk, budget, alla versioner och kvalitetsrapportens fynd. */
export function DataStatusPanel() {
  const status = usePolling(api.status, POLL_MS)
  const snapshots = usePolling(api.snapshots, POLL_MS)
  const current = status.data?.current ?? null
  const [quality, setQuality] = useState<{ id: string; report: QualityOut | null } | null>(null)

  useEffect(() => {
    // Statusen säger redan om en kvalitetsrapport finns (quality är null annars).
    if (!current?.quality) return
    let alive = true
    api
      .quality(current.id)
      .then((report) => alive && setQuality({ id: current.id, report }))
      .catch(() => alive && setQuality({ id: current.id, report: null }))
    return () => {
      alive = false
    }
  }, [current])

  if (status.error && !status.data) {
    return (
      <div className="notice notice-error" role="alert">
        <p>Kunde inte hämta status: {status.error.message}</p>
      </div>
    )
  }
  if (!status.data) return <div className="notice">Hämtar status …</div>

  const { sync, budget } = status.data
  const report = quality?.id === current?.id ? quality?.report : undefined
  const findings = report?.findings ?? []

  return (
    <div className="data-status">
      <h2 className="panel-heading">Aktuell version</h2>
      {current ? (
        <dl className="kv">
          <dt>ID</dt>
          <dd className="amber">{current.id}</dd>
          <dt>RADER</dt>
          <dd>{formatNumber(current.rows, 0)}</dd>
          <dt>TICKERS</dt>
          <dd>{current.tickers.length}</dd>
          <dt>PERIOD</dt>
          <dd>
            {current.first_day ?? '–'} till {current.last_day ?? '–'}
          </dd>
          <dt>KVALITET</dt>
          <dd>
            <Quality value={current.quality} />
          </dd>
        </dl>
      ) : (
        <p className="status-warn">
          Datasjön är tom. Kör: docker compose exec backend qt data sync
        </p>
      )}

      <h2 className="panel-heading">Senaste synk</h2>
      {sync ? (
        <dl className="kv">
          <dt>KLAR</dt>
          <dd>{formatTime(sync.finished_at)}</dd>
          <dt>LÄGE</dt>
          <dd>{sync.mode}</dd>
          <dt>NYA RADER</dt>
          <dd>{formatNumber(sync.new_rows, 0)}</dd>
          <dt>GODKÄND</dt>
          <dd className={sync.approved ? 'status-ok' : 'status-warn'}>
            {sync.approved ? 'ja' : 'nej'}
          </dd>
          <dt>MEDDELANDE</dt>
          <dd>{sync.message}</dd>
          {Object.keys(sync.failures).length > 0 && (
            <>
              <dt>FEL</dt>
              <dd className="status-error">
                {Object.entries(sync.failures)
                  .map(([t, m]) => `${t}: ${m}`)
                  .join(' · ')}
              </dd>
            </>
          )}
        </dl>
      ) : (
        <p className="muted">Ingen synk har körts än.</p>
      )}

      <h2 className="panel-heading">Budget per källa</h2>
      <BudgetTable budget={budget} />

      <h2 className="panel-heading">Kvalitetsfynd {current ? `(${findings.length})` : ''}</h2>
      {current && (report === null || !current.quality) && (
        <p className="muted">Ingen kvalitetsrapport för versionen.</p>
      )}
      {findings.length > 0 ? (
        <table className="data-table">
          <thead>
            <tr>
              <th>NIVÅ</th>
              <th>KONTROLL</th>
              <th>TICKER</th>
              <th>DAGAR</th>
              <th>BESKRIVNING</th>
            </tr>
          </thead>
          <tbody>
            {findings.map((f, i) => (
              <tr key={`${f.check}-${f.ticker}-${i}`}>
                <td>
                  <Quality value={f.severity} />
                </td>
                <td>{f.check}</td>
                <td className="amber">{f.ticker}</td>
                <td>{f.days.slice(0, 3).join(', ') + (f.count > 3 ? ` … (${f.count})` : '')}</td>
                <td>{f.message}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        current && report && <p className="status-ok">Inga fynd.</p>
      )}

      <h2 className="panel-heading">Versioner</h2>
      <table className="data-table">
        <thead>
          <tr>
            <th>ID</th>
            <th>SKAPAD</th>
            <th className="num">RADER</th>
            <th>T.O.M.</th>
            <th>KVALITET</th>
          </tr>
        </thead>
        <tbody>
          {(snapshots.data ?? []).map((s: SnapshotOut) => (
            <tr key={s.id} className={s.current ? 'current-row' : ''}>
              <td className={s.current ? 'amber' : ''}>
                {s.id}
                {s.current ? ' ◀' : ''}
              </td>
              <td>{formatTime(s.created_at)}</td>
              <td className="num">{formatNumber(s.rows, 0)}</td>
              <td>{s.last_day ?? '–'}</td>
              <td>
                <Quality value={s.quality} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
