import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import systemLogs from '../../data/systemLogs.json'
import { api, ApiError } from '../../lib/api'
import { isoDate } from '../../lib/dates'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Field } from '../ui/Field'
import { Icon } from '../ui/Icon'
import { Panel } from '../ui/Panel'

type TabId = 'data' | 'login' | 'exception'
type FilterKind = 'multi' | 'people' | 'text' | 'select' | 'date'
type OptionSource = 'modules' | 'logTypes' | 'flags' | 'methods'
type Column = { key: string; label: string; kind?: string; addressLabel?: string }
type FilterField = { key: string; label: string; kind: FilterKind; options?: OptionSource; match?: string; hidden?: boolean }
type LogRow = Record<string, string>
type Person = Record<string, string>
type Options = { people: Person[]; lookups: Record<string, string[]> }
type Found = { rows: LogRow[]; total: number }
type Tab = {
  id: TabId
  label: string
  visible: boolean
  requiresSuperAdmin: boolean
  dateField: string
  columns: Column[]
  filters: FilterField[]
  rows: LogRow[]
}

const page = systemLogs
const tabs = page.tabs as Tab[]
const visibleTabs = tabs.filter((tab) => tab.visible)
const monthNames = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const months: Record<string, number> = Object.fromEntries(monthNames.map((name, index) => [name, index]))

function liveDate(date: Date) {
  return `${String(date.getDate()).padStart(2, '0')}/${monthNames[date.getMonth()]}/${date.getFullYear()}`
}

function monthStart() {
  const today = new Date()
  return liveDate(new Date(today.getFullYear(), today.getMonth(), 1))
}

function blankFilters() {
  const values: Record<string, string | string[]> = {}
  for (const tab of tabs) {
    for (const field of tab.filters) {
      if (field.kind === 'multi' || field.kind === 'people') values[field.key] = []
      else if (field.kind === 'select') values[field.key] = page.messages.allOption
      else if (field.kind === 'date' && field.key === 'from') values[field.key] = monthStart()
      else if (field.kind === 'date' && field.key === 'to') values[field.key] = liveDate(new Date())
      else values[field.key] = ''
    }
  }
  return values
}

function unique(values: string[]) {
  return [...new Set(values.filter(Boolean))]
}

function includes(value: string, query: string) {
  if (!query.trim()) return true
  return value.toLowerCase().includes(query.trim().toLowerCase())
}

function same(selected: string, value: string) {
  return selected === page.messages.all || selected === page.messages.allOption || selected === value
}

function chosen(selected: string[], value: string) {
  return selected.length === 0 || selected.includes(value)
}

function logDate(value: string) {
  const head = value.split(' ')[0] ?? ''
  const [day, month, year] = (head.includes('/') ? head.split('/') : head.split('-'))
  const monthIndex = months[month]
  if (!day || monthIndex === undefined || !year) return null
  return new Date(Number(year), monthIndex, Number(day))
}

function inRange(value: string, from: string, to: string) {
  const date = logDate(value)
  if (!date) return true
  const start = logDate(from)
  const end = logDate(to)
  if (start && date < start) return false
  if (end && date > new Date(end.getFullYear(), end.getMonth(), end.getDate(), 23, 59, 59)) return false
  return true
}

function selectOptions(source: OptionSource) {
  if (source === 'modules') return [page.messages.allOption, ...page.modules.map((item) => item.name)]
  if (source === 'logTypes') return [page.messages.allOption, ...page.logTypes.map((item) => item.name)]
  if (source === 'methods') return [page.messages.allOption, ...page.methods]
  return [page.messages.allOption, ...page.flags]
}

function multiOptions(field: FilterField, options: Options) {
  if (field.kind === 'people') {
    return options.people.map((person) => ({ value: person.name, label: person.code ? `${person.name} (${person.code})` : person.name }))
  }
  return (options.lookups[field.key] ?? []).map((value) => ({ value, label: value }))
}

/** The filters as the server's query string: the dates as yyyy-mm-dd, "--ALL--" and empty boxes left out. */
function queryFor(tab: Tab, values: Record<string, string | string[]>) {
  const params = new URLSearchParams()
  for (const field of tab.filters) {
    if (field.hidden) continue
    const value = values[field.key]
    if (field.kind === 'multi' || field.kind === 'people') (value as string[]).forEach((item) => params.append(field.key, item))
    else if (field.kind === 'date') {
      const date = logDate(String(value ?? ''))
      if (date) params.set(field.key, isoDate(date))
    } else if (field.kind === 'select' && field.options === 'flags') continue
    else if (String(value ?? '').trim() && value !== page.messages.allOption) params.set(field.key, String(value).trim())
  }
  return params.toString()
}

function detailText(row: LogRow) {
  return page.detailLines.map((line) => `${line.label} : ${row[line.key] ?? ''}`).join('\n')
}

function matches(tab: Tab, row: LogRow, filters: Record<string, string | string[]>, marked: boolean) {
  for (const field of tab.filters) {
    if (field.hidden) continue
    const selected = filters[field.key]
    if (field.kind === 'multi' || field.kind === 'people') {
      if (!chosen(selected as string[], row[field.key] ?? '')) return false
    } else if (field.kind === 'text') {
      const target = row[field.match ?? field.key] ?? ''
      if (!includes(target, String(selected ?? ''))) return false
    } else if (field.kind === 'select' && field.options === 'flags') {
      if (selected === 'Mark' && !marked) return false
      if (selected === 'UnMark' && marked) return false
    } else if (field.kind === 'select') {
      if (!same(String(selected ?? ''), row[field.key] ?? '')) return false
    }
  }
  const from = filters.from
  const to = filters.to
  if (tab.filters.some((field) => field.kind === 'date') && !inRange(row[tab.dateField] ?? '', String(from ?? ''), String(to ?? ''))) return false
  return true
}

export function SystemLogs() {
  const app = useApp()
  const currentTab = visibleTabs.find((tab) => tab.id === app.logsTab) ?? visibleTabs[0]
  const [filters, setFilters] = useState(blankFilters)
  const [applied, setApplied] = useState<Record<string, boolean>>({})
  const [marks, setMarks] = useState<Record<string, boolean>>({})
  const [options, setOptions] = useState<Options>({ people: [], lookups: {} })
  const [found, setFound] = useState<Record<string, Found>>({})
  const [loading, setLoading] = useState(false)
  const [problem, setProblem] = useState('')
  const [pageIndex, setPageIndex] = useState(1)
  const size = page.pageSizes.includes(app.sizes.logs) ? app.sizes.logs : 25

  useEffect(() => {
    api<Options>('/system-logs/options').then(setOptions).catch((error) => setProblem(error instanceof ApiError ? error.message : 'The filters could not be loaded.'))
  }, [])

  const loaded = found[currentTab.id]
  const rows = useMemo(() => {
    if (!applied[currentTab.id] || !loaded) return []
    return loaded.rows.filter((row) => matches(currentTab, row, filters, Boolean(marks[row.id])))
  }, [applied, currentTab, filters, loaded, marks])

  const pages = Math.max(1, Math.ceil(rows.length / size))
  const current = Math.min(pageIndex, pages)
  const visible = rows.slice((current - 1) * size, current * size)
  const empty = problem || (loading ? 'Loading...' : applied[currentTab.id] ? page.messages.noRecords : page.messages.beforeApply)

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const data = Object.fromEntries(new FormData(event.currentTarget).entries())
    const text = Object.fromEntries(Object.entries(data).map(([key, value]) => [key, String(value)]))
    const next = { ...filters, ...text }
    setFilters(next)
    setPageIndex(1)
    setProblem('')
    setLoading(true)
    const tab = currentTab
    api<Found>(`/system-logs/${tab.id === 'login' ? 'last-logins' : 'data'}?${queryFor(tab, next)}`)
      .then((result) => { setFound((current) => ({ ...current, [tab.id]: result })); setApplied((current) => ({ ...current, [tab.id]: true })) })
      .catch((error) => setProblem(error instanceof ApiError ? error.message : 'The logs could not be loaded.'))
      .finally(() => setLoading(false))
  }

  const cellText = (row: LogRow, column: Column, index: number) => {
    if (column.key === 'rowNumber') return String(index + 1)
    if (column.kind === 'details') return detailText(row)
    if (column.kind === 'address') return `${column.addressLabel} : ${row.iPAddress ?? ''}`
    if (column.key === 'uRL' && (row.uRL ?? '').length > 30) return `${row.uRL.slice(0, 30)}...`
    return row[column.key] ?? ''
  }

  return (
    <Panel title={page.title} extra={<button type="button" className="log-filter" onClick={() => app.toggleFilters('logs')}><span className="log-angles" aria-hidden="true"><i /><i /></span>{page.messages.filters}</button>}>
      <div className="split-setup">
        <nav className="inner-nav log-tabs vertical" aria-label={page.title}>
          {visibleTabs.map((tab) => (
            <a key={tab.id} href="/organization/system-logs" className={currentTab.id === tab.id ? 'active' : ''} onClick={(event) => { event.preventDefault(); setPageIndex(1); app.patch({ logsTab: tab.id }) }}>{tab.label}</a>
          ))}
        </nav>
        <div>
          <div className="log-section">{currentTab.label}</div>
          {app.openFilters.logs ? (
            <form key={`${currentTab.id}|${applied[currentTab.id]}|${filters.from}|${filters.to}`} className="filters" onSubmit={submit}>
              {currentTab.filters.filter((field) => !field.hidden).map((field) => (
                field.kind === 'multi' || field.kind === 'people' ? (
                  <MultiSelect key={field.key} label={field.label} options={multiOptions(field, options)} value={filters[field.key] as string[]} onChange={(value) => setFilters((currentFilters) => ({ ...currentFilters, [field.key]: value }))} />
                ) : (
                  <Field
                    key={field.key}
                    label={field.label}
                    name={field.key}
                    type={field.kind === 'select' ? 'select' : 'text'}
                    value={String(filters[field.key] ?? '')}
                    placeholder={field.kind === 'date' ? page.messages.selectDate : page.messages.typeSomething}
                    options={field.kind === 'select' && field.options ? selectOptions(field.options) : undefined}
                  />
                )
              ))}
              <div className="filter-actions">
                <Button type="submit">{page.messages.apply}</Button>
                <Button variant="ghost" onClick={() => { setFilters(blankFilters()); setApplied((currentApplied) => ({ ...currentApplied, [currentTab.id]: false })); setProblem(''); setPageIndex(1) }}>{page.messages.clearFilters}</Button>
              </div>
            </form>
          ) : null}
          <div className="table-tools">
            <label className="show-rec">
              {page.messages.show}
              <select className="input mini" value={size} onChange={(event) => { app.setPageSize('logs', Number(event.target.value)); setPageIndex(1) }}>
                {page.pageSizes.map((option) => <option key={option} value={option}>{option}</option>)}
              </select>
              {page.messages.records}
            </label>
            <ExportMenu onPdf={() => exportPrint(currentTab, rows)} onExcel={() => app.download('system-logs.csv', exportRows(currentTab, rows))} />
          </div>
          <div className="table-wrap">
            <table className="wide">
              <thead><tr>{currentTab.columns.map((column) => <th key={column.key || column.label}>{column.label}</th>)}</tr></thead>
              {visible.length ? (
                <tbody>
                  {visible.map((row, index) => (
                    <tr key={row.id} className={marks[row.id] ? 'marked' : undefined}>
                      {currentTab.columns.map((column) => {
                        const serial = (current - 1) * size + index + 1
                        if (column.key === 'mark') {
                          return (
                            <td key={column.key}>
                              <button type="button" className={marks[row.id] ? 'mark-btn on' : 'mark-btn'} aria-label={marks[row.id] ? page.messages.unmark : page.messages.mark} onClick={() => setMarks((currentMarks) => ({ ...currentMarks, [row.id]: !currentMarks[row.id] }))}>
                                <svg viewBox="0 0 24 24" fill={marks[row.id] ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="2"><path d="M6 3h12v18l-6-4-6 4z" /></svg>
                              </button>
                            </td>
                          )
                        }
                        const text = cellText(row, column, serial - 1)
                        return (
                          <td key={column.key} title={column.key === 'uRL' ? row.uRL : column.key === 'action' ? row.description : undefined}>
                            {column.kind === 'profile' ? <button type="button" className="log-name" onClick={() => openProfile(row.userName, options.people)}>{text}</button> : column.kind === 'details' ? <Detail text={text} /> : text}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              ) : null}
            </table>
            {visible.length ? null : <div className="empty">{empty}</div>}
          </div>
          {rows.length ? (
            <div className="log-pager">
              <span>{(current - 1) * size + 1} - {Math.min(current * size, rows.length)} of {rows.length} {page.messages.records}</span>
              <div>
                <button type="button" disabled={current === 1} onClick={() => setPageIndex(1)}>{page.messages.first}</button>
                <button type="button" disabled={current === 1} onClick={() => setPageIndex(current - 1)}>{page.messages.previous}</button>
                <button type="button" disabled={current === pages} onClick={() => setPageIndex(current + 1)}>{page.messages.next}</button>
                <button type="button" disabled={current === pages} onClick={() => setPageIndex(pages)}>{page.messages.last}</button>
              </div>
            </div>
          ) : null}
          {loaded && loaded.total > loaded.rows.length ? <div className="empty">Showing the newest {loaded.rows.length} of {loaded.total} matching records. Narrow the dates or the filters to see the rest.</div> : null}
        </div>
      </div>
    </Panel>
  )
}

function MultiSelect({ label, options, value, onChange }: { label: string; options: { value: string; label: string }[]; value: string[]; onChange: (value: string[]) => void }) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])
  // Every word typed must be in the label (name and code), in any order and however the spaces fall; several people share a name, so rows are keyed by their label.
  const words = query.toLowerCase().split(/\s+/).filter(Boolean)
  const shown = options.filter((option) => { const label = option.label.toLowerCase().replace(/\s+/g, ' '); return words.every((word) => label.includes(word)) })
  const picked = [...new Set(options.filter((option) => value.includes(option.value)).map((option) => option.value))]
  const caption = value.length === 0 || value.length === options.length ? page.messages.all : picked.join(', ')
  return (
    <div className="field mu" ref={root}>
      <span>{label}</span>
      <button type="button" className="mu-btn" aria-label={`${label} ${caption}`} aria-expanded={open} onClick={() => setOpen((current) => !current)}>
        <span className="mu-caption">{caption}</span>
        <span className="mu-caret" />
      </button>
      {open ? (
        <div className="mu-menu">
          <div className="mu-actions">
            <button type="button" className="mu-clear" onClick={() => onChange([])}>{page.messages.clearAll}</button>
          </div>
          <input className="input" placeholder={page.messages.search} value={query} onChange={(event) => setQuery(event.target.value)} />
          {shown.map((option) => (
            <label key={option.label} className="mu-item">
              <input
                type="checkbox"
                checked={value.includes(option.value)}
                onChange={() => onChange(value.includes(option.value) ? value.filter((item) => item !== option.value) : [...value, option.value])}
              />
              {option.label}
            </label>
          ))}
          {shown.length ? null : <p className="muted">No match</p>}
        </div>
      ) : null}
    </div>
  )
}

function ExportMenu({ onPdf, onExcel }: { onPdf: () => void; onExcel: () => void }) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])
  return (
    <div className="export-menu" ref={root}>
      <button type="button" className="export-btn" aria-label="Export" aria-expanded={open} onClick={() => setOpen((current) => !current)}>
        <Icon name="download" />
        <span className="mu-caret" />
      </button>
      {open ? (
        <div className="export-list">
          <button type="button" onClick={() => { setOpen(false); onPdf() }}>{page.messages.exportPdf}</button>
          <button type="button" onClick={() => { setOpen(false); onExcel() }}>{page.messages.exportExcel}</button>
        </div>
      ) : null}
    </div>
  )
}

function Detail({ text }: { text: string }) {
  if (!text) return null
  return (
    <div className="log-meta">
      {text.split('\n').map((line) => {
        const [label, ...rest] = line.split(' : ')
        return <div key={label}><b>{label} :</b> {rest.join(' : ')}</div>
      })}
    </div>
  )
}

function openProfile(name: string, people: Person[]) {
  const person = people.find((item) => item.name === name)
  const popup = window.open('', '_blank', 'width=1200,height=400')
  if (!popup || !person) return
  const rows = [
    ['Code', person.code],
    ['Name', person.name],
    ['Designation', person.designation],
    ...page.detailLines.map((line) => [line.label, String(person[line.key] ?? '')]),
  ]
  popup.document.write(`<!doctype html><title>Employee Profile</title><style>body{font:13px Lato,sans-serif;margin:24px;color:#243140}h1{font-size:18px;color:#23548f}div{padding:4px 0}b{display:inline-block;width:140px}</style><h1>Employee Profile</h1>${rows.map(([label, value]) => `<div><b>${escapeHtml(label)}</b>${escapeHtml(value)}</div>`).join('')}`)
  popup.document.close()
}

/** Log text (a failed sign-in keeps whatever was typed as the e-mail) must never reach a print window as markup. */
const escapeHtml = (value: unknown) => String(value ?? '').replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] ?? char)

function exportRows(tab: Tab, rows: LogRow[]) {
  const columns = tab.columns.filter((column) => column.key !== 'mark')
  return [
    columns.map((column) => column.label),
    ...rows.map((row, index) => columns.map((column) => {
      if (column.key === 'rowNumber') return String(index + 1)
      if (column.kind === 'details') return detailText(row).replaceAll('\n', ' | ')
      if (column.kind === 'address') return `${column.addressLabel} : ${row.iPAddress ?? ''}`
      return row[column.key] ?? ''
    })),
  ]
}

function exportPrint(tab: Tab, rows: LogRow[]) {
  const grid = exportRows(tab, rows)
  const [header, ...body] = grid
  const table = `<table><thead><tr>${header.map((column) => `<th>${escapeHtml(column)}</th>`).join('')}</tr></thead><tbody>${
    body.map((row) => `<tr>${row.map((cell) => `<td>${escapeHtml(cell)}</td>`).join('')}</tr>`).join('')
  }</tbody></table>`
  const popup = window.open('', '_blank', 'noopener')
  if (!popup) return
  popup.document.write(`<!doctype html><title>${escapeHtml(page.title)}</title><style>body{font:13px Lato,sans-serif}table{border-collapse:collapse;width:100%}th,td{border:1px solid #d7dee7;padding:6px;text-align:left}</style>${table}`)
  popup.document.close()
}
