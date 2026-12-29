// Paneltyper i arbetsytan. Nya paneler registreras i registry.tsx.

export type PanelParams = {
  chart: { ticker: string }
  run: { id: string }
  report: { id: string }
  watchlist: Record<string, never>
  runs: Record<string, never>
  status: Record<string, never>
  help: Record<string, never>
  backtest: { strategy?: string }
  lab: { strategy?: string }
  walkforward: { strategy?: string }
  compare: { ids: string[] }
}

export type PanelKind = keyof PanelParams

/** Öppna en panel. Finns den redan blir den aktiv (med nya parametrar) i stället för att öppnas igen. */
export type OpenPanel = <K extends PanelKind>(kind: K, params?: PanelParams[K]) => void

export type WorkspaceApi = {
  openPanel: OpenPanel
  resetLayout: () => void
}

/** Stabilt id per panel: en panel per ticker och körning, annars en per typ. */
export function panelId(kind: PanelKind, params?: Record<string, unknown>): string {
  if (kind === 'chart' && typeof params?.ticker === 'string') return `chart:${params.ticker}`
  if (kind === 'run' && typeof params?.id === 'string') return `run:${params.id}`
  if (kind === 'report' && typeof params?.id === 'string') return `report:${params.id}`
  return kind
}
