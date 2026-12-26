import {
  CellStyleModule,
  ClientSideRowModelModule,
  ModuleRegistry,
  QuickFilterModule,
  RowSelectionModule,
  TooltipModule,
  type SelectionChangedEvent,
} from 'ag-grid-community'
import { AgGridReact } from 'ag-grid-react'
import { useState } from 'react'
import { api } from '../api/client'
import type { RunSummaryOut } from '../api/schema'
import { gridTheme } from '../grid/theme'
import { usePolling } from '../lib/usePolling'
import { useWorkspace } from '../workspace/WorkspaceContext'
import { RUN_COLUMNS } from './runColumns'

ModuleRegistry.registerModules([
  ClientSideRowModelModule,
  QuickFilterModule,
  RowSelectionModule,
  TooltipModule,
  CellStyleModule,
])

const POLL_MS = 15_000
/** Körningar ur registret: sortera, markera flera för jämförelse, klick öppnar detaljen. */
export function RunsPanel() {
  const { data, error, refresh } = usePolling(() => api.backtests({ limit: 500 }), POLL_MS)
  const { openPanel } = useWorkspace()
  const [selected, setSelected] = useState<string[]>([])
  const [filter, setFilter] = useState('')

  return (
    <div className="grid-panel">
      <div className="chart-toolbar">
        <button type="button" className="tool-button" onClick={() => openPanel('backtest', {})}>
          NY BACKTEST
        </button>
        <button
          type="button"
          className="tool-button"
          disabled={selected.length < 2}
          onClick={() => openPanel('compare', { ids: selected })}
          title="Markera två eller fler körningar med kryssrutan"
        >
          JÄMFÖR{selected.length ? ` (${selected.length})` : ''}
        </button>
        <input
          className="filter-input"
          aria-label="Filtrera körningar"
          placeholder="Filtrera …"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
        <span className="status-spacer" />
        <button type="button" className="tool-button" onClick={refresh} title="Uppdatera nu">
          ↻
        </button>
        {data && <span className="muted">{data.length} körningar</span>}
      </div>
      {error && !data && (
        <div className="notice notice-error" role="alert">
          <p>Kunde inte hämta körningar: {error.message}</p>
        </div>
      )}
      {data && data.length === 0 && (
        <div className="notice">
          <p>
            Inga körningar än. Skriv <span className="amber">BT momentum</span> i kommandofältet,
            eller kör <code>qt bt run momentum</code>.
          </p>
        </div>
      )}
      <div className="grid-area">
        <AgGridReact<RunSummaryOut>
          theme={gridTheme}
          loadThemeGoogleFonts={false}
          rowData={data ?? []}
          columnDefs={RUN_COLUMNS}
          defaultColDef={{ sortable: true, resizable: true, suppressHeaderMenuButton: true }}
          getRowId={(p) => p.data.id}
          quickFilterText={filter}
          rowSelection={{
            mode: 'multiRow',
            checkboxes: true,
            headerCheckbox: false,
            enableClickSelection: false,
          }}
          onSelectionChanged={(e: SelectionChangedEvent<RunSummaryOut>) =>
            setSelected(e.api.getSelectedRows().map((r) => r.id))
          }
          onRowClicked={(e) => {
            const target = e.event?.target
            // Klick i kryssrutan markerar bara, klick på raden öppnar körningen.
            if (target instanceof HTMLElement && target.closest('.ag-selection-checkbox')) return
            if (e.data) openPanel('run', { id: e.data.id })
          }}
        />
      </div>
    </div>
  )
}
