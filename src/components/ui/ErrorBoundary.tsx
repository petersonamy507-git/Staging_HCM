import { Component, type ErrorInfo, type ReactNode } from 'react'

type Props = { children: ReactNode; /** Changing this (the route) clears a shown error so navigating away recovers. */ resetKey?: string }
type State = { failed: boolean; message: string }

/** Keeps one broken screen from blanking the whole app: shows what happened and how to continue. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { failed: false, message: '' }

  static getDerivedStateFromError(error: unknown): State {
    return { failed: true, message: error instanceof Error ? error.message : 'Unexpected error.' }
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error('Screen crashed', error, info.componentStack)
  }

  componentDidUpdate(previous: Props) {
    if (this.state.failed && previous.resetKey !== this.props.resetKey) this.setState({ failed: false, message: '' })
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <div className="panel" role="alert" style={{ margin: 24, padding: 24 }}>
        <h2>Something went wrong</h2>
        <p>This screen could not be displayed. Your data is safe; nothing was changed.</p>
        <p className="muted">{this.state.message}</p>
        <div className="filter-actions">
          <button type="button" className="btn" onClick={() => window.location.reload()}>Reload</button>
          <a className="btn ghost" href="/">Back to Dashboard</a>
        </div>
      </div>
    )
  }
}
