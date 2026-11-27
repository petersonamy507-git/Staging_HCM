import { useEffect, useMemo, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { Panel } from '../ui/Panel'
import { Loading } from '../ui/Loading'

export type StaffingKind = 'quota' | 'balance' | 'schedule'

type Row = Record<string, string | number | null | Record<string, number>> & { id: number; figures?: Record<string, number> }
type PageResult = { items: Row[]; total: number; columns?: string[] }
type Options = { departments: string[]; stations: string[]; values: string[]; periods: string[] }

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const PAGE_SIZES = [25, 50, 100, 200]

const KINDS: Record<StaffingKind, {
  title: string
  path: string
  valueLabel: string
  valueParam: string
  periodLabel: string
  columns: [label: string, key: string][]
}> = {
  quota: {
    title: 'Employee Leave Quota',
    path: '/leave-quotas',
    valueLabel: 'Leave Type',
    valueParam: 'leave_type',
    periodLabel: 'Year',
    columns: [
      ['Leave Type', 'leave_type'], ['Quota Start', 'quota_start'], ['Quota End', 'quota_end'], ['Compensatory', 'compensatory'],
      ['Allowed', 'allowed'], ['Carried Over', 'carried_over'], ['Taken', 'taken'], ['Club/Sandwich', 'club_sandwich'],
      ['Penalty', 'penalty'], ['Pending', 'pending'], ['Remaining', 'remaining'],
    ],
  },
  balance: {
    title: 'Opening Leave Balance',
    path: '/leave-balances',
    valueLabel: '',
    valueParam: '',
    periodLabel: 'Period',
    columns: [['Grade', 'grade']],
  },
  schedule: {
    title: 'Schedule',
    path: '/work-schedules',
    valueLabel: 'Schedule',
    valueParam: 'schedule_name',
    periodLabel: 'Month',
    columns: [['Schedule', 'schedule_name'], ['Month', 'month'], ['Year', 'year']],
  },
}

const periodText = (kind: StaffingKind, period: string) => {
  if (kind === 'quota') return period
  const [year, month] = period.split('-')
  return `${MONTHS[Number(month) - 1] ?? month} ${year}`
}

const cell = (key: string, value: unknown) => {
  if (value === null || value === undefined || value === '') return '--'
  if (key === 'month') return MONTHS[Number(value) - 1] ?? String(value)
  if (typeof value === 'number') return Number.isInteger(value) && key !== 'figures' ? String(value) : value.toFixed(2)
  return String(value)
}

/** Read-only, server-paged view of the imported leave quota, leave balance and work schedule data. */
export function StaffingReport({ kind }: { kind: StaffingKind }) {
  const app = useApp()
  const config = KINDS[kind]
  const [options, setOptions] = useState<Options>({ departments: [], stations: [], values: [], periods: [] })
  const [filters, setFilters] = useState({ q: '', department: '', station: '', value: '', period: '' })
  const [applied, setApplied] = useState(filters)
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(25)
  const [result, setResult] = useState<PageResult>({ items: [], total: 0 })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    api<Options>(`${config.path}/options`).then(setOptions).catch(() => undefined)
  }, [config.path])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    const params = new URLSearchParams({ page: String(page), size: String(size) })
    if (applied.q.trim()) params.set('q', applied.q.trim())
    if (applied.department) params.set('department', applied.department)
    if (applied.station) params.set('station', applied.station)
    if (applied.value && config.valueParam) params.set(config.valueParam, applied.value)
    if (applied.period) params.set(kind === 'quota' ? 'year' : 'period', applied.period)
    api<PageResult>(`${config.path}?${params}`)
      .then((data) => { if (!cancelled) { setResult(data); setError('') } })
      .catch((failure) => {
        if (cancelled) return
        setResult({ items: [], total: 0 })
        setError(failure instanceof ApiError && failure.status === 403 ? 'Your role does not have access to this report.' : failure instanceof ApiError ? failure.message : 'Could not load the report.')
      })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [applied, page, size, config.path, config.valueParam, kind])

  const figureColumns = kind === 'balance' ? result.columns ?? [] : []
  const pages = Math.max(1, Math.ceil(result.total / size))
  const window = useMemo(() => {
    const start = Math.max(1, Math.min(page - 3, pages - 6))
    return Array.from({ length: Math.min(7, pages) }, (_, index) => start + index)
  }, [page, pages])
  const set = (name: keyof typeof filters, value: string) => setFilters((current) => ({ ...current, [name]: value }))
  const apply = () => { setPage(1); setApplied(filters); setFilters({ q: '', department: '', station: '', value: '', period: '' }) }
  const clear = () => { const empty = { q: '', department: '', station: '', value: '', period: '' }; setFilters(empty); setPage(1); setApplied(empty) }

  const heads = ['S#', 'Code', 'Employee', 'Station', 'Department', 'Designation', ...config.columns.map(([label]) => label), ...figureColumns]
  const download = () => {
    const rows = result.items.map((row, index) => [
      String((page - 1) * size + index + 1), String(row.employee_code), String(row.employee_name), String(row.station), String(row.department), String(row.designation),
      ...config.columns.map(([, key]) => cell(key, row[key])), ...figureColumns.map((name) => cell('figures', row.figures?.[name])),
    ])
    app.download(`${config.title.replace(/\s+/g, '-')}.csv`, [heads, ...rows])
  }

  return (
    <Panel title={config.title}>
      <form className="filters" onSubmit={(event) => { event.preventDefault(); apply() }}>
        <label className="field"><span>Search</span><input className="input" value={filters.q} placeholder="Name or code" onChange={(event) => set('q', event.target.value)} /></label>
        <label className="field"><span>Department</span>
          <select className="input" value={filters.department} onChange={(event) => set('department', event.target.value)}>
            <option value="">--ALL--</option>{options.departments.map((name) => <option key={name} value={name}>{name}</option>)}
          </select>
        </label>
        <label className="field"><span>Station</span>
          <select className="input" value={filters.station} onChange={(event) => set('station', event.target.value)}>
            <option value="">--ALL--</option>{options.stations.map((name) => <option key={name} value={name}>{name}</option>)}
          </select>
        </label>
        {config.valueParam ? (
          <label className="field"><span>{config.valueLabel}</span>
            <select className="input" value={filters.value} onChange={(event) => set('value', event.target.value)}>
              <option value="">--ALL--</option>{options.values.map((name) => <option key={name} value={name}>{name}</option>)}
            </select>
          </label>
        ) : null}
        <label className="field"><span>{config.periodLabel}</span>
          <select className="input" value={filters.period} onChange={(event) => set('period', event.target.value)}>
            <option value="">--ALL--</option>{options.periods.map((name) => <option key={name} value={name}>{periodText(kind, name)}</option>)}
          </select>
        </label>
        <div className="filter-actions">
          <Button type="submit">Search</Button>
          <Button variant="ghost" onClick={clear}>Clear Filters</Button>
        </div>
      </form>
      <div className="table-tools">
        <label className="show-rec">
          Show
          <select className="input mini" value={size} onChange={(event) => { setSize(Number(event.target.value)); setPage(1) }}>
            {PAGE_SIZES.map((option) => <option key={option} value={option}>{option}</option>)}
          </select>
          Records
        </label>
        <div className="toolbar-btns">
          <Button variant="ghost" onClick={download}><Icon name="download" /> Download</Button>
        </div>
      </div>
      <div className="table-wrap">
        <table className="wide">
          <thead><tr>{heads.map((heading) => <th key={heading}>{heading}</th>)}</tr></thead>
          <tbody>
            {result.items.map((row, index) => (
              <tr key={row.id}>
                <td>{(page - 1) * size + index + 1}</td>
                <td>{String(row.employee_code)}</td>
                <td>{String(row.employee_name)}</td>
                <td>{cell('station', row.station)}</td>
                <td>{cell('department', row.department)}</td>
                <td>{cell('designation', row.designation)}</td>
                {config.columns.map(([, key]) => <td key={key}>{cell(key, row[key])}</td>)}
                {figureColumns.map((name) => <td key={name}>{cell('figures', row.figures?.[name])}</td>)}
              </tr>
            ))}
            {result.items.length ? null : <tr><td colSpan={heads.length} className="empty">{loading ? <Loading /> : error || 'No Record Found'}</td></tr>}
          </tbody>
        </table>
      </div>
      {result.total ? (
        <div className="log-pager">
          <span>Records {(page - 1) * size + 1} - {Math.min(page * size, result.total)} of {result.total}</span>
          <div>
            <button type="button" disabled={page === 1} onClick={() => setPage(1)}>First</button>
            {window.map((number) => <button key={number} type="button" className={number === page ? 'on' : ''} onClick={() => setPage(number)}>{number}</button>)}
            <button type="button" disabled={page === pages} onClick={() => setPage(page + 1)}>Next</button>
            <button type="button" disabled={page === pages} onClick={() => setPage(pages)}>Last</button>
          </div>
        </div>
      ) : null}
    </Panel>
  )
}
