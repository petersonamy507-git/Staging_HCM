import { Link } from 'react-router-dom'
import { Panel } from '../ui/Panel'

/** Shown instead of a screen the signed-in user's role may not use. */
export function NoAccess() {
  return (
    <Panel title="Access Denied">
      <div className="empty" role="alert">
        <p>You do not have access to this screen.</p>
        <p className="muted">If you need it, ask your HR administrator.</p>
        <Link className="btn" to="/">Back to Dashboard</Link>
      </div>
    </Panel>
  )
}

/** An address that matches no screen. */
export function NotFound() {
  return (
    <Panel title="Page Not Found">
      <div className="empty" role="alert">
        <p>This page does not exist.</p>
        <Link className="btn" to="/">Back to Dashboard</Link>
      </div>
    </Panel>
  )
}
