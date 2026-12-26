import { Component, type ErrorInfo, type ReactNode } from 'react'

type Props = { title?: string; children: ReactNode }
type State = { error: Error | undefined }

/** Fångar fel i en del av gränssnittet så att resten av terminalen fortsätter fungera. */
export class ErrorBoundary extends Component<Props, State> {
  override state: State = { error: undefined }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  override componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Fel i', this.props.title ?? 'gränssnittet', error, info.componentStack)
  }

  override render() {
    if (this.state.error) {
      return (
        <div className="notice notice-error" role="alert">
          <h2>{this.props.title ?? 'Något gick fel'}</h2>
          <p>{this.state.error.message}</p>
          <button type="button" onClick={() => this.setState({ error: undefined })}>
            Försök igen
          </button>
        </div>
      )
    }
    return this.props.children
  }
}
