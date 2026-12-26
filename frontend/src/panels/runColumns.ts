import type { ColDef } from 'ag-grid-community'
import type { RunSummaryOut } from '../api/schema'
import { formatNumber, formatPercent, formatTime, signClass } from '../lib/format'
import { paramSummary } from './runs'

const num = { type: 'rightAligned', width: 76 } as const
const pct = (p: { value: number | null | undefined }) => formatPercent(p.value, 1, true)
const signed = (p: { value: number | null | undefined }) => signClass(p.value)

const STATUS_CLASS: Record<string, string> = {
  done: '',
  failed: 'status-error',
  running: 'status-warn',
}

export const RUN_COLUMNS: ColDef<RunSummaryOut>[] = [
  {
    field: 'created_at',
    headerName: 'TID',
    width: 128,
    sort: 'desc',
    valueFormatter: (p) => formatTime(p.value as string),
  },
  { field: 'strategy', headerName: 'STRATEGI', width: 112, cellClass: 'amber' },
  {
    field: 'status',
    headerName: 'STATUS',
    width: 70,
    cellClass: (p) => STATUS_CLASS[p.value as string] ?? '',
    tooltipValueGetter: (p) => p.data?.error ?? null,
  },
  {
    field: 'sharpe',
    headerName: 'SHARPE',
    ...num,
    valueFormatter: (p) => formatNumber(p.value as number | null),
  },
  { field: 'cagr', headerName: 'CAGR', ...num, valueFormatter: pct, cellClass: signed },
  {
    field: 'total_return',
    headerName: 'TOTALT',
    ...num,
    width: 96,
    valueFormatter: pct,
    cellClass: signed,
  },
  { field: 'max_drawdown', headerName: 'MAX DD', ...num, valueFormatter: pct, cellClass: signed },
  {
    colId: 'params',
    headerName: 'PARAMETRAR',
    flex: 1,
    minWidth: 160,
    valueGetter: (p) => (p.data ? paramSummary(p.data.params) : ''),
    tooltipValueGetter: (p) => (p.data ? paramSummary(p.data.params) : null),
    cellClass: 'muted',
  },
  { field: 'snapshot', headerName: 'DATA', width: 180, cellClass: 'muted' },
  { field: 'id', headerName: 'ID', width: 180, cellClass: 'muted' },
]
