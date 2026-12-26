import './styles/theme.css'
import './styles/shell.css'
import { ErrorBoundary } from './shell/ErrorBoundary'
import { Shell } from './shell/Shell'
import { DockArea, WorkspaceProvider } from './workspace/Workspace'
import { useWorkspace } from './workspace/WorkspaceContext'

function TopControls() {
  const { resetLayout } = useWorkspace()
  return (
    <button
      type="button"
      className="tool-button"
      onClick={resetLayout}
      title="Återställ standardlayouten"
    >
      STANDARDLAYOUT
    </button>
  )
}

export default function App() {
  return (
    <WorkspaceProvider>
      <Shell top={<TopControls />}>
        <ErrorBoundary title="Arbetsytan">
          <DockArea />
        </ErrorBoundary>
      </Shell>
    </WorkspaceProvider>
  )
}
