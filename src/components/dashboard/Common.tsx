import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../lib/api'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { MultiSelect } from '../ui/MultiSelect'

export const FILTER_FIELDS: [key: string, label: string][] = [
  ['country', 'ALL Countries'], ['province', 'ALL Provinces'], ['city', 'ALL Cities'], ['area', 'ALL Areas'], ['station', 'All Stations'],
  ['department', 'All Departments'], ['sub_department', 'ALL Sub Departments'], ['employee_group', 'ALL Employee Group'],
]

export type Selection = Record<string, string[]>

export const queryOf = (selection: Selection) =>
  Object.entries(selection).filter(([, list]) => list.length).map(([key, list]) => `${key}=${encodeURIComponent(list.join(','))}`).join('&')

/** The FILTERS card shared by the dashboards: eight multi-selects with Apply and Clear Filters. */
export function FilterCard({ applied, onApply, extra = [], children, compact = false }: {
  applied: Selection; onApply: (next: Selection) => void; extra?: [string, string][]; children?: ReactNode
  /** A narrow card (three columns of filters) for dashboards where the filters sit above the charts. */
  compact?: boolean
}) {
  const [options, setOptions] = useState<Record<string, string[]>>({})
  const [draft, setDraft] = useState<Selection>(applied)
  useEffect(() => { api<Record<string, string[]>>('/dashboard/options').then(setOptions).catch(() => setOptions({})) }, [])
  const fields = useMemo(() => [...FILTER_FIELDS, ...extra], [extra])
  return (
    <section className={`card dash-filters${compact ? ' compact' : ''}`}>
      <header className="card-head"><div className="card-title"><Icon name="filter" /><span>FILTERS</span></div></header>
      <div className="card-body">
        <div className="filters">
          {fields.map(([key, label]) => (
            <div className="field" key={key}>
              <MultiSelect label={label} placeholder={label} value={draft[key] ?? []} options={options[key] ?? []} onChange={(next) => setDraft({ ...draft, [key]: next })} />
            </div>
          ))}
        </div>
        <div className="filter-actions">
          <Button onClick={() => { onApply(draft); setDraft({}) }}>Apply</Button>
          <Button variant="ghost" onClick={() => { setDraft({}); onApply({}) }}>Clear Filters</Button>
        </div>
        {children}
      </div>
    </section>
  )
}

export function DashCard({ title, extra, children, wide = false }: { title: string; extra?: ReactNode; children: ReactNode; wide?: boolean }) {
  return (
    <section className={`card${wide ? ' wide' : ''}`}>
      <header className="card-head"><div className="card-title"><span>{title}</span></div>{extra ? <div className="chart-controls">{extra}</div> : null}</header>
      <div className="card-body">{children}</div>
    </section>
  )
}

/** `link` makes the first cell of every row a link to the page it returns for that row. */
export function SimpleTable({ columns, rows, empty = 'No Record Found', link }: { columns: string[]; rows: (string | number | ReactNode)[][]; empty?: ReactNode; link?: (rowIndex: number) => string }) {
  return (
    <div className="card-body scroll">
      <table className="mini-table">
        <thead><tr>{columns.map((column) => <th key={column}>{column}</th>)}</tr></thead>
        <tbody>
          {rows.map((row, index) => <tr key={index}>{row.map((cell, at) => <td key={at}>{at === 0 && link ? <Link className="linkish" to={link(index)}>{cell}</Link> : typeof cell === 'number' ? cell.toLocaleString('en-US') : cell}</td>)}</tr>)}
          {rows.length ? null : <tr><td className="empty" colSpan={columns.length}>{empty}</td></tr>}
        </tbody>
      </table>
    </div>
  )
}

/** Tracks loading and errors for a dashboard request that re-runs when its URL changes. */
export function useFetch<T>(path: string | null): { data: T | null; error: string; loading: boolean } {
  const [state, setState] = useState<{ data: T | null; error: string; loading: boolean }>({ data: null, error: '', loading: Boolean(path) })
  useEffect(() => {
    if (!path) return
    let stale = false
    setState((current) => ({ ...current, loading: true, error: '' }))
    api<T>(path)
      .then((data) => { if (!stale) setState({ data, error: '', loading: false }) })
      .catch((failure) => { if (!stale) setState({ data: null, error: failure instanceof Error ? failure.message : 'Could not load.', loading: false }) })
    return () => { stale = true }
  }, [path])
  return state
}
