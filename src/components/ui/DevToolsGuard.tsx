import { useEffect, useState } from 'react'
import { isDeveloper } from '../../lib/access'
import { ownMachine } from '../../lib/gateway'
import { useApp } from '../../state/AppProvider'

const CHECK_MS = 1000
const DOCKED = 160  // px a docked inspector takes from the window
const PAUSED_MS = 100  // a `debugger` statement only stops the page while an inspector is attached

/** Whether the browser's inspector looks open: a docked one shrinks the page, and a `debugger` statement pauses the page only while one is attached. */
function inspectorOpen(): boolean {
  if (window.outerWidth - window.innerWidth > DOCKED || window.outerHeight - window.innerHeight > DOCKED) return true
  const started = performance.now()
  // eslint-disable-next-line no-debugger
  debugger
  return performance.now() - started > PAUSED_MS
}

/**
 * Keeps the browser's inspector (F12, Inspect, View Source, the Network tab) away from everybody but the developer login: the shortcuts and the right-click menu are
 * refused, and the page is covered while an inspector is open. This only discourages: a browser cannot be stopped from opening its own tools, so what a person may
 * read is still decided on the server (permissions, entity rights). It is off for the developer login and in the development build on the developer's own computer (localhost); a development server reached from any other address (a tunnel, a server) blocks like production.
 */
export function DevToolsGuard() {
  const { account } = useApp()
  const exempt = (import.meta.env.DEV && ownMachine()) || isDeveloper(account)
  const [open, setOpen] = useState(false)

  useEffect(() => {
    if (exempt) { setOpen(false); return }
    const blockKeys = (event: KeyboardEvent) => {
      const key = event.key.toLowerCase()
      const chord = event.ctrlKey || event.metaKey
      if (event.key === 'F12' || (chord && event.shiftKey && ['i', 'j', 'c', 'k'].includes(key)) || (chord && event.altKey && ['i', 'j', 'c', 'u'].includes(key)) || (chord && key === 'u')) {
        event.preventDefault()
        event.stopPropagation()
      }
    }
    const blockMenu = (event: MouseEvent) => {
      const target = event.target as HTMLElement | null
      if (target?.closest('input, textarea, [contenteditable="true"]')) return  // copy and paste in a box stay available
      event.preventDefault()
    }
    document.addEventListener('keydown', blockKeys, true)
    document.addEventListener('contextmenu', blockMenu, true)
    const timer = window.setInterval(() => setOpen(inspectorOpen()), CHECK_MS)
    return () => {
      document.removeEventListener('keydown', blockKeys, true)
      document.removeEventListener('contextmenu', blockMenu, true)
      window.clearInterval(timer)
    }
  }, [exempt])

  if (exempt || !open) return null
  return (
    <div className="devtools-cover" role="alert">
      <div>
        <h2>Developer tools are not allowed</h2>
        <p>Close the browser's developer tools (F12) to continue using InovioHCM.</p>
      </div>
    </div>
  )
}
