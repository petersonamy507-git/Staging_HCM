import { useEffect, useId, useRef, type ReactNode } from 'react'
import { Icon } from './Icon'

type ModalProps = {
  title: string
  wide?: boolean
  onClose: () => void
  children: ReactNode
  /** Keep the dialog open on Esc, outside clicks and the close button (while a save is running). */
  locked?: boolean
}

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

/** Open dialogs, topmost last: Esc and the focus trap belong to the top one only. */
const stack: symbol[] = []

/**
 * An accessible dialog: Esc closes the top dialog, Tab stays inside it, focus returns to what opened it,
 * the page behind does not scroll, and the title labels it for screen readers.
 */
export function Modal({ title, wide = false, onClose, children, locked = false }: ModalProps) {
  const titleId = useId()
  const dialog = useRef<HTMLDivElement>(null)
  const closeRef = useRef(onClose)
  closeRef.current = onClose
  const lockedRef = useRef(locked)
  lockedRef.current = locked
  const pressedOverlay = useRef(false)

  useEffect(() => {
    const me = Symbol('modal')
    stack.push(me)
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const node = dialog.current
    // Focus the first field (or the first control); a dialog with nothing focusable takes focus itself.
    const first = node?.querySelector<HTMLElement>('.modal-body input:not([type=hidden]):not([disabled]), .modal-body select, .modal-body textarea, .modal-body button, .modal-body a[href]')
    ;(first ?? node)?.focus()

    const onKey = (event: KeyboardEvent) => {
      if (stack[stack.length - 1] !== me) return
      if (event.key === 'Escape') {
        event.stopPropagation()
        if (!lockedRef.current) closeRef.current()
        return
      }
      if (event.key !== 'Tab' || !node) return
      const items = [...node.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((item) => item.offsetParent !== null || item === document.activeElement)
      if (!items.length) { event.preventDefault(); node.focus(); return }
      const head = items[0], tail = items[items.length - 1]
      if (event.shiftKey && (document.activeElement === head || document.activeElement === node)) { event.preventDefault(); tail.focus() }
      else if (!event.shiftKey && document.activeElement === tail) { event.preventDefault(); head.focus() }
    }
    document.addEventListener('keydown', onKey, true)
    return () => {
      document.removeEventListener('keydown', onKey, true)
      stack.splice(stack.indexOf(me), 1)
      if (!stack.length) document.body.style.overflow = previousOverflow
      if (opener && document.contains(opener)) opener.focus()
    }
  }, [])

  return (
    <div
      className="overlay"
      onMouseDown={(event) => { pressedOverlay.current = event.target === event.currentTarget }}
      onClick={(event) => { if (pressedOverlay.current && event.target === event.currentTarget && !locked) onClose(); pressedOverlay.current = false }}
    >
      <div ref={dialog} className={`modal ${wide ? 'wide' : ''}`} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}>
        <div className="modal-head">
          <h2 id={titleId}>{title}</h2>
          <button type="button" className="icon-btn" onClick={onClose} disabled={locked} aria-label="Close"><Icon name="x" /></button>
        </div>
        <div className="modal-body">{children}</div>
      </div>
    </div>
  )
}
