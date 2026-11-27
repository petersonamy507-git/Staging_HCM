import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { locationCatalog } from '../../data/orgCatalogs'
import { ApiError, api, apiAll } from '../../lib/api'
import { readTable } from '../../lib/uploads'
import { useApp } from '../../state/AppProvider'
import type { Employee } from '../../types'
import { CatalogTable } from '../lists/CatalogTable'
import { Button, ButtonLink } from '../ui/Button'
import { Loading } from '../ui/Loading'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'
import { SelectedCount } from '../ui/Feedback'

const SCREEN = 'org-employee-geo'
const SIZES = [10, 25, 30, 50, 100]
const SCOPES: [string, string, (employee: Employee) => string][] = [
  ['country', 'Country', (e) => e.country], ['province', 'Province', (e) => e.province], ['city', 'City', (e) => e.city], ['area', 'Area', (e) => e.area],
  ['vendor', 'Vendor', (e) => e.vendor], ['station', 'Station', (e) => e.station], ['department', 'Department', (e) => e.department], ['sub', 'Sub Department', (e) => e.sub], ['group', 'Employee Group', (e) => e.group],
]
const clean = (value: string) => (value && value !== '--' ? value : '')

type Setting = { login: boolean; attendance: boolean; ip: string; mobile: string }
type Saved = { id: number; code: string; setting: Setting }
type Filters = { scope: Record<string, string>; employee: string; code: string; ip: string; mapped: string; flag: string }
const blankFilters = (): Filters => ({ scope: {}, employee: '', code: '', ip: '', mapped: 'ALL', flag: '' })
const empty: Setting = { login: false, attendance: false, ip: '', mobile: '' }
const mappedOf = (setting: Setting) => Boolean(setting.ip || setting.mobile || setting.login || setting.attendance)

/** Organization > Geo-Location Restriction: for every employee, whether login and attendance are held to an IP address or a mobile, and where. */
export function GeoLocationPage() {
  const app = useApp()
  const [saved, setSaved] = useState<Record<string, Saved> | null>(null)
  const [edits, setEdits] = useState<Record<string, Setting>>({})
  const [checked, setChecked] = useState<Record<string, boolean>>({})
  const [marks, setMarks] = useState<Record<string, boolean>>({})
  const [draft, setDraft] = useState<Filters>(blankFilters)
  const [filters, setFilters] = useState<Filters>(blankFilters)
  const [size, setSize] = useState(30)
  const [page, setPage] = useState(1)
  const [places, setPlaces] = useState(false)
  const [busy, setBusy] = useState(false)
  const file = useRef<HTMLInputElement>(null)

  const load = useCallback(() => apiAll<{ id: number; cells: string[] }>(`/records/${SCREEN}`).then((rows) => {
    setSaved(Object.fromEntries(rows.map((row) => [String(row.cells[0]), { id: row.id, code: String(row.cells[0]), setting: { login: row.cells[1] === 'Yes', attendance: row.cells[2] === 'Yes', ip: row.cells[3] ?? '', mobile: row.cells[4] ?? '' } }])))
  }).catch(() => setSaved({})), [])
  useEffect(() => { void load() }, [load])
  useEffect(() => { setPage(1) }, [filters, size])

  const active = useMemo(() => app.employees.filter((employee) => employee.accountStatus === 'Active'), [app.employees])
  const settingOf = (employee: Employee): Setting => edits[employee.code] ?? saved?.[employee.code]?.setting ?? empty
  const choices = (index: number) => [...new Set(active.map((employee) => clean(SCOPES[index][2](employee))).filter(Boolean))].sort()
  const labelOf = (employee: Employee) => `${employee.name} (${employee.code})`

  const shown = useMemo(() => active.filter((employee) => {
    if (!SCOPES.every(([key, , get]) => !filters.scope[key] || clean(get(employee)) === filters.scope[key])) return false
    if (filters.employee && labelOf(employee) !== filters.employee) return false
    if (filters.code && !employee.code.toLowerCase().includes(filters.code.trim().toLowerCase())) return false
    const setting = edits[employee.code] ?? saved?.[employee.code]?.setting ?? empty
    if (filters.ip && !setting.ip.toLowerCase().includes(filters.ip.trim().toLowerCase())) return false
    if (filters.mapped === 'Mapped' && !mappedOf(setting)) return false
    if (filters.mapped === 'Not Mapped' && mappedOf(setting)) return false
    if (filters.flag === 'Mark' && !marks[employee.code]) return false
    if (filters.flag === 'UnMark' && marks[employee.code]) return false
    return true
  }), [active, filters, edits, saved, marks])
  const pages = Math.max(1, Math.ceil(shown.length / size))
  const rows = shown.slice((page - 1) * size, page * size)
  const changed = Object.keys(edits)
  const picked = shown.filter((employee) => checked[employee.code])

  const change = (employee: Employee, patch: Partial<Setting>) => setEdits((current) => ({ ...current, [employee.code]: { ...settingOf(employee), ...patch } }))

  const save = async () => {
    if (!changed.length || !saved) return
    setBusy(true)
    try {
      const fresh: { cells: string[]; status: string }[] = []
      for (const code of changed) {
        const setting = edits[code]
        const cells = [code, setting.login ? 'Yes' : 'No', setting.attendance ? 'Yes' : 'No', setting.ip.trim(), setting.mobile.trim()]
        const existing = saved[code]
        if (existing) await api(`/records/${SCREEN}/${existing.id}`, { method: 'PUT', body: { cells, status: 'Active' } })
        else fresh.push({ cells, status: 'Active' })
      }
      if (fresh.length) await api(`/records/${SCREEN}/bulk`, { method: 'POST', body: { items: fresh } })
      app.notify(`Geo-location saved for ${changed.length} employee${changed.length === 1 ? '' : 's'}.`)
      setEdits({})
      await load()
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not save.', 'bad')
    } finally {
      setBusy(false)
    }
  }

  const applySame = () => {
    const [source, ...others] = picked
    if (!source || !others.length) { app.notify('Tick the employee to copy from and the employees to copy to.', 'bad'); return }
    const setting = settingOf(source)
    setEdits((current) => ({ ...current, ...Object.fromEntries(others.map((employee) => [employee.code, { ...setting }])) }))
    app.notify(`${source.name}'s settings applied to ${others.length} employee${others.length === 1 ? '' : 's'}. Press Save Geo-Location to keep them.`)
  }

  const exportRows = () => app.download('ip-restriction.csv', [['EmployeeCode', 'EmployeeName', 'ForLogin', 'ForAttendance', 'IPAddress', 'MobileId'],
    ...shown.map((employee) => { const setting = settingOf(employee); return [employee.code, employee.name, setting.login ? 'Yes' : 'No', setting.attendance ? 'Yes' : 'No', setting.ip, setting.mobile] })])

  const upload = async (chosen: File | undefined) => {
    if (!chosen) return
    try {
      const table = await readTable(chosen)
      const header = (table[0] ?? []).map((cell) => cell.replace(/\s+/g, '').toLowerCase())
      const at = (name: string) => header.indexOf(name)
      if (at('employeecode') < 0) throw new Error('The header row must include EmployeeCode (use Export IP Restriction Excel as the sample).')
      const byCode = new Map(active.map((employee) => [employee.code, employee]))
      const next: Record<string, Setting> = {}
      let skipped = 0
      for (const line of table.slice(1)) {
        const employee = byCode.get((line[at('employeecode')] ?? '').trim())
        if (!employee) { skipped += 1; continue }
        const yes = (name: string) => /^(yes|y|true|1|on)$/i.test((line[at(name)] ?? '').trim())
        next[employee.code] = { login: yes('forlogin'), attendance: yes('forattendance'), ip: (line[at('ipaddress')] ?? '').trim(), mobile: (line[at('mobileid')] ?? '').trim() }
      }
      setEdits((current) => ({ ...current, ...next }))
      app.notify(`${Object.keys(next).length} employees read from the file${skipped ? `, ${skipped} skipped (employee not found)` : ''}. Press Save Geo-Location to keep them.`, Object.keys(next).length ? 'ok' : 'bad')
    } catch (failure) {
      app.notify(failure instanceof Error ? failure.message : 'Could not read the file.', 'bad')
    }
  }

  return (
    <Panel title="Geo-Location Restriction">
      <section className="geo-filters">
        <form className="filters const-filters" onSubmit={(event) => { event.preventDefault(); setFilters(draft) }}>
          {SCOPES.map(([key, label], index) => (
            <label className="field" key={key}><span>{label}</span>
              <select className="input" value={draft.scope[key] ?? ''} onChange={(event) => setDraft({ ...draft, scope: { ...draft.scope, [key]: event.target.value } })}><option value="">--ALL--</option>{choices(index).map((choice) => <option key={choice}>{choice}</option>)}</select>
            </label>
          ))}
          <label className="field"><span>Employee</span>
            <select className="input" value={draft.employee} onChange={(event) => setDraft({ ...draft, employee: event.target.value })}><option value="">--ALL--</option>{active.map(labelOf).sort().map((label) => <option key={label}>{label}</option>)}</select>
          </label>
          <label className="field"><span>Employee Code</span><input className="input" value={draft.code} placeholder="Employee Code" onChange={(event) => setDraft({ ...draft, code: event.target.value })} /></label>
          <label className="field"><span>IP Address</span><input className="input" value={draft.ip} placeholder="IP Address" onChange={(event) => setDraft({ ...draft, ip: event.target.value })} /></label>
          <label className="field"><span>IP Address Mapped</span>
            <select className="input" value={draft.mapped} onChange={(event) => setDraft({ ...draft, mapped: event.target.value })}><option>ALL</option><option>Mapped</option><option>Not Mapped</option></select>
          </label>
          <label className="field"><span>Flag</span>
            <select className="input" value={draft.flag} onChange={(event) => setDraft({ ...draft, flag: event.target.value })}><option value="">--ALL--</option><option>Mark</option><option>UnMark</option></select>
          </label>
          <div className="filter-actions"><Button type="submit">Apply</Button><Button variant="ghost" onClick={() => { setDraft(blankFilters()); setFilters(blankFilters()) }}>Clear Filters</Button></div>
        </form>
      </section>
      <div className="table-tools">
        <label className="page-size">Show <select className="input mini" value={size} onChange={(event) => setSize(Number(event.target.value))}>{SIZES.map((item) => <option key={item}>{item}</option>)}</select> Records</label>
        <SelectedCount count={picked.length} />
        <div className="toolbar-btns">
          <Button onClick={exportRows}>Export IP Restriction Excel</Button>
          <Button onClick={() => file.current?.click()}>Upload Excel</Button>
          <ButtonLink to="/reports/employeelocation">View Employee Location Report</ButtonLink>
          <Button variant="ghost" onClick={applySame}>Apply Same Geo-Location</Button>
          <Button variant="ghost" disabled={!changed.length || busy} onClick={() => void save()}>{busy ? 'Saving…' : 'Save Geo-Location'}</Button>
          <input ref={file} type="file" hidden accept=".csv,.xlsx,.xls" onChange={(event) => { void upload(event.target.files?.[0]); event.target.value = '' }} />
        </div>
      </div>
      <div className="table-wrap">
        <table className="wide slim geo-table">
          <thead><tr><th><input type="checkbox" aria-label="Select all shown" checked={rows.length > 0 && rows.every((employee) => checked[employee.code])} onChange={(event) => setChecked((current) => ({ ...current, ...Object.fromEntries(rows.map((employee) => [employee.code, event.target.checked])) }))} /></th><th>S#</th><th>Employee</th><th>Employee Details</th><th>IP Address</th><th>Mobile Id For Attendance</th><th>Location</th></tr></thead>
          <tbody>
            {rows.map((employee, index) => {
              const setting = settingOf(employee)
              const on = setting.login || setting.attendance
              return (
                <tr key={employee.code} className={changed.includes(employee.code) ? 'marked' : undefined}>
                  <td><input type="checkbox" aria-label={`Select ${employee.name}`} checked={Boolean(checked[employee.code])} onChange={(event) => setChecked({ ...checked, [employee.code]: event.target.checked })} /></td>
                  <td>{(page - 1) * size + index + 1}</td>
                  <td>
                    <div><b>Code:</b>{employee.code}</div><div><b>Name:</b> <button type="button" className="log-name" onClick={() => setMarks({ ...marks, [employee.code]: !marks[employee.code] })} title="Mark / unmark">{employee.name}</button></div>
                    <div><b>User Name:</b></div><div>{employee.username || '--'}</div>
                  </td>
                  <td>
                    {([['Country', employee.country], ['Province', employee.province], ['City', employee.city], ['Area', employee.area], ['Station', employee.station], ['Department', employee.department], ['Sub Dep', employee.sub], ['Group', employee.group], ['Vendor', employee.vendor]] as [string, string][])
                      .map(([label, value]) => <div key={label}><b>{label} :</b> {clean(value) || '--'}</div>)}
                  </td>
                  <td>
                    <div className="geo-toggles">
                      <label className="switch-label"><input type="checkbox" role="switch" checked={setting.login} onChange={(event) => change(employee, { login: event.target.checked })} /><span className="geo-pill">{setting.login ? 'ON' : 'OFF'}</span> For Login</label>
                      <label className="switch-label"><input type="checkbox" role="switch" checked={setting.attendance} onChange={(event) => change(employee, { attendance: event.target.checked })} /><span className="geo-pill">{setting.attendance ? 'ON' : 'OFF'}</span> For Attendance</label>
                    </div>
                    <input className="input" disabled={!on} value={setting.ip} placeholder="IP Address" aria-label={`IP address of ${employee.name}`} onChange={(event) => change(employee, { ip: event.target.value })} />
                  </td>
                  <td><input className="input" disabled={!setting.attendance} value={setting.mobile} placeholder="Mobile Id" aria-label={`Mobile id of ${employee.name}`} onChange={(event) => change(employee, { mobile: event.target.value })} /></td>
                  <td><Button variant="ghost" onClick={() => setPlaces(true)}>Location Details</Button></td>
                </tr>
              )
            })}
            {saved === null ? <tr><td colSpan={7} className="empty"><Loading /></td></tr> : rows.length ? null : <tr><td colSpan={7} className="empty">No Record Found</td></tr>}
          </tbody>
        </table>
      </div>
      <div className="log-pager">
        <span>Records {shown.length ? (page - 1) * size + 1 : 0} - {Math.min(page * size, shown.length)} of {shown.length}</span>
        <div>
          <button type="button" disabled={page === 1} onClick={() => setPage(1)}>First</button>
          <button type="button" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
          <button type="button" className="on">{page}</button>
          <button type="button" disabled={page === pages} onClick={() => setPage(page + 1)}>Next</button>
          <button type="button" disabled={page === pages} onClick={() => setPage(pages)}>Last</button>
        </div>
      </div>
      {places ? <Modal title="Location Details" wide onClose={() => setPlaces(false)}><CatalogTable def={locationCatalog} /></Modal> : null}
    </Panel>
  )
}
