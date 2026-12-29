import { lazy, Suspense } from 'react'

// Walk-forward använder Monaco, som labbet, och laddas först när panelen öppnas.
const WalkForwardPanel = lazy(() => import('./WalkForwardPanel'))

export function LazyWalkForwardPanel({ strategy }: { strategy?: string }) {
  return (
    <Suspense fallback={<div className="notice">Laddar walk-forward …</div>}>
      <WalkForwardPanel strategy={strategy} />
    </Suspense>
  )
}
