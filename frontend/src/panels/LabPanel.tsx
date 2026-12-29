import '../lab/monacoSetup'
import Editor from '@monaco-editor/react'
import {
  CellStyleModule,
  ClientSideRowModelModule,
  ModuleRegistry,
  RowSelectionModule,
  TooltipModule,
  type ColDef,
} from 'ag-grid-community'
import { AgGridReact } from 'ag-grid-react'
import { useEffect, useMemo, useState } from 'react'
import { api } from '../api/client'
import type { StrategyOut, StrategySourceOut, SweepRowOut } from '../api/schema'
import { gridTheme } from '../grid/theme'
import { editorFont, jsonDefaults } from '../lab/monacoSetup'
import { defaultSweepConfig, parseSweepConfig, sweepSchema } from '../lab/sweepConfig'
import { useSweepJob } from '../lab/useSweepJob'
import { formatNumber, formatPercent, signClass } from '../lib/format'
import { useWorkspace } from '../workspace/WorkspaceContext'
import { HoldoutStatus } from './HoldoutStatus'
import { fieldErrors, paramSummary } from './runs'

ModuleRegistry.registerModules([
  ClientSideRowModelModule,
  RowSelectionModule,
  TooltipModule,
  CellStyleModule,
])

const CONFIG_URI = 'inmemory://labb/svep.json'
const num = { type: 'rightAligned', width: 78 } as const
const pct = (p: { value: number | null | undefined }) => formatPercent(p.value, 1, true)
const signed = (p: { value: number | null | undefined }) => signClass(p.value)

const RESULT_COLUMNS: ColDef<SweepRowOut>[] = [
  { field: 'variant', headerName: '#', width: 56, type: 'rightAligned' },
  {
    colId: 'params',
    headerName: 'PARAMETRAR',
    flex: 1,
    minWidth: 180,
    valueGetter: (p) => (p.data ? paramSummary(p.data.params) : ''),
    cellClass: 'amber',
  },
  {
    colId: 'sharpe',
    headerName: 'SHARPE',
    ...num,
    sort: 'desc',
    valueGetter: (p) => p.data?.metrics.sharpe ?? null,
    valueFormatter: (p) => formatNumber(p.value as number | null),
  },
  {
    colId: 'cagr',
    headerName: 'CAGR',
    ...num,
    valueGetter: (p) => p.data?.metrics.cagr ?? null,
    valueFormatter: pct,
    cellClass: signed,
  },
  {
    colId: 'max_drawdown',
    headerName: 'MAX DD',
    ...num,
    valueGetter: (p) => p.data?.metrics.max_drawdown ?? null,
    valueFormatter: pct,
    cellClass: signed,
  },
  {
    colId: 'turnover',
    headerName: 'OMS/ÅR',
    ...num,
    valueGetter: (p) => p.data?.metrics.turnover_per_year ?? null,
    valueFormatter: (p) => formatNumber(p.value as number | null),
  },
  {
    colId: 'alpha',
    headerName: 'ALFA',
    ...num,
    valueGetter: (p) => p.data?.metrics.alpha ?? null,
    valueFormatter: pct,
    cellClass: signed,
  },
  {
    field: 'error',
    headerName: 'FEL',
    width: 160,
    cellClass: 'status-error',
    tooltipField: 'error',
  },
]

/** Strategilabb: strategins källkod, svepets inställningar som JSON och svep i realtid. */
export default function LabPanel({ strategy: initial }: { strategy?: string }) {
  const { openPanel } = useWorkspace()
  const [strategies, setStrategies] = useState<StrategyOut[] | null>(null)
  const [name, setName] = useState(initial ?? 'momentum')
  const [source, setSource] = useState<StrategySourceOut | null>(null)
  const [text, setText] = useState('')
  const [selected, setSelected] = useState<SweepRowOut | null>(null)
  const [runError, setRunError] = useState<string | null>(null)
  const { state, start, show } = useSweepJob()

  const strategy = strategies?.find((s) => s.name === name) ?? strategies?.[0]

  useEffect(() => {
    void api.strategies().then(setStrategies, () => setStrategies([]))
  }, [])

  // Kommandot LAB <strategi> på ett öppet labb byter strategi.
  const [seenInitial, setSeenInitial] = useState(initial)
  if (initial !== seenInitial) {
    setSeenInitial(initial)
    if (initial) setName(initial)
  }

  // Ny strategi: källkod, standardinställningar, schema och senaste sparade svep.
  const [loadedFor, setLoadedFor] = useState<string | null>(null)
  if (strategy && loadedFor !== strategy.name) {
    setLoadedFor(strategy.name)
    setText(JSON.stringify(defaultSweepConfig(strategy), null, 2))
    setSource(null)
    setSelected(null)
  }
  useEffect(() => {
    if (!strategy) return
    let alive = true
    jsonDefaults.setDiagnosticsOptions({
      validate: true,
      schemas: [
        {
          uri: `schema://labb/${strategy.name}`,
          fileMatch: [CONFIG_URI],
          schema: sweepSchema(strategy),
        },
      ],
    })
    void api.strategySource(strategy.name).then(
      (s) => alive && setSource(s),
      () => {},
    )
    void api
      .sweeps(20)
      .then((list) => list.find((s) => s.strategy === strategy.name))
      .then((latest) => (latest && alive ? api.sweep(latest.id) : null))
      .then((detail) => detail && alive && show(detail))
      .catch(() => {})
    return () => {
      alive = false
    }
  }, [strategy, show])

  const parsed = useMemo(() => parseSweepConfig(text), [text])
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

  async function runVariant() {
    if (!selected || !strategy || !parsed.ok) return
    setRunError(null)
    const { grid: _grid, params: _params, workers: _workers, ...engine } = parsed.config
    try {
      const run = await api.runBacktest({
        strategy: strategy.name,
        params: selected.params,
        ...engine,
      })
      openPanel('run', { id: run.id })
    } catch (e) {
      setRunError(e instanceof Error ? e.message : String(e))
    }
  }

  if (!strategies) return <div className="notice">Laddar labbet …</div>
  if (!strategy)
    return (
      <div className="notice notice-error" role="alert">
        Inga strategier hittades.
      </div>
    )

  const progress = state.phase === 'running' ? state.job : null
  return (
    <div className="lab">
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
          {running ? 'SVEPER …' : 'KÖR SVEP'}
        </button>
        {parsed.ok ? (
          <span className="muted">{parsed.variants} varianter</span>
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
          onClick={() => openPanel('walkforward', { strategy: strategy.name })}
          title="Pröva rutnätet med walk-forward"
        >
          WALK-FORWARD
        </button>
        <button
          type="button"
          className="tool-button"
          onClick={() => setText(JSON.stringify(defaultSweepConfig(strategy), null, 2))}
        >
          STANDARD
        </button>
      </div>
      <div className="lab-body">
        <section className="lab-source" aria-label="Källkod">
          <div className="lab-heading">
            <span className="amber">KÄLLKOD</span>
            <span className="muted">
              {source
                ? `${source.path} · ${source.code_hash.slice(0, 12)} · skrivskyddad`
                : 'hämtar …'}
            </span>
          </div>
          <div className="lab-editor">
            <Editor
              language="python"
              theme="quant"
              value={source?.source ?? ''}
              options={{
                readOnly: true,
                minimap: { enabled: false },
                fontFamily: editorFont(),
                fontSize: 12,
                scrollBeyondLastLine: false,
                ariaLabel: 'Strategins källkod',
              }}
            />
          </div>
        </section>
        <section className="lab-sweep" aria-label="Svep">
          <div className="lab-heading">
            <span className="amber">SVEP (JSON)</span>
            <span className="muted">
              grid: värden att pröva · params: fasta · kontrolleras mot strategins parametrar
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
                ariaLabel: 'Svepets inställningar',
              }}
            />
          </div>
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
          {result && (
            <div className="lab-results">
              <div className="lab-heading">
                <span className="amber">RESULTAT</span>
                <span className="muted">
                  {result.variants} varianter · {formatNumber(result.seconds, 1)} s ·{' '}
                  {result.workers} processer
                  {result.failed ? ` · ${result.failed} misslyckades` : ''}
                </span>
                <span className="status-spacer" />
                <button
                  type="button"
                  className="tool-button"
                  disabled={!selected}
                  onClick={() => void runVariant()}
                >
                  KÖR VALD VARIANT
                </button>
              </div>
              {result.warnings
                .filter((w) => w.includes('varianter'))
                .map((w) => (
                  <p key={w} className="status-warn lab-warning">
                    {w}
                  </p>
                ))}
              {runError && <p className="status-error">{runError}</p>}
              <div className="grid-area">
                <AgGridReact<SweepRowOut>
                  theme={gridTheme}
                  loadThemeGoogleFonts={false}
                  rowData={result.rows}
                  columnDefs={RESULT_COLUMNS}
                  defaultColDef={{
                    sortable: true,
                    resizable: true,
                    suppressHeaderMenuButton: true,
                  }}
                  getRowId={(p) => String(p.data.variant)}
                  rowSelection={{
                    mode: 'singleRow',
                    checkboxes: false,
                    enableClickSelection: true,
                  }}
                  onSelectionChanged={(e) => setSelected(e.api.getSelectedRows()[0] ?? null)}
                />
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
