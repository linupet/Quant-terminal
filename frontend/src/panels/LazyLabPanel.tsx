import { lazy, Suspense } from 'react'

// Labbet (Monaco) laddas först när det öppnas, så att resten av terminalen startar snabbt.
const LabPanel = lazy(() => import('./LabPanel'))

export function LazyLabPanel({ strategy }: { strategy?: string }) {
  return (
    <Suspense fallback={<div className="notice">Laddar labbet …</div>}>
      <LabPanel strategy={strategy} />
    </Suspense>
  )
}
