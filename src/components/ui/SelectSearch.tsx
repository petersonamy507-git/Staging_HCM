import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useLoading } from './LoadingBar'

type Choice = { value: string; label: string; disabled: boolean; extra: string }
type Opened = { select: HTMLSelectElement; choices: Choice[] }

const POP_MAX_HEIGHT = 300

/** Put a value into a native select the way a user would, so React's onChange handlers run. */
function choose(select: HTMLSelectElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')?.set
  setter?.call(select, value)
  select.dispatchEvent(new Event('input', { bubbles: true }))
  select.dispatchEvent(new Event('change', { bubbles: true }))
}

/** `data-search` on an option adds words that find it without being shown (for example an employee's CNIC). */
const readChoices = (select: HTMLSelectElement): Choice[] => [...select.options].map((option) => ({ value: option.value, label: option.text.trim(), disabled: option.disabled, extra: option.dataset.search ?? '' }))
const usable = (select: HTMLSelectElement | null): select is HTMLSelectElement => !!select && !select.multiple && !select.disabled && select.dataset.native === undefined && select.size <= 1

/**
 * A search box for every dropdown of the app. Opening a native select (click, Enter, Space or Alt+Down) shows its options in a
 * list with a search field instead of the browser's own list; picking an option sets the select and fires its change event, so
 * no form needs to know. Add `data-native` to a select to keep the browser's list.
 */
export function SelectSearch() {
  const [opened, setOpened] = useState<Opened | null>(null)
  const openedRef = useRef<Opened | null>(null)
  openedRef.current = opened

  useEffect(() => {
    const open = (select: HTMLSelectElement) => setOpened({ select, choices: readChoices(select) })
    const onMouseDown = (event: MouseEvent) => {
      const target = event.target instanceof Element ? event.target : null
      if (target?.closest('.sel-pop')) return
      const select = target?.closest('select') ?? null
      if (usable(select)) {
        event.preventDefault() // keeps the browser's own list from opening
        select.focus()
        if (openedRef.current?.select === select) setOpened(null)
        else open(select)
      } else if (openedRef.current) setOpened(null)
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (openedRef.current) {
        if (event.key === 'Escape') {
          event.stopImmediatePropagation() // the dialog behind keeps its own Esc
          event.preventDefault()
          const { select } = openedRef.current
          setOpened(null)
          select.focus()
        }
        return
      }
      const target = event.target instanceof HTMLSelectElement ? event.target : null
      if (!usable(target)) return
      if (event.key === 'Enter' || event.key === ' ' || (event.altKey && event.key === 'ArrowDown')) {
        event.preventDefault()
        open(target)
      }
    }
    const close = (event: Event) => {
      if (!openedRef.current) return
      if (event.target instanceof Element && event.target.closest('.sel-pop')) return
      setOpened(null)
    }
    document.addEventListener('mousedown', onMouseDown, true)
    document.addEventListener('keydown', onKeyDown, true)
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => {
      document.removeEventListener('mousedown', onMouseDown, true)
      document.removeEventListener('keydown', onKeyDown, true)
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('resize', close)
    }
  }, [])

  if (!opened) return null
  return createPortal(<Popover opened={opened} onClose={() => { setOpened(null) }} />, document.body)
}

function Popover({ opened, onClose }: { opened: Opened; onClose: () => void }) {
  const { select } = opened
  const [choices, setChoices] = useState(opened.choices)
  const loading = useLoading()
  // The options of a drop-down that is still being filled (the employees, a list read from the server) arrive after it was opened: follow them.
  useEffect(() => {
    const watch = new MutationObserver(() => setChoices(readChoices(select)))
    watch.observe(select, { childList: true, subtree: true, characterData: true })
    setChoices(readChoices(select))
    return () => watch.disconnect()
  }, [select])
  const [query, setQuery] = useState('')
  const [at, setAt] = useState(0)
  const [place, setPlace] = useState<{ top: number; left: number; width: number; above: boolean } | null>(null)
  const list = useRef<HTMLUListElement>(null)
  const field = useRef<HTMLInputElement>(null)

  const shown = useMemo(() => {
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
    return choices.filter((choice) => { const haystack = `${choice.label} ${choice.extra}`.toLowerCase(); return words.every((word) => haystack.includes(word)) })
  }, [choices, query])

  useLayoutEffect(() => {
    const box = select.getBoundingClientRect()
    const below = window.innerHeight - box.bottom
    const above = below < Math.min(POP_MAX_HEIGHT, 220) && box.top > below
    const width = Math.max(box.width, 220)
    setPlace({ top: above ? box.top - 2 : box.bottom + 2, left: Math.max(8, Math.min(box.left, window.innerWidth - width - 8)), width, above })
  }, [select])
  useEffect(() => { field.current?.focus() }, [place])
  useEffect(() => {
    const current = shown.findIndex((choice) => choice.value === select.value)
    setAt(Math.max(0, current))
  }, [shown, select])
  useEffect(() => { list.current?.querySelector('[data-active=true]')?.scrollIntoView({ block: 'nearest' }) }, [at, shown])
  useEffect(() => { if (!document.contains(select)) onClose() })

  const pick = (choice: Choice | undefined) => {
    if (!choice || choice.disabled) return
    choose(select, choice.value)
    onClose()
    select.focus()
  }
  const move = (step: number) => {
    if (!shown.length) return
    let next = at
    for (let count = 0; count < shown.length; count += 1) {
      next = (next + step + shown.length) % shown.length
      if (!shown[next].disabled) break
    }
    setAt(next)
  }

  if (!place) return null
  return (
    <div className="sel-pop" style={{ left: place.left, width: place.width, ...(place.above ? { bottom: window.innerHeight - place.top } : { top: place.top }) }} role="presentation">
      <input
        ref={field}
        className="sel-search"
        type="text"
        placeholder="Search…"
        aria-label="Search options"
        autoComplete="off"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown') { event.preventDefault(); move(1) }
          else if (event.key === 'ArrowUp') { event.preventDefault(); move(-1) }
          else if (event.key === 'Enter') { event.preventDefault(); pick(shown[at]) }
          else if (event.key === 'Tab') { event.preventDefault(); onClose(); select.focus() }
        }}
      />
      <ul ref={list} role="listbox" aria-label={select.getAttribute('aria-label') ?? 'Options'} style={{ maxHeight: POP_MAX_HEIGHT }}>
        {shown.map((choice, index) => (
          <li
            key={`${choice.value}-${index}`}
            role="option"
            aria-selected={choice.value === select.value}
            aria-disabled={choice.disabled || undefined}
            data-active={index === at}
            className={`${choice.value === select.value ? 'on' : ''} ${choice.disabled ? 'off' : ''}`}
            onMouseEnter={() => setAt(index)}
            onMouseDown={(event) => { event.preventDefault(); pick(choice) }}
          >{choice.label || ' '}</li>
        ))}
        {loading && !choices.some((choice) => choice.value !== '') && shown.length ? <li className="none" role="status" aria-disabled="true">Loading…</li> : null}
        {shown.length ? null : <li className="none" role={loading ? 'status' : 'option'} aria-selected={loading ? undefined : 'false'} aria-disabled="true">{loading ? 'Loading…' : 'No match'}</li>}
      </ul>
    </div>
  )
}
