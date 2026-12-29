import {
  ClientSideRowModelModule,
  ModuleRegistry,
  type ColDef,
  type ValueFormatterParams,
} from 'ag-grid-community'
import { AgGridReact } from 'ag-grid-react'
import { useEffect, useId, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../api/client'
import type {
  Contribution,
  DrawdownPeriod,
  Position,
  Report,
  RunDetailOut,
  SharpeSignificance,
  Trade,
} from '../api/schema'
import { CompareChart } from '../charts/CompareChart'
import { toBenchmarkLine, toDrawdown, toEquityLine, type Point } from '../charts/convert'
import { EquityChart } from '../charts/EquityChart'
import { SvgLines } from '../charts/SvgLines'
import { gridTheme } from '../grid/theme'
import { formatNumber, formatPercent, signClass } from '../lib/format'
import { releasePrintTarget, setPrintTarget, usePrintTarget } from './printTarget'
import { heatColor, MONTHS, monthGrid, rollingLines } from './report'
import { paramSummary } from './runs'

ModuleRegistry.registerModules([ClientSideRowModelModule])

type Load = { id: string; run?: RunDetailOut; report?: Report; error?: string }

const MONTH_SCALE = 0.1 // full färg vid ±10 % på en månad
const YEAR_SCALE = 0.5 // och vid ±50 % på ett år

function pct(x: number | null | undefined, decimals = 1): string {
  return formatPercent(x, decimals, true)
}

// --- Delar som används både på skärmen och vid utskrift ---

function Heatmap({ report }: { report: Report }) {
  const rows = monthGrid(report)
  return (
    <table className="data-table heatmap" aria-label="Avkastning per månad">
      <thead>
        <tr>
          <th scope="col">ÅR</th>
          {MONTHS.map((m) => (
            <th key={m} scope="col" className="num">
              {m.toUpperCase()}
            </th>
          ))}
          <th scope="col" className="num">
            ÅRET
          </th>
          {report.benchmark && (
            <th scope="col" className="num">
              {report.benchmark}
            </th>
          )}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.year}>
            <th scope="row">{row.year}</th>
            {row.months.map((v, i) => (
              <td
                key={MONTHS[i]}
                className="num heat"
                style={{ background: heatColor(v, MONTH_SCALE) }}
              >
                {v == null ? '' : pct(v)}
              </td>
            ))}
            <td
              className="num heat heat-total"
              style={{ background: heatColor(row.total, YEAR_SCALE) }}
            >
              {pct(row.total)}
            </td>
            {report.benchmark && <td className="num muted">{pct(row.benchmark)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Significance({ sig }: { sig: SharpeSignificance | null | undefined }) {
  if (!sig) {
    return <p className="muted">För kort serie för att bedöma Sharpe (minst 30 dagar).</p>
  }
  const strong = sig.dsr >= 0.95
  return (
    <div className="significance">
      <dl className="kv">
        <dt title="Sannolikheten att den verkliga Sharpe är över 0">PSR</dt>
        <dd className={sig.psr >= 0.95 ? 'up' : 'status-warn'}>{formatPercent(sig.psr, 1)}</dd>
        <dt title="Jämfört med den bästa av alla prövade varianter av ren tur">DSR</dt>
        <dd className={strong ? 'up' : 'status-warn'}>{formatPercent(sig.dsr, 1)}</dd>
        <dt>VARIANTER</dt>
        <dd>{sig.trials} prövade</dd>
        <dt>AV TUR</dt>
        <dd>Sharpe {formatNumber(sig.expected_max_sharpe)} för den bästa</dd>
        <dt>MÄTPERIOD</dt>
        <dd>
          {sig.min_track_record_years == null
            ? 'ingen räcker'
            : `${formatNumber(sig.min_track_record_years, 1)} år behövs`}
        </dd>
        <dt>FORM</dt>
        <dd>
          skevhet {formatNumber(sig.skewness)}, kurtosis {formatNumber(sig.kurtosis)}
        </dd>
      </dl>
      <p className={strong ? '' : 'status-warn'}>{sig.verdict}</p>
      {(sig.notes ?? []).map((n) => (
        <p key={n} className="muted">
          Obs: {n}
        </p>
      ))}
    </div>
  )
}

function Drawdowns({ items }: { items: DrawdownPeriod[] }) {
  if (!items.length) return <p className="muted">Ingen drawdown.</p>
  return (
    <table className="data-table data-table-compact" aria-label="Djupaste drawdowns">
      <thead>
        <tr>
          <th className="num">DJUP</th>
          <th>TOPP</th>
          <th>BOTTEN</th>
          <th>ÅTER</th>
          <th className="num">DAGAR</th>
        </tr>
      </thead>
      <tbody>
        {items.map((d) => (
          <tr key={d.peak}>
            <td className="num down">{pct(d.depth)}</td>
            <td>{d.peak}</td>
            <td>{d.trough}</td>
            <td className={d.recovery ? '' : 'status-warn'}>{d.recovery ?? 'ej än'}</td>
            <td className="num">{d.days}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Contributions({ items, limit }: { items: Contribution[]; limit: number }) {
  if (!items.length)
    return <p className="muted">Bidrag saknas (marknadsdatan för versionen saknas).</p>
  return (
    <table className="data-table data-table-compact" aria-label="Bidrag per ticker">
      <thead>
        <tr>
          <th>TICKER</th>
          <th className="num">BIDRAG</th>
          <th className="num">SNITTVIKT</th>
          <th className="num">DAGAR</th>
        </tr>
      </thead>
      <tbody>
        {items.slice(0, limit).map((c) => (
          <tr key={c.ticker}>
            <td className="amber">{c.ticker}</td>
            <td className={`num ${signClass(c.contribution)}`}>{pct(c.contribution, 2)}</td>
            <td className="num">{formatPercent(c.average_weight, 1)}</td>
            <td className="num">{c.days_held}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Summary({ report, run }: { report: Report; run: RunDetailOut }) {
  return (
    <p className="report-summary">
      <span className="amber">{run.strategy.toUpperCase()}</span>{' '}
      <span className="muted">{paramSummary(run.params)}</span> · {report.start} till {report.end} ·
      netto <span className={signClass(report.net_return)}>{pct(report.net_return, 2)}</span> ·
      brutto {pct(report.gross_return, 2)} · kostnader {formatPercent(report.cost_drag, 2)}
      {run.engine === 'nautilus' ? ' · NautilusTrader' : ''}
      {run.holdout ? ' · med testperioden' : ''}
    </p>
  )
}

// --- Affärslistan ---

const percentCell = (p: ValueFormatterParams) => formatPercent(p.value as number | null, 2)
const POSITION_COLUMNS: ColDef<Position>[] = [
  { field: 'ticker', headerName: 'TICKER', width: 80, cellClass: 'amber' },
  { field: 'side', headerName: 'SIDA', width: 64 },
  { field: 'entry', headerName: 'IN', width: 100, sort: 'desc' },
  { field: 'exit', headerName: 'UT', width: 100, valueFormatter: (p) => p.value ?? 'öppen' },
  { field: 'days', headerName: 'DAGAR', width: 72, type: 'numericColumn' },
  {
    field: 'average_weight',
    headerName: 'VIKT',
    width: 80,
    type: 'numericColumn',
    valueFormatter: percentCell,
  },
  {
    field: 'price_return',
    headerName: 'KURS',
    width: 84,
    type: 'numericColumn',
    valueFormatter: percentCell,
  },
  {
    field: 'contribution',
    headerName: 'BIDRAG',
    width: 84,
    type: 'numericColumn',
    valueFormatter: percentCell,
  },
]
const TRADE_COLUMNS: ColDef<Trade>[] = [
  { field: 'day', headerName: 'DAG', width: 100, sort: 'desc' },
  { field: 'ticker', headerName: 'TICKER', width: 80, cellClass: 'amber' },
  {
    field: 'from_weight',
    headerName: 'FRÅN',
    width: 80,
    type: 'numericColumn',
    valueFormatter: percentCell,
  },
  {
    field: 'to_weight',
    headerName: 'TILL',
    width: 80,
    type: 'numericColumn',
    valueFormatter: percentCell,
  },
  {
    field: 'traded',
    headerName: 'HANDLAT',
    width: 84,
    type: 'numericColumn',
    valueFormatter: percentCell,
  },
  {
    field: 'cost',
    headerName: 'KOSTNAD',
    width: 84,
    type: 'numericColumn',
    valueFormatter: (p) => formatPercent(p.value as number, 3),
  },
  {
    field: 'price',
    headerName: 'PRIS',
    width: 84,
    type: 'numericColumn',
    valueFormatter: (p) => formatNumber(p.value as number | null),
  },
]

function TradeList({ report }: { report: Report }) {
  const [view, setView] = useState<'positions' | 'trades'>('positions')
  return (
    <div className="report-trades">
      <div className="chart-toolbar">
        <div className="segmented" role="group" aria-label="Lista">
          <button
            type="button"
            aria-pressed={view === 'positions'}
            onClick={() => setView('positions')}
          >
            POSITIONER ({report.positions.length})
          </button>
          <button type="button" aria-pressed={view === 'trades'} onClick={() => setView('trades')}>
            AFFÄRER ({report.trades.length})
          </button>
        </div>
        <span className="muted">{report.rebalances.length} ombalanseringar</span>
      </div>
      <div className="grid-area report-grid">
        {view === 'positions' ? (
          <AgGridReact<Position>
            theme={gridTheme}
            loadThemeGoogleFonts={false}
            rowData={report.positions}
            columnDefs={POSITION_COLUMNS}
          />
        ) : (
          <AgGridReact<Trade>
            theme={gridTheme}
            loadThemeGoogleFonts={false}
            rowData={report.trades}
            columnDefs={TRADE_COLUMNS}
          />
        )}
      </div>
    </div>
  )
}

// --- Utskrift ---

function PrintReport({ report, run, lines }: { report: Report; run: RunDetailOut; lines: Lines }) {
  const fmt = (v: number) => v.toLocaleString('sv-SE', { maximumFractionDigits: 2 })
  return (
    <article className="print-report" aria-label="Utskrift av rapporten">
      <h1>Rapport {run.id}</h1>
      <Summary report={report} run={run} />
      <h2>Kapitalkurva{report.benchmark ? ` mot ${report.benchmark}` : ''}</h2>
      <SvgLines
        label="Kapitalkurva"
        baseline={1}
        format={fmt}
        lines={[
          ...(lines.benchmark.length
            ? [{ name: 'ref', points: lines.benchmark, color: '#888' }]
            : []),
          { name: 'strategi', points: lines.equity, color: '#b36b00', width: 2 },
        ]}
      />
      <h2>Drawdown</h2>
      <SvgLines
        label="Drawdown"
        height={110}
        baseline={0}
        format={(v) => `${v.toFixed(0)} %`}
        lines={[{ name: 'dd', points: lines.drawdown, color: '#c0392b' }]}
      />
      <h2>Rullande Sharpe</h2>
      <SvgLines
        label="Rullande Sharpe"
        height={130}
        baseline={0}
        format={fmt}
        lines={[
          { name: '6m', points: lines.rolling.short, color: '#2c7fb8' },
          { name: '12m', points: lines.rolling.long, color: '#b36b00', width: 2 },
        ]}
      />
      <h2>Avkastning per månad</h2>
      <Heatmap report={report} />
      <h2>Hur säker är Sharpe?</h2>
      <Significance sig={report.significance} />
      <h2>Djupaste drawdowns</h2>
      <Drawdowns items={report.drawdowns} />
      <h2>Störst bidrag</h2>
      <Contributions items={report.contributions} limit={15} />
      {(report.notes ?? []).map((n) => (
        <p key={n}>Obs: {n}</p>
      ))}
    </article>
  )
}

type Lines = {
  equity: Point[]
  drawdown: Point[]
  benchmark: Point[]
  rolling: { short: Point[]; long: Point[] }
}

/** Resultatrapporten för en körning (#75). */
export function ReportPanel({ id }: { id: string }) {
  const [load, setLoad] = useState<Load>({ id })
  const key = useId()
  const printTarget = usePrintTarget()

  useEffect(() => {
    let alive = true
    Promise.all([api.backtest(id), api.report(id)])
      .then(([run, report]) => alive && setLoad({ id, run, report }))
      .catch(
        (e: unknown) => alive && setLoad({ id, error: e instanceof Error ? e.message : String(e) }),
      )
    return () => {
      alive = false
    }
  }, [id])

  // Den rapport som öppnades eller användes senast är den som skrivs ut.
  useEffect(() => {
    setPrintTarget(key)
    return () => releasePrintTarget(key)
  }, [key])

  const run = load.id === id ? load.run : undefined
  const report = load.id === id ? load.report : undefined
  const lines = useMemo<Lines>(
    () =>
      run && report
        ? {
            equity: toEquityLine(run.equity),
            drawdown: toDrawdown(run.equity),
            benchmark: toBenchmarkLine(run.benchmark_equity),
            rolling: rollingLines(report.rolling),
          }
        : { equity: [], drawdown: [], benchmark: [], rolling: { short: [], long: [] } },
    [run, report],
  )
  const rolling = useMemo(
    () => [
      { name: '6 mån', points: lines.rolling.short, color: 'var(--info)' },
      { name: '12 mån', points: lines.rolling.long, color: 'var(--amber)' },
    ],
    [lines],
  )

  if (load.error) {
    return (
      <div className="notice notice-error" role="alert">
        <p>{load.error}</p>
      </div>
    )
  }
  if (!run || !report) return <div className="notice">Hämtar rapporten …</div>

  return (
    <div
      className="report-panel"
      onPointerDown={() => setPrintTarget(key)}
      onFocus={() => setPrintTarget(key)}
    >
      <div className="chart-toolbar">
        <Summary report={report} run={run} />
        <span className="status-spacer" />
        <button
          type="button"
          className="tool-button"
          onClick={() => {
            setPrintTarget(key)
            window.print()
          }}
          title="Skriv ut eller spara som PDF (Cmd+P)"
        >
          SKRIV UT
        </button>
      </div>
      <div className="report-body">
        <section className="report-charts">
          <div className="report-chart">
            <div className="legend">
              <span className="amber">━ {run.strategy}</span>
              {report.benchmark && lines.benchmark.length > 0 && (
                <span className="muted">━ {report.benchmark}</span>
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
          <div className="report-chart report-chart-small">
            <div className="legend">
              <span>RULLANDE SHARPE</span>
              <span className="info">━ 6 mån</span>
              <span className="amber">━ 12 mån</span>
            </div>
            <CompareChart lines={rolling} />
          </div>
        </section>
        <section className="report-side">
          <h2 className="panel-heading">Hur säker är Sharpe?</h2>
          <Significance sig={report.significance} />
          <h2 className="panel-heading">Djupaste drawdowns</h2>
          <Drawdowns items={report.drawdowns} />
          <h2 className="panel-heading">Störst bidrag</h2>
          <Contributions items={report.contributions} limit={10} />
          {(report.notes ?? []).map((n) => (
            <p key={n} className="muted">
              Obs: {n}
            </p>
          ))}
        </section>
        <section className="report-heatmap">
          <h2 className="panel-heading">Avkastning per månad</h2>
          <Heatmap report={report} />
        </section>
        <section className="report-list">
          <TradeList report={report} />
        </section>
      </div>
      {printTarget === key &&
        createPortal(<PrintReport report={report} run={run} lines={lines} />, printRoot())}
    </div>
  )
}

/** Behållaren för utskriften. Den syns bara när sidan skrivs ut (styles/shell.css). */
function printRoot(): HTMLElement {
  let el = document.getElementById('print-root')
  if (!el) {
    el = document.createElement('div')
    el.id = 'print-root'
    document.body.appendChild(el)
  }
  return el
}
