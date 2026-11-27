import { useEffect, useState, useSyncExternalStore } from 'react'
import { pendingRequests, watchPending } from '../../lib/api'

/** True while a request is on its way (background polling is not counted). */
export const useLoading = () => useSyncExternalStore(watchPending, pendingRequests) > 0

/** A thin bar across the top of the page while the app waits for the server. It appears after a short delay, so a quick answer does not flash it. */
export function LoadingBar() {
  const loading = useLoading()
  const [shown, setShown] = useState(false)
  useEffect(() => {
    if (!loading) { setShown(false); return }
    const timer = window.setTimeout(() => setShown(true), 250)
    return () => window.clearTimeout(timer)
  }, [loading])
  return shown ? <div className="load-bar" role="progressbar" aria-label="Loading" aria-busy="true"><i /></div> : null
}
