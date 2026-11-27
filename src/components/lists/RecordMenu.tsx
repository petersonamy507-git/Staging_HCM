import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Icon } from '../ui/Icon'
import { useApp } from '../../state/AppProvider'

/**
 * The row action menu. Its list is drawn over the page (not inside the table), under the button or above it near the bottom of the
 * window, so a scrolling table never clips it and it never covers the next column.
 */
export function RecordMenu({ token, children }: { token: string; children: ReactNode }) {
  const { rowMenu, patch } = useApp()
  const open = rowMenu === token
  const button = useRef<HTMLButtonElement>(null)
  const pop = useRef<HTMLDivElement>(null)
  const [at, setAt] = useState<{ top: number; left: number } | null>(null)

  useLayoutEffect(() => {
    if (!open || !button.current || !pop.current) { setAt(null); return }
    const box = button.current.getBoundingClientRect()
    const height = pop.current.offsetHeight
    const width = pop.current.offsetWidth
    const below = box.bottom + 4
    setAt({ top: below + height > window.innerHeight - 8 ? Math.max(8, box.top - height - 4) : below, left: Math.max(8, Math.min(box.right - width, window.innerWidth - width - 8)) })
  }, [open])
  useEffect(() => {
    if (!open) return
    const close = () => patch({ rowMenu: null })
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => { window.removeEventListener('scroll', close, true); window.removeEventListener('resize', close) }
  }, [open, patch])

  return (
    <div className="menu">
      <button ref={button} type="button" className="icon-hit" aria-label="Row actions" aria-expanded={open} onClick={() => patch({ rowMenu: open ? null : token })}>
        <Icon name="chevron" />
      </button>
      {open ? createPortal(<div ref={pop} className="menu menu-pop floating" role="menu" style={at ? { top: at.top, left: at.left } : { visibility: 'hidden', top: 0, left: 0 }}>{children}</div>, document.body) : null}
    </div>
  )
}

export function MenuButton({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return <button type="button" onClick={onClick}>{children}</button>
}

/** A line of explanation inside a row menu (why an action is not offered). */
export function MenuNote({ children }: { children: ReactNode }) {
  return <p className="menu-note">{children}</p>
}

export function recordPairs(record: object) {
  return Object.entries(record)
    .filter(([key]) => key !== 'id')
    .map(([key, value]) => [key, value == null || value === '' ? '--' : String(value)] as [string, string])
}
