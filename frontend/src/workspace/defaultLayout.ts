import type { DockviewApi } from 'dockview-react'
import { PANELS } from './registry'
import { panelId, type PanelKind, type PanelParams } from './types'

export function addPanel<K extends PanelKind>(
  api: DockviewApi,
  kind: K,
  params: PanelParams[K],
  position?: Parameters<DockviewApi['addPanel']>[0]['position'],
) {
  const def = PANELS[kind]
  return api.addPanel({
    id: panelId(kind, params),
    component: kind,
    title: def.title(params),
    params,
    ...(position ? { position } : {}),
  })
}

/** Standardlayouten: bevakning till vänster, graf till höger och körningar under grafen. */
export function buildDefaultLayout(api: DockviewApi) {
  api.clear()
  const watch = addPanel(api, 'watchlist', {})
  const chart = addPanel(
    api,
    'chart',
    { ticker: 'NVDA' },
    { referencePanel: watch, direction: 'right' },
  )
  const runs = addPanel(api, 'runs', {}, { referencePanel: chart, direction: 'below' })
  addPanel(api, 'status', {}, { referencePanel: runs, direction: 'within' })
  runs.api.setActive()
  watch.api.group.api.setSize({ width: 420 })
  chart.api.setActive()
}
