// Kolumner och formatering för bevakningslistan. Rena funktioner med tester.
import type { ColDef, ValueFormatterParams } from 'ag-grid-community'
import type { QuoteOut } from '../api/schema'
import { formatNumber, formatPercent, signClass } from '../lib/format'

export const GROUP_LABEL: Record<string, string> = {
  bolag: 'Bolag',
  bransch: 'Bransch',
  marknad: 'Marknad',
}

const pct = (p: ValueFormatterParams<QuoteOut, number | null>) => formatPercent(p.value, 1, true)
const price = (p: ValueFormatterParams<QuoteOut, number | null>) => formatNumber(p.value)
const signed = (p: { value: number | null | undefined }) => signClass(p.value)

/** Volym i miljoner eller tusental: 12 345 678 -> "12,3 M". */
export function formatVolume(v: number | null | undefined): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '–'
  if (v >= 1e6) return `${formatNumber(v / 1e6, 1)}\u00a0M`
  if (v >= 1e3) return `${formatNumber(v / 1e3, 1)}\u00a0k`
  return formatNumber(v, 0)
}

const number = { type: 'rightAligned', width: 70 } as const

// Ordning efter nytta i en smal panel: ticker och de viktigaste talen först, sedan namn och typ.
export const COLUMNS: ColDef<QuoteOut>[] = [
  { field: 'ticker', headerName: 'TICKER', pinned: 'left', width: 70, cellClass: 'amber' },
  { field: 'last', headerName: 'SENAST', ...number, width: 82, valueFormatter: price },
  { field: 'change_1d', headerName: '1D', ...number, valueFormatter: pct, cellClass: signed },
  { field: 'ret_1m', headerName: '1M', ...number, valueFormatter: pct, cellClass: signed },
  { field: 'ret_ytd', headerName: 'I ÅR', ...number, valueFormatter: pct, cellClass: signed },
  { field: 'ret_1y', headerName: '1Y', ...number, valueFormatter: pct, cellClass: signed },
  { field: 'ret_3m', headerName: '3M', ...number, valueFormatter: pct, cellClass: signed },
  {
    field: 'from_high_52w',
    headerName: 'FRÅN TOPP',
    ...number,
    width: 84,
    valueFormatter: pct,
    cellClass: signed,
  },
  { field: 'name', headerName: 'NAMN', width: 190, tooltipField: 'name' },
  {
    field: 'group',
    headerName: 'TYP',
    width: 74,
    valueFormatter: (p) => GROUP_LABEL[p.value as string] ?? String(p.value ?? ''),
  },
  { field: 'high_52w', headerName: '52V H', ...number, valueFormatter: price },
  { field: 'low_52w', headerName: '52V L', ...number, valueFormatter: price },
  {
    field: 'volume_20d',
    headerName: 'VOLYM 20D',
    ...number,
    width: 86,
    valueFormatter: (p) => formatVolume(p.value as number | null),
  },
  {
    field: 'last_day',
    headerName: 'DAG',
    width: 88,
    cellClass: (p) => (p.data?.stale ? 'status-warn' : 'muted'),
    tooltipValueGetter: (p) => (p.data?.stale ? 'Äldre än datans senaste dag' : null),
  },
]
