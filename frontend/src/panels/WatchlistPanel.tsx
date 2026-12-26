import {
  ClientSideRowModelModule,
  ColumnAutoSizeModule,
  ModuleRegistry,
  QuickFilterModule,
  RowSelectionModule,
  TooltipModule,
  CellStyleModule,
  type RowClickedEvent,
} from 'ag-grid-community'
import { AgGridReact } from 'ag-grid-react'
import { useMemo, useState } from 'react'
import { api, ApiError } from '../api/client'
import type { QuoteOut } from '../api/schema'
import { gridTheme } from '../grid/theme'
import { usePolling } from '../lib/usePolling'
import { useWorkspace } from '../workspace/WorkspaceContext'
import { COLUMNS, GROUP_LABEL } from './watchlist'

// Bara gratismodulerna som används (ingen enterprise, licenskontrollen nekar den).
// Filtrering sker med snabbfiltret och typknapparna, inte per kolumn.
ModuleRegistry.registerModules([
  ClientSideRowModelModule,
  QuickFilterModule,
  RowSelectionModule,
  TooltipModule,
  CellStyleModule,
  ColumnAutoSizeModule,
])

const POLL_MS = 60_000
const GROUPS = ['alla', 'bolag', 'bransch', 'marknad'] as const

/** Bevakningslistan: kurser och avkastning för universumet. Klick öppnar grafen. */
export function WatchlistPanel() {
  const { data, error } = usePolling(() => api.quotes(), POLL_MS)
  const { openPanel } = useWorkspace()
  const [filter, setFilter] = useState('')
  const [group, setGroup] = useState<(typeof GROUPS)[number]>('alla')

  const rows = useMemo(
    () => (data?.quotes ?? []).filter((q) => group === 'alla' || q.group === group),
    [data, group],
  )

  const emptyLake = error instanceof ApiError && error.status === 404

  return (
    <div className="grid-panel">
      <div className="chart-toolbar">
        <input
          className="filter-input"
          aria-label="Filtrera bevakningslistan"
          placeholder="Filtrera …"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
        <div className="segmented" role="group" aria-label="Typ">
          {GROUPS.map((g) => (
            <button key={g} type="button" aria-pressed={g === group} onClick={() => setGroup(g)}>
              {g === 'alla' ? 'ALLA' : GROUP_LABEL[g]!.toUpperCase()}
            </button>
          ))}
        </div>
        <span className="status-spacer" />
        {data && (
          <span className="muted" title={data.snapshot}>
            {rows.length} st · t.o.m. {data.as_of ?? '–'}
          </span>
        )}
      </div>
      {error && !data && (
        <div className="notice notice-error" role="alert">
          <p>{emptyLake ? error.message : `Kunde inte hämta bevakningslistan: ${error.message}`}</p>
        </div>
      )}
      {data && data.missing.length > 0 && (
        <div className="notice-inline muted">Saknar data för: {data.missing.join(', ')}</div>
      )}
      <div className="grid-area">
        <AgGridReact<QuoteOut>
          theme={gridTheme}
          loadThemeGoogleFonts={false}
          rowData={rows}
          columnDefs={COLUMNS}
          defaultColDef={{ sortable: true, resizable: true, suppressHeaderMenuButton: true }}
          getRowId={(p) => p.data.ticker}
          quickFilterText={filter}
          onRowClicked={(e: RowClickedEvent<QuoteOut>) => {
            if (e.data) openPanel('chart', { ticker: e.data.ticker })
          }}
          rowSelection={{ mode: 'singleRow', checkboxes: false, enableClickSelection: true }}
          overlayNoRowsTemplate="<span>Inga rader</span>"
        />
      </div>
    </div>
  )
}
