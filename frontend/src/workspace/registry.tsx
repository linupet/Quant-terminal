import type { IDockviewPanelProps } from 'dockview-react'
import type { FunctionComponent } from 'react'
import { BacktestPanel } from '../panels/BacktestPanel'
import { ChartPanel } from '../panels/ChartPanel'
import { ComparePanel } from '../panels/ComparePanel'
import { DataStatusPanel } from '../panels/DataStatusPanel'
import { HelpPanel } from '../panels/HelpPanel'
import { LazyLabPanel } from '../panels/LazyLabPanel'
import { LazyWalkForwardPanel } from '../panels/LazyWalkForwardPanel'
import { ReportPanel } from '../panels/ReportPanel'
import { RunPanel } from '../panels/RunPanel'
import { RunsPanel } from '../panels/RunsPanel'
import { WatchlistPanel } from '../panels/WatchlistPanel'
import { ErrorBoundary } from '../shell/ErrorBoundary'
import type { PanelKind, PanelParams } from './types'

type PanelDef<K extends PanelKind> = {
  title: (params: PanelParams[K]) => string
  component: FunctionComponent<{ params: PanelParams[K] }>
}

type Registry = { [K in PanelKind]: PanelDef<K> }

/** Alla paneltyper. En ny panel behöver bara läggas till här och i types.ts. */
export const PANELS: Registry = {
  watchlist: {
    title: () => 'BEVAKNING',
    component: WatchlistPanel,
  },
  chart: {
    title: (p) => `GRAF ${p.ticker}`,
    component: ({ params }) => <ChartPanel ticker={params.ticker} />,
  },
  runs: {
    title: () => 'KÖRNINGAR',
    component: RunsPanel,
  },
  run: {
    title: (p) => `KÖRNING ${p.id.slice(4, 8)}-${p.id.slice(9, 13)}`,
    component: ({ params }) => <RunPanel id={params.id} />,
  },
  report: {
    title: (p) => `RAPPORT ${p.id.slice(4, 8)}-${p.id.slice(9, 13)}`,
    component: ({ params }) => <ReportPanel id={params.id} />,
  },
  status: {
    title: () => 'DATASTATUS',
    component: DataStatusPanel,
  },
  help: {
    title: () => 'HJÄLP',
    component: HelpPanel,
  },
  backtest: {
    title: (p) => (p.strategy ? `NY BACKTEST ${p.strategy.toUpperCase()}` : 'NY BACKTEST'),
    component: ({ params }) => <BacktestPanel strategy={params.strategy} />,
  },
  compare: {
    title: (p) => `JÄMFÖR ${p.ids.length}`,
    component: ({ params }) => <ComparePanel ids={params.ids} />,
  },
  lab: {
    title: () => 'LABB',
    component: ({ params }) => <LazyLabPanel strategy={params.strategy} />,
  },
  walkforward: {
    title: () => 'WALK-FORWARD',
    component: ({ params }) => <LazyWalkForwardPanel strategy={params.strategy} />,
  },
}

export function isPanelKind(x: string): x is PanelKind {
  return Object.hasOwn(PANELS, x)
}

/** Dockviews komponentkarta: varje panel får en egen felgräns. */
export const dockviewComponents = Object.fromEntries(
  Object.entries(PANELS).map(([kind, def]) => {
    const Panel = def.component as FunctionComponent<{ params: unknown }>
    const Wrapped = (props: IDockviewPanelProps) => (
      <ErrorBoundary title={kind}>
        <div className="panel">
          <Panel params={props.params} />
        </div>
      </ErrorBoundary>
    )
    Wrapped.displayName = `Panel(${kind})`
    return [kind, Wrapped]
  }),
)
