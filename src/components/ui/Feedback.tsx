import type { ReactNode } from 'react'
import { Icon } from './Icon'

export function KeyValue({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <ul className="kv">
      {rows.map(([label, value]) => (
        <li key={label}><b>{label} :</b> {value || '--'}</li>
      ))}
    </ul>
  )
}

export function Segment({ value, options, onChange }: { value: string; options: [string, string][]; onChange: (id: string) => void }) {
  return (
    <div className="seg">
      {options.map(([id, label]) => (
        <button key={id} type="button" className={value === id ? 'active' : ''} onClick={() => onChange(id)}>{label}</button>
      ))}
    </div>
  )
}

/** "N selected" beside Show Records on every list whose rows can be ticked (ticked rows are highlighted by the stylesheet). */
export function SelectedCount({ count }: { count: number }) {
  return <span className={`sel-count${count ? ' on' : ''}`} aria-live="polite">{count} selected</span>
}

/** How many entries of a ticked-rows map are on. */
export const countOn = (ticked: Record<string | number, boolean | undefined>) => Object.values(ticked).filter(Boolean).length

export function PageSize({ value, onChange, selected }: { value: number; onChange: (size: number) => void; selected?: number }) {
  return (
    <>
      <label className="show-rec">
        Show
        <select className="input mini" value={value} onChange={(event) => onChange(Number(event.target.value))}>
          {[10, 25, 50, 100].map((size) => <option key={size} value={size}>{size}</option>)}
        </select>
        Records
      </label>
      {selected === undefined ? null : <SelectedCount count={selected} />}
    </>
  )
}

export function StatusText({ status }: { status: string }) {
  if (status === 'Approved') return <span className="ok"><Icon name="check" /> {status}</span>
  if (status === 'Pending') return <span className="gold">{status}</span>
  if (status === 'Rejected') return <span className="bad">{status}</span>
  return <>{status}</>
}

export function CheckMark({ on }: { on: boolean }) {
  return on ? <span className="ok"><Icon name="check" /></span> : <span className="muted">--</span>
}

export function Toast({ message, kind = 'ok' }: { message: string; kind?: string }) {
  return <div className="toast-wrap"><div className={`toast ${kind}`}>{message}</div></div>
}

export function FilterToggle({ onClick }: { onClick: () => void }) {
  return <button type="button" className="link-btn" onClick={onClick}><Icon name="filter" /><span>Filters</span></button>
}
