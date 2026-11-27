import { useEffect, useRef, useState } from 'react'

/** Searchable checkbox dropdown ("--ALL--" when nothing is picked), with Select All / Clear All Items. */
export function MultiSelect({ value, options, onChange, placeholder = '--ALL--', label }: {
  value: string[]; options: string[]; onChange: (next: string[]) => void; placeholder?: string; label?: string
}) {
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (event: MouseEvent) => { if (box.current && !box.current.contains(event.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])
  const shown = options.filter((option) => option.toLowerCase().includes(search.trim().toLowerCase()))
  const toggle = (option: string) => onChange(value.includes(option) ? value.filter((item) => item !== option) : [...value, option])
  const summary = !value.length ? placeholder : value.length <= 2 ? value.join(', ') : `${value.length} selected`
  return (
    <div className="multi" ref={box}>
      <button type="button" className="input multi-toggle" aria-label={label} aria-expanded={open} onClick={() => setOpen(!open)}>{summary}</button>
      {open ? (
        <div className="multi-pop" role="listbox" aria-multiselectable="true">
          <input className="input" value={search} placeholder="Search" aria-label="Search options" onChange={(event) => setSearch(event.target.value)} />
          <div className="multi-actions">
            <button type="button" className="link-btn" onClick={() => onChange([...new Set([...value, ...shown])])}>&#10004; Select All Items</button>
            <button type="button" className="link-btn" onClick={() => onChange([])}>&#10006; Clear All Items</button>
          </div>
          <div className="multi-list">
            {shown.map((option) => (
              <label key={option} className="multi-item">
                <input type="checkbox" checked={value.includes(option)} onChange={() => toggle(option)} /> {option}
              </label>
            ))}
            {shown.length ? null : <p className="muted">No match</p>}
          </div>
        </div>
      ) : null}
    </div>
  )
}

/** A filter drop-down that takes several values. The value is one text, "Karachi|Lahore", which the API reads as "any of these";
 * nothing picked, or every option picked, is `all` (so a "Select All" never puts hundreds of names in the address). */
export function MultiFilter({ value, options, onChange, label, all = '--ALL--' }: { value: string; options: string[]; onChange: (next: string) => void; label: string; all?: string }) {
  const chosen = !value || value === all || value === '--ALL--' ? [] : value.split('|')
  return <MultiSelect label={label} value={chosen} options={options} onChange={(next) => onChange(!next.length || (options.length > 1 && next.length >= options.length) ? all : next.join('|'))} />
}
