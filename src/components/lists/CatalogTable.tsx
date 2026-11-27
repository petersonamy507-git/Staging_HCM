import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { anyDef, screenOf } from '../../data/catalogs'
import type { ConstantDef, ConstField, ConstFilter } from '../../data/constants'
import { ApiError, api, apiAll } from '../../lib/api'
import { chainProblem, parseChain, saveChains, type Chain } from '../../lib/chains'
import { displayDate, formatStamp, toIso } from '../../lib/dates'
import { downloadTemplate, headerKey, readTable, UPLOAD_ACCEPT } from '../../lib/uploads'
import { uploadInfo } from '../../data/uploads'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { Modal } from '../ui/Modal'
import { MultiSelect } from '../ui/MultiSelect'
import { PasswordInput } from '../ui/PasswordInput'
import { RichText, plainText } from '../ui/RichText'
import { ApprovalChainEditor } from './ApprovalChainEditor'
import { MenuButton, RecordMenu } from './RecordMenu'
import { Loading } from '../ui/Loading'
import { KeyValue } from '../ui/Feedback'
import type { Employee } from '../../types'
import { cleanInput } from '../../lib/inputRules'

/** What a device answered when its connection was checked. */
type DeviceLink = { connected: boolean; message: string; via?: string; serial?: string; device_time?: string; users?: number | null; records?: number | null; checked_at: string }

type Cell = string | string[]
export type Rec = { id: number; cells: Cell[]; status: string; created_by: string; modified_by: string; created_at: string; updated_at: string }
type Values = Record<string, Cell>
type Sources = { rows: Record<string, Rec[]>; employees: string[]; departments: string[] }

const PAGE_SIZES = [10, 25, 50, 100]

export const cellText = (value: Cell | undefined) => (Array.isArray(value) ? value.filter(Boolean).join(', ') : String(value ?? ''))
const fieldIndex = (def: ConstantDef, key: string) => def.fields.findIndex((field) => field.key === key)
const valueOf = (def: ConstantDef, rec: Rec, key: string) => cellText(rec.cells[fieldIndex(def, key)])
/** The cell as shown in the list: dates as 21-Oct-2026. */
/** 20:00 as 08:00:00 PM. */
const clock12 = (value: string) => {
  const found = /^(\d{1,2}):(\d{2})/.exec(value)
  if (!found) return value
  const hours = Number(found[1])
  return `${String(hours % 12 === 0 ? 12 : hours % 12).padStart(2, '0')}:${found[2]}:00 ${hours >= 12 ? 'PM' : 'AM'}`
}
const shownOf = (def: ConstantDef, rec: Rec, key: string) => {
  const field = def.fields[fieldIndex(def, key)]
  const text = valueOf(def, rec, key) || (field?.showDefault ? field.defaultValue ?? '' : '')
  if (field?.type === 'richtext') return plainText(text)
  if (field?.secret) return text ? '\u2022'.repeat(8) : ''
  if (field?.suffix && text) return `${text}${field.suffix}`
  if (field?.type === 'date') return displayDate(text)
  if (field?.type === 'time') return clock12(text)
  if (field?.type === 'rows') return `${parseRows(rec.cells[fieldIndex(def, key)]).length}`
  const match = field?.employees ? /^(.*)\(([^()]+)\)\s*$/.exec(text) : null
  return match ? `( ${match[2]} ) ${match[1].trim()}` : text
}
const parseRows = (value: Cell | undefined): Record<string, string>[] => (Array.isArray(value) ? value : []).map((line) => { try { return JSON.parse(line) as Record<string, string> } catch { return {} } })

function blankValues(def: ConstantDef): Values {
  return Object.fromEntries(def.fields.map((field) => [field.key, field.type === 'lines' ? [''] : field.type === 'multi' || field.type === 'rows' ? [] : field.defaultValue ?? '']))
}

function valuesOf(def: ConstantDef, rec: Rec): Values {
  return Object.fromEntries(def.fields.map((field, index) => {
    const cell = rec.cells[index]
    if (field.type === 'lines') return [field.key, Array.isArray(cell) && cell.length ? cell : [cell ? String(cell) : '']]
    if (field.type === 'rows') return [field.key, Array.isArray(cell) ? cell : []]
    if (field.type === 'multi') return [field.key, Array.isArray(cell) ? cell : cell ? String(cell).split(',').map((item) => item.trim()).filter(Boolean) : []]
    return [field.key, cellText(cell) || (field.showDefault ? field.defaultValue ?? '' : '')]
  }))
}

export function parseCsv(text: string) {
  const rows: string[][] = []
  let row: string[] = []
  let field = ''
  let quoted = false
  for (let i = 0; i < text.length; i += 1) {
    const char = text[i]
    if (quoted) {
      if (char === '"' && text[i + 1] === '"') { field += '"'; i += 1 } else if (char === '"') quoted = false
      else field += char
    } else if (char === '"') quoted = true
    else if (char === ',') { row.push(field); field = '' }
    else if (char === '\n' || char === '\r') {
      if (char === '\r' && text[i + 1] === '\n') i += 1
      row.push(field); field = ''
      if (row.some((cell) => cell.trim())) rows.push(row)
      row = []
    } else field += char
  }
  row.push(field)
  if (row.some((cell) => cell.trim())) rows.push(row)
  return rows
}

function optionsFor(field: ConstField, values: Values, sources: Sources): string[] {
  if (field.options) return field.options
  if (field.employees) return sources.employees
  if (field.departments) return sources.departments
  if (!field.from) return []
  const source = anyDef(field.from)
  if (!source) return []
  const nameAt = fieldIndex(source, 'name')
  let rows = (sources.rows[field.from] ?? []).filter((rec) => rec.status !== 'Inactive')
  if (field.parentField && field.matchField) {
    const parent = cellText(values[field.parentField])
    const matchAt = fieldIndex(source, field.matchField)
    rows = parent ? rows.filter((rec) => cellText(rec.cells[matchAt]) === parent) : []
  }
  return [...new Set(rows.map((rec) => cellText(rec.cells[nameAt])).filter(Boolean))]
}

const compact = (text: string) => text.replace(/\s+/g, '')

/** Excel/CSV header for a field: "Designation Name" -> DesignationName, "Country" -> CountryName. */
function templateHeader(field: ConstField) {
  const base = compact(field.label)
  return /(name|code)$/i.test(base) || !(field.key === 'name' || field.type === 'select') ? base : `${base}Name`
}

const clean = (value: string) => (value && value !== '--' ? value : '')
const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const SCOPE: Record<string, (employee: Employee) => string> = {
  country: (e) => e.country, province: (e) => e.province, city: (e) => e.city, area: (e) => e.area, station: (e) => e.station,
  department: (e) => e.department, sub: (e) => e.sub, group: (e) => e.group, vendor: (e) => e.vendor,
}
const SCOPE_ALIAS: Record<string, string> = { sub_department: 'sub', employee_group: 'group' }
const scopeChoices = (employees: Employee[], key: string) => [...new Set(employees.map((employee) => clean(SCOPE[SCOPE_ALIAS[key] ?? key]?.(employee) ?? '')).filter(Boolean))].sort()
const scopeKey = (filter: ConstFilter) => SCOPE_ALIAS[filter.key] ?? filter.key
const employeeCode = (label: string) => /\(([^()]+)\)\s*$/.exec(label)?.[1] ?? ''

const visibleField = (field: ConstField, values: Values) => !field.showWhen || field.showWhen.values.includes(cellText(values[field.showWhen.field]))

export function Bookmark({ on, onClick }: { on: boolean; onClick: () => void }) {
  return (
    <button type="button" className={on ? 'mark-btn on' : 'mark-btn'} aria-label={on ? 'Unmark' : 'Mark'} onClick={onClick}>
      <svg viewBox="0 0 24 24" fill={on ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="2"><path d="M6 3h12v18l-6-4-6 4z" /></svg>
    </button>
  )
}

function Stamp({ at, by }: { at: string; by: string }) {
  if (!at) return <>--</>
  return <>{formatStamp(at)}{by ? <><br /><span>By </span><button type="button" className="log-name">{by}</button></> : null}</>
}

type FormProps = {
  def: ConstantDef
  /** Fields preset by an extra add button. */
  defaults?: Record<string, string>
  titleOverride?: string
  /** Shown as a page of its own (with Back) rather than a dialog. */
  page?: boolean
  editing: Rec | null
  existing: Rec[]
  sources: Sources
  onClose: () => void
  onSaved: (message: string) => void
}

const BULK_LABELS: Record<string, string> = { country: 'Country', province: 'Province', city: 'City', area: 'Area', vendor: 'Vendor', station: 'Station', department: 'Department', sub: 'Sub Department', group: 'Employee Group' }

function CatalogForm({ def, page, defaults, titleOverride, editing, existing, sources, onClose, onSaved }: FormProps) {
  const app = useApp()
  const bulk = def.bulk && !editing ? def.bulk : null
  const employeeKey = def.employeeField ?? 'employee'
  const [scopes, setScopes] = useState<Record<string, string>>({})
  const [values, setValues] = useState<Values>(() => (editing ? valuesOf(def, editing) : { ...blankValues(def), ...(defaults ?? {}) }))
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState('')

  const setValue = (field: ConstField, value: Cell) => {
    setValues((current) => {
      const next: Values = { ...current, [field.key]: value }
      // A change to a parent select clears the dependent selects that listed it.
      for (const child of def.fields) if (child.parentField === field.key) next[child.key] = ''
      if (field.exclusive && value === 'Yes') next[field.exclusive] = 'No'
      return next
    })
    setErrors((current) => ({ ...current, [field.key]: '' }))
  }

  const submit = async () => {
    const found: Record<string, string> = {}
    for (const field of def.fields) {
      if (!visibleField(field, values) || (bulk && field.key === employeeKey)) continue
      const value = values[field.key]
      if (field.required && !cellText(value).trim()) found[field.key] = `${field.label} is required.`
      if (field.type === 'number' && cellText(value).trim() && Number.isNaN(Number(cellText(value)))) found[field.key] = `${field.label} must be a number.`
      if (field.type === 'chain') { const problem = chainProblem(parseChain(cellText(value))); if (problem) found[field.key] = problem }
    }
    const nameAt = fieldIndex(def, 'name')
    const typed = cellText(values.name).trim().toLowerCase()
    if (!found.name && typed && existing.some((rec) => rec.id !== editing?.id && cellText(rec.cells[nameAt]).trim().toLowerCase() === typed)) {
      found.name = `${def.title} "${cellText(values.name).trim()}" already exists.`
    }
    setErrors(found)
    if (Object.keys(found).length) return
    const cellsFor = (employeeLabel: string | null) => def.fields.map((field) => {
      if (employeeLabel !== null && field.key === employeeKey) return employeeLabel
      const value = visibleField(field, values) ? values[field.key] : field.type === 'multi' || field.type === 'lines' || field.type === 'rows' ? [] : ''
      return Array.isArray(value) ? value.map((line) => line.trim()).filter(Boolean) : String(value ?? '').trim()
    })
    const cells = cellsFor(null)
    if (bulk) {
      const chosen = app.employees.filter((employee) => employee.accountStatus === 'Active'
        && bulk.every((key) => !scopes[key] || clean(SCOPE[key](employee)) === scopes[key]) && (!scopes.employee || `${employee.name} (${employee.code})` === scopes.employee))
      if (!chosen.length) { setFailure('No employee matches the selection.'); return }
      setBusy(true)
      setFailure('')
      try {
        await api(`/records/${screenOf(def)}/bulk`, { method: 'POST', body: { items: chosen.map((employee) => ({ cells: cellsFor(`${employee.name} (${employee.code})`), status: def.active ? 'Active' : '' })) } })
        onSaved(`${def.title} added for ${chosen.length} employee${chosen.length === 1 ? '' : 's'}.`)
      } catch (error) {
        setFailure(error instanceof ApiError ? error.message : 'Could not save. Try again.')
      } finally {
        setBusy(false)
      }
      return
    }
    setBusy(true)
    setFailure('')
    try {
      const body = { cells, status: editing ? editing.status : def.active ? 'Active' : '' }
      if (editing) await api(`/records/${screenOf(def)}/${editing.id}`, { method: 'PUT', body })
      else await api(`/records/${screenOf(def)}`, { method: 'POST', body })
      const chains: Record<string, Chain> = {}
      def.fields.forEach((field) => { if (field.type === 'chain' && field.chainKey) chains[field.chainKey(values)] = parseChain(cellText(values[field.key])) })
      if (Object.keys(chains).length) await saveChains(chains)
      onSaved(editing ? `${def.title} updated.` : `${def.title} added.`)
    } catch (error) {
      setFailure(error instanceof ApiError ? error.message : 'Could not save. Try again.')
    } finally {
      setBusy(false)
    }
  }

  const wide = def.fields.length > 3
  const form = (
      <form className={page ? 'const-form const-page-form' : 'const-form'} onSubmit={(event) => { event.preventDefault(); void submit() }}>
        {bulk ? [...bulk, 'employee'].map((key) => (
          <label key={key} className="field"><span>{key === 'employee' ? 'Employee' : BULK_LABELS[key]}</span>
            <select className="input" value={scopes[key] ?? ''} onChange={(event) => setScopes({ ...scopes, [key]: event.target.value })}>
              <option value="">--ALL--</option>
              {(key === 'employee' ? app.employees.filter((employee) => employee.accountStatus === 'Active').map((employee) => `${employee.name} (${employee.code})`).sort() : scopeChoices(app.employees, key)).map((choice) => <option key={choice}>{choice}</option>)}
            </select>
          </label>
        )) : null}
        {def.fields.filter((field) => visibleField(field, values) && !field.hidden && !(bulk && field.key === employeeKey)).map((field) => {
          const value = values[field.key]
          const error = errors[field.key]
          const label = <span>{field.label}{field.required ? <b className="req"> *</b> : null}</span>
          const problem = error ? <em className="bad">{error}</em> : null
          if (field.type === 'chain') {
            return (
              <div key={field.key} className="field" style={{ gridColumn: '1 / -1' }}>
                <ApprovalChainEditor value={parseChain(cellText(value))} maxLevels={field.maxLevels} onChange={(chain) => setValue(field, JSON.stringify(chain))} />
                {problem}
              </div>
            )
          }
          if (field.type === 'rows') {
            const lines = parseRows(value)
            const columns = field.rowColumns ?? []
            const write = (next: Record<string, string>[]) => setValue(field, next.map((line) => JSON.stringify(line)))
            return (
              <div key={field.key} className="field rows-field" style={{ gridColumn: '1 / -1' }}>
                <div className="log-section"><span>{field.label}</span></div>
                <table className="wide slim">
                  <thead><tr><th>S#</th>{columns.map((column) => <th key={column.key}>{column.label}</th>)}<th /></tr></thead>
                  <tbody>
                    {lines.map((line, index) => (
                      <tr key={index}>
                        <td>{index + 1}</td>
                        {columns.map((column) => (
                          <td key={column.key}>
                            {column.employees || column.options
                              ? (
                                <select className="input" value={line[column.key] ?? column.defaultValue ?? ''} onChange={(event) => write(lines.map((item, at) => (at === index ? { ...item, [column.key]: event.target.value } : item)))}>
                                  <option value="">Select One</option>{(column.employees ? sources.employees : column.options ?? []).map((option) => <option key={option}>{option}</option>)}
                                </select>
                              )
                              : <input className="input" type={column.type === 'number' ? 'number' : 'text'} value={line[column.key] ?? ''} onChange={(event) => write(lines.map((item, at) => (at === index ? { ...item, [column.key]: event.target.value } : item)))} />}
                          </td>
                        ))}
                        <td><button type="button" className="link-btn" onClick={() => write(lines.filter((_item, at) => at !== index))}>Delete</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <button type="button" className="link-btn" onClick={() => write([...lines, Object.fromEntries(columns.map((column) => [column.key, column.defaultValue ?? '']))])}>&#10010; Add New Line</button>
              </div>
            )
          }
          if (field.type === 'multi') {
            return (
              <div key={field.key} className="field">
                {label}
                <MultiSelect label={field.label} value={Array.isArray(value) ? value : []} options={optionsFor(field, values, sources)} onChange={(next) => setValue(field, next)} />
                {problem}
              </div>
            )
          }
          if (field.type === 'switch') {
            const on = cellText(value) === 'Yes'
            return (
              <div key={field.key} className="field switch-field" style={field.full ? { gridColumn: '1 / -1' } : undefined}>
                <span className="switch-spacer">&nbsp;</span>
                <button type="button" role="switch" aria-checked={on} className={`cfg-switch${on ? ' on' : ''}`} onClick={() => setValue(field, on ? 'No' : 'Yes')}><i aria-hidden="true" /><span>{on ? 'ON' : 'OFF'}</span></button>
                <span className="switch-text">{field.label}</span>
              </div>
            )
          }
          if (field.type === 'select') {
            const options = field.scope ? ['--ALL--', ...scopeChoices(app.employees, field.scope)] : optionsFor(field, values, sources)
            const withCurrent = cellText(value) && !options.includes(cellText(value)) ? [cellText(value), ...options] : options
            return (
              <label key={field.key} className="field" style={field.full ? { gridColumn: '1 / -1' } : undefined}>
                {label}
                <select className="input" value={cellText(value)} onChange={(event) => setValue(field, event.target.value)}>
                  {field.defaultValue === undefined ? <option value="">Select One</option> : null}
                  {withCurrent.map((option) => <option key={option} value={option}>{option}</option>)}
                </select>
                {problem}
              </label>
            )
          }
          if (field.type === 'richtext') {
            return (
              <div key={field.key} className="field" style={{ gridColumn: '1 / -1' }}>
                {label}
                <RichText label={field.label} value={cellText(value)} onChange={(html) => setValue(field, html)} />
              </div>
            )
          }
          if (field.type === 'textarea') {
            return (
              <label key={field.key} className="field" style={{ gridColumn: '1 / -1' }}>
                {label}
                <textarea className="input" rows={5} value={cellText(value)} onChange={(event) => setValue(field, event.target.value)} />
              </label>
            )
          }
          if (field.type === 'lines' && field.stationPercent) {
            const lines = Array.isArray(value) && value.length ? value : ['']
            const stations = scopeChoices(app.employees, 'station')
            const split = (line: string) => { const at = line.lastIndexOf(':'); return at < 0 ? { station: line.trim(), percent: '' } : { station: line.slice(0, at).trim(), percent: line.slice(at + 1).trim() } }
            const join = (station: string, percent: string) => (station || percent ? `${station}: ${percent}` : '')
            const total = lines.reduce((sum, line) => sum + (Number(split(line).percent) || 0), 0)
            return (
              <div key={field.key} className="field" style={{ gridColumn: '1 / -1' }}>
                {label}
                {lines.map((line, index) => {
                  const part = split(line)
                  const stationList = part.station && !stations.includes(part.station) ? [part.station, ...stations] : stations
                  return (
                    <div key={index} className="line-row">
                      <select className="input" aria-label={`Station ${index + 1}`} value={part.station} onChange={(event) => setValue(field, lines.map((item, at) => (at === index ? join(event.target.value, part.percent) : item)))}>
                        <option value="">Select Station</option>{stationList.map((station) => <option key={station}>{station}</option>)}
                      </select>
                      <input className="input" type="number" min={0} max={100} step="0.01" aria-label={`Percentage ${index + 1}`} placeholder="%" value={part.percent} onChange={(event) => setValue(field, lines.map((item, at) => (at === index ? join(part.station, event.target.value) : item)))} />
                      {lines.length > 1 ? <button type="button" className="link-btn" onClick={() => setValue(field, lines.filter((_item, at) => at !== index))}>Delete</button> : null}
                    </div>
                  )
                })}
                <button type="button" className="link-btn" onClick={() => setValue(field, [...lines, ''])}>+ Add New Line</button>
                <em className={total === 100 ? '' : 'bad'} style={{ fontStyle: 'normal' }}>Total {total}% {total === 100 ? '' : '(must be 100%)'}</em>
                {problem}
              </div>
            )
          }
          if (field.type === 'lines') {
            const lines = Array.isArray(value) && value.length ? value : ['']
            return (
              <div key={field.key} className="field" style={{ gridColumn: '1 / -1' }}>
                {label}
                {lines.map((line, index) => (
                  <div key={index} className="line-row">
                    <input className="input" value={line} placeholder={field.placeholder} aria-label={`${field.label} ${index + 1}`} onChange={(event) => setValue(field, lines.map((item, at) => (at === index ? event.target.value : item)))} />
                    {lines.length > 1 ? <button type="button" className="link-btn" onClick={() => setValue(field, lines.filter((_item, at) => at !== index))}>Delete</button> : null}
                  </div>
                ))}
                <button type="button" className="link-btn" onClick={() => setValue(field, [...lines, ''])}>+ Add New Line</button>
              </div>
            )
          }
          return (
            <label key={field.key} className="field">
              {label}
              <span className="input-suffix">
                {field.secret ? (
                  <PasswordInput value={cellText(value)} placeholder={field.placeholder} onChange={(event) => setValue(field, event.target.value)} />
                ) : (
                  <input
                    className="input"
                    type={field.type === 'number' ? 'number' : field.type === 'date' ? 'date' : field.type === 'time' ? 'time' : 'text'}
                    value={cellText(value)}
                    placeholder={field.placeholder}
                    onChange={(event) => setValue(field, event.target.value)}
                  />
                )}
                {field.suffix ? <b>{field.suffix}</b> : null}
              </span>
              {problem}
            </label>
          )
        })}
        {failure ? <p className="bad" style={{ gridColumn: '1 / -1' }}>{failure}</p> : null}
        <div className="filter-actions" style={{ gridColumn: '1 / -1' }}>
          <Button type="submit" disabled={busy}>{editing ? 'Update' : bulk ? 'Submit' : 'Save'}</Button>
        </div>
      </form>
  )
  if (page) {
    return (
      <div className="const-main">
        <div className="log-section"><span>{titleOverride ?? def.modalTitle ?? def.title}</span><button type="button" className="log-filter" onClick={onClose}>&laquo; Back</button></div>
        {form}
      </div>
    )
  }
  return <Modal title={titleOverride ?? def.modalTitle ?? def.title} wide={wide} onClose={onClose}>{form}</Modal>
}

/** The list, add/edit form and CSV upload of one catalog (a Constant or a module settings list). */
export function CatalogTable({ def, extra }: { def: ConstantDef; extra?: ReactNode }) {
  const app = useApp()
  const screen = screenOf(def)
  const [rows, setRows] = useState<Rec[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [size, setSize] = useState(25)
  const [pageIndex, setPageIndex] = useState(1)
  const [filtersOpen, setFiltersOpen] = useState(Boolean(def.filters))
  const [query, setQuery] = useState('')
  const defaults = useMemo(() => Object.fromEntries((def.filters ?? []).filter((filter) => filter.defaultValue).map((filter) => [filter.key, filter.defaultValue as string])), [def])
  const [draft, setDraft] = useState<Record<string, string>>(defaults)
  const [applied, setApplied] = useState<Record<string, string>>(defaults)
  const [detail, setDetail] = useState<Rec | null>(null)
  const [marks, setMarks] = useState<Record<string, boolean>>({})
  const [form, setForm] = useState<{ editing: Rec | null; defaults?: Record<string, string>; title?: string } | null>(null)
  const [upload, setUpload] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const [importing, setImporting] = useState(false)
  const [sources, setSources] = useState<Sources>({ rows: {}, employees: [], departments: [] })

  const reload = useCallback(async () => {
    try {
      const items = await apiAll<Rec>(`/records/${screen}`)
      setRows(items)
      setLoadError('')
    } catch (error) {
      setRows([])
      setLoadError(error instanceof ApiError ? error.message : 'Could not load this list.')
    } finally {
      setLoading(false)
    }
  }, [screen])

  useEffect(() => {
    setLoading(true)
    setPageIndex(1)
    setQuery('')
    setDraft(defaults)
    setApplied(defaults)
    setForm(null)
    setUpload(false)
    void reload()
  }, [reload, defaults])

  // Load the lists that the add/edit form draws its select options from.
  const loadSources = useCallback(async (target: ConstantDef): Promise<Sources> => {
    const needed = [...new Set(target.fields.map((field) => field.from).filter((id): id is string => Boolean(id)))]
    const [loaded, employees, departments] = await Promise.all([
      Promise.all(needed.map(async (id) => {
        const source = anyDef(id)
        const items = source ? await apiAll<Rec>(`/records/${screenOf(source)}`) : []
        return [id, items] as const
      })),
      Promise.resolve(target.fields.some((field) => field.employees) ? app.employees.filter((employee) => employee.accountStatus === 'Active').map((employee) => `${employee.name} (${employee.code})`).sort((a, b) => a.localeCompare(b)) : ([] as string[])),
      target.fields.some((field) => field.departments)
        ? api<{ name: string; is_active: boolean }[]>('/departments').then((list) => list.filter((item) => item.is_active).map((item) => item.name))
        : Promise.resolve([] as string[]),
    ])
    const next: Sources = { rows: Object.fromEntries(loaded), employees, departments }
    setSources(next)
    return next
  }, [app.employees])

  const openForm = async (editing: Rec | null, defaults?: Record<string, string>, title?: string) => {
    try {
      await loadSources(def)
      setForm({ editing, defaults, title })
    } catch (error) {
      app.notify(error instanceof ApiError ? error.message : 'Could not open the form.', 'bad')
    }
  }

  const employeeByCode = useMemo(() => new Map(app.employees.map((employee) => [employee.code, employee])), [app.employees])
  const employeeOf = useCallback((rec: Rec) => employeeByCode.get(employeeCode(valueOf(def, rec, def.employeeField ?? 'employee'))), [def, employeeByCode])
  const filters = def.filters ?? []
  const choicesOf = (filter: ConstFilter): string[] => {
    if (filter.options) return filter.options
    const key = scopeKey(filter)
    if (SCOPE[key]) return [...new Set(app.employees.map((employee) => clean(SCOPE[key](employee))).filter(Boolean))].sort()
    if (key === 'employee') return app.employees.filter((employee) => employee.accountStatus === 'Active').map((employee) => `${employee.name} (${employee.code})`).sort()
    if (filter.kind === 'year') return [...new Set(rows.map((rec) => toIso(valueOf(def, rec, def.dateField ?? 'date')).slice(0, 4)).filter(Boolean))].sort().reverse()
    if (filter.kind === 'month') return MONTH_NAMES
    return [...new Set(rows.map((rec) => valueOf(def, rec, filter.field ?? filter.key)).filter(Boolean))].sort()
  }
  const matched = useMemo(() => {
    const text = query.trim().toLowerCase()
    return rows.filter((rec) => {
      if (text && !rec.cells.map(cellText).join(' ').toLowerCase().includes(text)) return false
      return filters.every((filter) => {
        const wanted = (applied[filter.key] ?? '').trim()
        if (!wanted) return true
        const key = scopeKey(filter)
        const employee = employeeOf(rec)
        const lines = def.fields.flatMap((field, at) => (field.type === 'rows' ? parseRows(rec.cells[at]) : []))
        const crew = employee ? [employee] : lines.map((line) => employeeByCode.get(employeeCode(line.employee ?? ''))).filter((item): item is Employee => Boolean(item))
        if (SCOPE[key]) {
          const own = def.fields.find((field) => field.key === key && field.scope)
          if (own) { const set = valueOf(def, rec, key); return !set || set === '--ALL--' || set === wanted }
          return crew.some((item) => clean(SCOPE[key](item)) === wanted)
        }
        if (key === 'employee') return valueOf(def, rec, def.employeeField ?? 'employee') === wanted || lines.some((line) => line.employee === wanted)
        if (key === 'code') return (employee?.code ?? '').toLowerCase().includes(wanted.toLowerCase())
        if (key === 'inactive') return wanted === 'Yes' ? employee?.accountStatus !== 'Active' : employee?.accountStatus === 'Active'
        if (filter.kind === 'flag') return wanted === 'Mark' ? Boolean(marks[rec.id]) : !marks[rec.id]
        if (filter.kind === 'status') return wanted === 'Active' ? rec.status !== 'Inactive' : rec.status === 'Inactive'
        if (filter.kind === 'from') return toIso(valueOf(def, rec, filter.field ?? 'date')) >= wanted
        if (filter.kind === 'to') return toIso(valueOf(def, rec, filter.field ?? 'date')) <= wanted
        if (filter.kind === 'year') return toIso(valueOf(def, rec, def.dateField ?? 'date')).slice(0, 4) === wanted
        if (filter.kind === 'month') return MONTH_NAMES[Number(toIso(valueOf(def, rec, def.dateField ?? 'date')).slice(5, 7)) - 1] === wanted
        const value = valueOf(def, rec, filter.field ?? filter.key)
        return filter.kind === 'text' ? value.toLowerCase().includes(wanted.toLowerCase()) : value === wanted
      })
    })
  }, [rows, query, applied, filters, employeeOf, def, marks])
  const pages = Math.max(1, Math.ceil(matched.length / size))
  const current = Math.min(pageIndex, pages)
  const visible = matched.slice((current - 1) * size, current * size)

  const setStatus = async (rec: Rec, status: string) => {
    try {
      await api(`/records/${screen}/${rec.id}`, { method: 'PUT', body: { cells: rec.cells, status } })
      await reload()
      app.notify(status === 'Inactive' ? `${def.title} marked inactive.` : `${def.title} activated.`)
    } catch (error) {
      app.notify(error instanceof ApiError ? error.message : 'Could not update the record.', 'bad')
    }
  }

  // Biometric devices: whether each one answers, checked when the list opens, every two minutes while it is open, and on request.
  const [links, setLinks] = useState<Record<number, DeviceLink>>({})
  const [checking, setChecking] = useState(false)
  const notifyRef = useRef(app.notify)
  notifyRef.current = app.notify
  const check = useCallback(async (ids: number[] = []): Promise<Record<number, DeviceLink>> => {
    if (!def.statusPath) return {}
    setChecking(true)
    try {
      const done = await api<{ items: Record<string, DeviceLink> }>(def.statusPath, { method: 'POST', body: { record_ids: ids } })
      const found = Object.fromEntries(Object.entries(done.items).map(([id, link]) => [Number(id), link]))
      setLinks((current) => ({ ...current, ...found }))
      return found
    } catch (error) {
      notifyRef.current(error instanceof ApiError ? error.message : 'Could not check the devices.', 'bad')
      return {}
    } finally {
      setChecking(false)
    }
  }, [def.statusPath])
  useEffect(() => {
    if (!def.statusPath || loading) return
    void check()
    const timer = window.setInterval(() => { if (!document.hidden) void check() }, 120_000)
    return () => window.clearInterval(timer)
  }, [def.statusPath, loading, check])
  const checkOne = async (rec: Rec) => {
    const link = (await check([rec.id]))[rec.id]
    if (link) app.notify(link.connected ? `Connected${link.serial ? ` (serial ${link.serial})` : ''}${link.users != null ? `, ${link.users} user(s) and ${link.records} punch(es) stored` : ''}.` : `Not connected. ${link.message}`, link.connected ? 'ok' : 'bad')
  }
  /** A device was just saved: check it, and when it answers read its punches at once (the background reader would only reach it at its next round). */
  const afterDeviceSaved = async (message: string, editedId?: number) => {
    const items = await apiAll<Rec>(`/records/${screen}`)
    setRows(items)
    const id = editedId ?? Math.max(0, ...items.map((item) => item.id))
    const link = (await check([id]))[id]
    if (!link) { app.notify(message); return }
    if (!link.connected) { app.notify(`${message} The device is not connected: ${link.message}`, 'bad'); return }
    try {
      const done = await api<{ punches_read: number; days_saved: number }>(def.syncPath ?? '', { method: 'POST', body: { record_id: id } })
      app.notify(`${message} The device is connected${link.serial ? ` (serial ${link.serial})` : ''}: ${done.punches_read} punches read, ${done.days_saved} attendance day(s) saved.`)
      await reload()
    } catch (error) {
      app.notify(`${message} The device is connected, but its punches could not be read: ${error instanceof ApiError ? error.message : 'try Sync Now.'}`, 'bad')
    }
  }

  const [syncing, setSyncing] = useState<number | null>(null)
  const sync = async (rec: Rec) => {
    if (!def.syncPath) return
    setSyncing(rec.id)
    try {
      const done = await api<{ punches_read: number; ignored: number; days_saved: number; unknown_code_count: number }>(def.syncPath, { method: 'POST', body: { record_id: rec.id } })
      app.notify(`${done.punches_read} punches read${done.ignored ? ` (${done.ignored} ignored: the device clock is wrong)` : ''}, ${done.days_saved} attendance day(s) saved${done.unknown_code_count ? `, ${done.unknown_code_count} punch code(s) match no employee` : ''}.`)
      await reload()
    } catch (error) {
      app.notify(error instanceof ApiError ? error.message : 'Could not read the device.', 'bad')
    } finally {
      setSyncing(null)
    }
  }

  const setTime = async (rec: Rec) => {
    if (!def.timePath) return
    if (!await app.confirm({ title: 'Set device time', message: "Set the device's date and time to this server's time now?", confirmLabel: 'Set Time' })) return
    try {
      const done = await api<{ time: string }>(def.timePath, { method: 'POST', body: { record_id: rec.id } })
      app.notify(`The device clock is now ${done.time}.`)
    } catch (error) {
      app.notify(error instanceof ApiError ? error.message : 'Could not set the device time.', 'bad')
    }
  }

  const remove = async (rec: Rec) => {
    if (!await app.confirm({ title: `Delete ${def.title}`, message: `Delete this ${def.title}? This cannot be undone.`, confirmLabel: 'Delete' })) return
    try {
      await api(`/records/${screen}/${rec.id}`, { method: 'DELETE' })
      await reload()
      app.notify(`${def.title} deleted.`)
    } catch (error) {
      app.notify(error instanceof ApiError ? error.message : 'Could not delete the record.', 'bad')
    }
  }

  const mapped = typeof def.upload === 'object' ? def.upload : null
  const uploadKey = mapped?.key ?? def.id

  const importFile = async () => {
    if (!file) return app.notify('No file chosen', 'bad')
    setImporting(true)
    try {
      const table = await readTable(file)
      const info = (() => { try { return uploadInfo(uploadKey) } catch { return null } })()
      const names = new Map((info?.columns ?? []).map((column) => [headerKey(column), column]))
      // every column is read under its template name ("Employees Share" = EmployeesShare), whatever spacing or case the file uses
      const header = (table[0] ?? []).map((cell) => names.get(headerKey(cell)) ?? headerKey(cell))
      const columnOf = (field: ConstField) => header.findIndex((cell) => cell === templateHeader(field).toLowerCase() || cell === headerKey(templateHeader(field)) || cell === headerKey(field.label) || cell === headerKey(field.key))
      const mapping = def.fields.map(columnOf)
      if (mapped ? !header.includes('EmployeeCode') : mapping.every((column) => column < 0)) throw new Error(mapped ? 'The header row must include EmployeeCode. Download the sample template.' : 'The header row does not match the template. Download the sample template and use its column names.')
      const lookup = await loadSources(def)
      const nameAt = fieldIndex(def, 'name')
      const known = new Set(nameAt >= 0 ? rows.map((rec) => cellText(rec.cells[nameAt]).trim().toLowerCase()) : [])
      let added = 0
      const skipped: string[] = []
      for (const [line, record] of table.slice(1).entries()) {
        if (!record.some((cell) => cell.trim())) continue
        let cells: string[]
        if (mapped) {
          const row = Object.fromEntries((info?.columns ?? []).map((column) => [column, (record[header.indexOf(column)] ?? '').trim()]))
          const employee = app.employees.find((item) => item.code === row.EmployeeCode)
          if (!employee) { skipped.push(`Row ${line + 2}: employee ${row.EmployeeCode || '(blank)'} not found`); continue }
          const given: Record<string, string> = { employee: `${employee.name} (${employee.code})`, ...mapped.map(row) }
          cells = def.fields.map((field) => (given[field.key] ?? '').trim() || field.defaultValue || '')
        } else {
          cells = def.fields.map((field, index) => (mapping[index] >= 0 ? (record[mapping[index]] ?? '').trim() : field.defaultValue ?? ''))
        }
        const values: Values = Object.fromEntries(def.fields.map((field, index) => [field.key, cells[index]]))
        const missing = def.fields.find((field, index) => field.required && !cells[index])
        const invalid = def.fields.find((field, index) => field.type === 'select' && !field.employees && cells[index] && !optionsFor(field, values, lookup).includes(cells[index]))
        const key = nameAt >= 0 ? String(cells[nameAt]).toLowerCase() : ''
        if (missing) { skipped.push(`Row ${line + 2}: ${missing.label} is required`); continue }
        if (invalid) { skipped.push(`Row ${line + 2}: ${invalid.label} "${cells[fieldIndex(def, invalid.key)]}" is not one of the allowed values`); continue }
        if (key && known.has(key)) { skipped.push(`Row ${line + 2}: ${cells[nameAt]} already exists`); continue }
        await api(`/records/${screen}`, { method: 'POST', body: { cells, status: def.active ? 'Active' : '' } })
        if (key) known.add(key)
        added += 1
      }
      await reload()
      setUpload(false)
      setFile(null)
      app.notify(`${added} added${skipped.length ? `, ${skipped.length} skipped (${skipped[0]})` : ''}.`, added || !skipped.length ? 'ok' : 'bad')
    } catch (error) {
      app.notify(error instanceof Error ? error.message : 'Could not read the file.', 'bad')
    } finally {
      setImporting(false)
    }
  }

  const detailsAt = def.columns.some((column) => column.details)
  if (form && def.page) {
    return <CatalogForm key={form.editing?.id ?? 'new'} def={def} page defaults={form.defaults} titleOverride={form.title} editing={form.editing} existing={rows} sources={sources} onClose={() => setForm(null)} onSaved={(message) => { setForm(null); app.notify(message); void reload() }} />
  }

  const activeInColumns = def.columns.some((column) => column.active)
  const headings = ['', 'S#', ...def.columns.filter((column) => !column.details).map((column) => column.label), ...(def.statusPath ? ['Connection'] : []), ...(def.noStamps ? [] : [def.createdLabel ? 'Created On' : 'Added On', 'Modified On']), ...(def.active && !activeInColumns ? ['Active'] : []), ...(detailsAt ? ['Details'] : []), def.actionLabel ?? 'Actions']

  return (
    <div className="const-main">
      <div className="log-section">
        <span>{def.title}</span>
        <button type="button" className="log-filter" onClick={() => setFiltersOpen((open) => !open)}><span className="log-angles" aria-hidden="true"><i /><i /></span>Filters</button>
      </div>
      {filtersOpen ? (
        <form className={def.filters ? 'filters const-filters' : 'filters'} onSubmit={(event) => { event.preventDefault(); setApplied(draft); setPageIndex(1); setDraft(defaults) }}>
          {filters.length ? filters.map((filter) => (
            <label className="field" key={filter.key}>
              <span>{filter.label}</span>
              {filter.kind === 'from' || filter.kind === 'to'
                ? <input className="input" type="date" value={draft[filter.key] ?? ''} onChange={(event) => setDraft({ ...draft, [filter.key]: event.target.value })} />
                : filter.kind === 'text' || filter.key === 'code'
                ? <input className="input" value={draft[filter.key] ?? ''} placeholder={filter.label} onChange={(event) => setDraft({ ...draft, [filter.key]: cleanInput(filter.key, filter.label, event.target.value) })} />
                : <select className="input" value={draft[filter.key] ?? ''} onChange={(event) => setDraft({ ...draft, [filter.key]: event.target.value })}>
                  <option value="">--ALL--</option>{(filter.kind === 'flag' ? ['Mark', 'UnMark'] : filter.kind === 'status' ? ['Active', 'InActive'] : filter.key === 'inactive' ? ['No', 'Yes'] : choicesOf(filter)).map((choice) => <option key={choice}>{choice}</option>)}
                </select>}
            </label>
          )) : (
            <label className="field">
              <span>Search</span>
              <input className="input" value={query} placeholder="Type something" onChange={(event) => { setQuery(event.target.value); setPageIndex(1) }} />
            </label>
          )}
          <div className="filter-actions">
            {filters.length ? <Button type="submit">Apply</Button> : null}
            <Button variant="ghost" onClick={() => { setQuery(''); setDraft({}); setApplied({}) }}>Clear Filters</Button>
          </div>
        </form>
      ) : null}
      <div className="table-tools">
        <label className="show-rec">
          Show
          <select className="input mini" value={size} onChange={(event) => { setSize(Number(event.target.value)); setPageIndex(1) }}>
            {PAGE_SIZES.map((option) => <option key={option} value={option}>{option}</option>)}
          </select>
          Records
        </label>
        <div className="toolbar-btns">
          {extra}
          {def.statusPath ? <Button variant="ghost" disabled={checking} onClick={() => void check()}>{checking ? 'Checking…' : 'Check Connection'}</Button> : null}
          {def.upload ? <Button variant="ghost" onClick={() => { setFile(null); setUpload(true) }}><Icon name="upload" /> Upload Excel</Button> : null}
          <Button onClick={() => void openForm(null)}>+ {def.add}</Button>
          {(def.addVariants ?? []).map((variant) => <Button key={variant.label} onClick={() => void openForm(null, variant.defaults, variant.title)}>+ {variant.label}</Button>)}
        </div>
      </div>
      <div className="table-wrap">
        <table className="wide slim">
          <thead><tr>{headings.map((heading, index) => <th key={`${heading}-${index}`}>{heading}</th>)}</tr></thead>
          <tbody>
            {visible.map((rec, index) => (
              <tr key={rec.id} className={marks[rec.id] ? 'marked' : undefined}>
                <td><Bookmark on={Boolean(marks[rec.id])} onClick={() => setMarks((currentMarks) => ({ ...currentMarks, [rec.id]: !currentMarks[rec.id] }))} /></td>
                <td>{(current - 1) * size + index + 1}</td>
                {def.columns.filter((column) => !column.details).map((column) => {
                  if (column.detail) {
                    return (
                      <td key={column.label}>
                        {column.detail.map((key) => (
                          <div key={key}><b>{column.detailLabels?.[key] ?? def.fields[fieldIndex(def, key)]?.label} :</b> {shownOf(def, rec, key) || '--'}</div>
                        ))}
                      </td>
                    )
                  }
                  if (column.person) {
                    const employee = employeeOf(rec)
                    return (
                      <td key={column.label}>
                        {employee ? ([['Country', employee.country], ['Province', employee.province], ['City', employee.city], ['Area', employee.area], ['Station', employee.station], ['Department', employee.department], ['Sub Dep', employee.sub], ['Group', employee.group], ['Vendor', employee.vendor]] as [string, string][])
                          .map(([label, value]) => <div key={label}><b>{label} :</b> {clean(value) || '--'}</div>) : '--'}
                      </td>
                    )
                  }
                  if (column.leaderOf) {
                    const leads = parseRows(rec.cells[fieldIndex(def, column.leaderOf)]).filter((line) => line.lead === 'Yes').map((line) => line.employee).filter(Boolean)
                    return <td key={column.label}>{leads.length ? leads.join(', ') : '--'}</td>
                  }
                  const value = column.count ? shownOf(def, rec, column.count) : shownOf(def, rec, column.field ?? 'name')
                  if (column.active) return <td key={column.label}>{rec.status !== 'Inactive' ? <span className="ok"><Icon name="check" /></span> : ''}</td>
                  if (column.tick) return <td key={column.label}>{value === 'Yes' ? <span className="ok"><Icon name="check" /></span> : column.cross ? <span className="bad" aria-label="No">&#10007;</span> : ''}</td>
                  return <td key={column.label}>{value || '--'}</td>
                })}
                {def.statusPath ? (
                  <td>
                    {links[rec.id]
                      ? links[rec.id].connected
                        ? <span className="link-on" title={`${links[rec.id].message} Checked ${links[rec.id].checked_at}`}>&#9679; Connected{links[rec.id].records != null ? <small className="muted"> {links[rec.id].users} users, {links[rec.id].records} punches</small> : null}</span>
                        : <span className="link-off" title={`${links[rec.id].message} Checked ${links[rec.id].checked_at}`}>&#9679; Not connected</span>
                      : <span className="muted">{checking ? 'Checking…' : '--'}</span>}
                  </td>
                ) : null}
                {def.noStamps ? null : <td><Stamp at={rec.created_at} by={rec.created_by} /></td>}
                {def.noStamps ? null : <td>{rec.modified_by ? <Stamp at={rec.updated_at} by={rec.modified_by} /> : '--'}</td>}
                {def.active && !activeInColumns ? <td>{rec.status !== 'Inactive' ? <span className="ok"><Icon name="check" /></span> : ''}</td> : null}
                {detailsAt ? <td><button type="button" className="icon-hit" aria-label="Details" onClick={() => setDetail(rec)}><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M7 3h7l5 5v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z" /><path d="M14 3v6h6" /></svg></button></td> : null}
                <td>
                  <RecordMenu token={`catalog:${def.id}:${rec.id}`}>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); void openForm(rec) }}>Edit</MenuButton>
                    {def.statusPath ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); void checkOne(rec) }}>Check Connection</MenuButton> : null}
                    {def.timePath ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); void setTime(rec) }}>Set Time</MenuButton> : null}
                    {def.syncPath ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); void sync(rec) }}>{syncing === rec.id ? 'Reading…' : 'Sync Now'}</MenuButton> : null}
                    {def.active ? (
                      rec.status === 'Inactive'
                        ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); void setStatus(rec, 'Active') }}>Active</MenuButton>
                        : <MenuButton onClick={() => { app.patch({ rowMenu: null }); void setStatus(rec, 'Inactive') }}>InActive</MenuButton>
                    ) : null}
                    {def.noDelete ? null : <MenuButton onClick={() => { app.patch({ rowMenu: null }); void remove(rec) }}>Delete</MenuButton>}
                  </RecordMenu>
                </td>
              </tr>
            ))}
            {visible.length ? null : (
              <tr><td colSpan={headings.length} className="empty">{loading ? <Loading /> : loadError || 'No Record Found'}</td></tr>
            )}
          </tbody>
        </table>
      </div>
      {matched.length ? (
        <div className="log-pager">
          <span>Records {(current - 1) * size + 1} - {Math.min(current * size, matched.length)} of {matched.length}</span>
          <div>
            {Array.from({ length: pages }, (_, index) => (
              <button key={index + 1} type="button" className={current === index + 1 ? 'on' : ''} onClick={() => setPageIndex(index + 1)}>{index + 1}</button>
            ))}
            <button type="button" disabled={current === pages} onClick={() => setPageIndex(current + 1)}>Next</button>
            <button type="button" disabled={current === pages} onClick={() => setPageIndex(pages)}>Last</button>
          </div>
        </div>
      ) : null}
      {detail ? (
        <Modal title={def.title} wide onClose={() => setDetail(null)}>
          <KeyValue rows={def.fields.filter((field) => field.type !== 'rows').map((field) => [field.label, shownOf(def, detail, field.key) || '--'] as [string, string])} />
          {def.fields.filter((field) => field.type === 'rows').map((field) => (
            <div key={field.key}>
              <h4>{field.label}</h4>
              {parseRows(detail.cells[fieldIndex(def, field.key)]).length
                ? <ul className="kv">{parseRows(detail.cells[fieldIndex(def, field.key)]).map((line, index) => <li key={index}>{(field.rowColumns ?? []).map((column) => `${column.label}: ${line[column.key] || '--'}`).join(' · ')}</li>)}</ul>
                : <p className="muted">None.</p>}
            </div>
          ))}
        </Modal>
      ) : null}
      {form ? (
        <CatalogForm
          key={form.editing?.id ?? 'new'}
          def={def}
          defaults={form.defaults}
          titleOverride={form.title}
          editing={form.editing}
          existing={rows}
          sources={sources}
          onClose={() => setForm(null)}
          onSaved={(message) => { const editedId = form.editing?.id; setForm(null); if (def.statusPath) { void afterDeviceSaved(message, editedId); return } app.notify(message); void reload() }}
        />
      ) : null}
      {upload ? (
        <Modal title={`Upload ${def.title} Excel`} onClose={() => setUpload(false)}>
          <label className="field">
            <span>Choose File</span>
            <input className="input" type="file" accept={UPLOAD_ACCEPT} onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
            <em>{file?.name ?? 'No file chosen'}</em>
          </label>
          <div className="filter-actions">
            <Button variant="ghost" onClick={() => void downloadTemplate(uploadKey, uploadInfo(uploadKey).file).catch((failure) => app.notify(failure instanceof Error ? failure.message : 'Could not download the template.', 'bad'))}>Download Sample Template</Button>
            <Button disabled={importing} onClick={() => void importFile()}>{importing ? 'Saving…' : 'Save'}</Button>
          </div>
        </Modal>
      ) : null}
    </div>
  )
}
