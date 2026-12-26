import './styles/theme.css'
import './styles/shell.css'
import { ErrorBoundary } from './shell/ErrorBoundary'
import { Shell } from './shell/Shell'

export default function App() {
  return (
    <Shell>
      <ErrorBoundary title="Arbetsytan">
        <div className="notice">
          <h2>Arbetsytan</h2>
          <p>Paneler, grafer och kommandofältet kommer i nästa steg av Fas 3.</p>
        </div>
      </ErrorBoundary>
    </Shell>
  )
}
