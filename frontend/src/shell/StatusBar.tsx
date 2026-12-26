import type { ReactNode } from 'react'
import { api } from '../api/client'
import type { BudgetOut, StatusOut } from '../api/schema'
import { formatTime, shortId } from '../lib/format'
import { usePolling } from '../lib/usePolling'

const POLL_MS = 30_000

function qualityClass(q: string | null | undefined): string {
  if (q === 'grön') return 'status-ok'
  if (q === 'gul') return 'status-warn'
  if (q === 'röd') return 'status-error'
  return ''
}

// Huvudkällorna visas alltid, övriga (FRED, SEC) först när de har använts.
const MAIN_SOURCES = ['tiingo', 'yahoo']

function visibleBudget(budget: BudgetOut[]): BudgetOut[] {
  return budget.filter((b) => MAIN_SOURCES.includes(b.source) || b.day_used > 0)
}

function budgetClass(b: BudgetOut): string {
  const used = Math.max(b.hour_used / b.hour_budget, b.day_used / b.day_budget)
  if (used >= 1) return 'status-error'
  if (used >= 0.75) return 'status-warn'
  return ''
}

function Item({ label, children }: { label: string; children: ReactNode }) {
  return (
    <span className="status-item">
      <span className="status-label">{label}</span>
      {children}
    </span>
  )
}

/** Innehållet i statusraden, utan hämtning (lätt att testa). */
export function StatusBarView({ status, error }: { status?: StatusOut; error?: Error }) {
  if (!status) {
    return (
      <footer className="statusbar" role="status" aria-label="Statusrad">
        {error ? (
          <span className="status-error">BACKEND SVARAR INTE · {error.message}</span>
        ) : (
          <span className="muted">Hämtar status …</span>
        )}
      </footer>
    )
  }
  const { current, sync, budget } = status
  return (
    <footer className="statusbar" role="status" aria-label="Statusrad">
      <Item label="DATA">
        {current ? (
          <span title={current.id}>
            {shortId(current.id)} · t.o.m. {current.last_day ?? '–'}
          </span>
        ) : (
          <span className="status-warn">Datasjön är tom</span>
        )}
      </Item>
      {current && (
        <Item label="KVALITET">
          <span className={qualityClass(current.quality)}>
            {(current.quality ?? 'okänd').toUpperCase()}
          </span>
        </Item>
      )}
      <Item label="SYNK">
        {sync ? (
          <span className={sync.approved ? '' : 'status-warn'} title={sync.message}>
            {formatTime(sync.finished_at)}
            {sync.approved ? '' : ' · ej godkänd'}
          </span>
        ) : (
          <span className="muted">ingen än</span>
        )}
      </Item>
      {visibleBudget(budget).map((b) => (
        <Item key={b.source} label={b.source.toUpperCase()}>
          <span className={budgetClass(b)} title="Anrop senaste timmen och dygnet">
            {b.hour_used}/{b.hour_budget} h · {b.day_used}/{b.day_budget} d
          </span>
        </Item>
      ))}
      <span className="status-spacer" />
      {error ? (
        <span className="status-error" title={error.message}>
          BACKEND SVARAR INTE
        </span>
      ) : (
        <span className="status-ok">API OK</span>
      )}
    </footer>
  )
}

/** Statusraden längst ned: datasjön, synken, kvaliteten och budgeten. */
export function StatusBar() {
  const { data, error } = usePolling(api.status, POLL_MS)
  return <StatusBarView status={data} error={error} />
}
