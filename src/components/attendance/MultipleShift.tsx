import { useCallback, useEffect, useMemo, useState } from 'react'
import { type Spec } from '../../data/requests'
import { ApiError, apiAll } from '../../lib/api'
import { listDays, query, type DayRow } from '../../lib/attendance'
import { clock12, displayDate, todayIso } from '../../lib/dates'
import { snapshot, submitRequest } from '../../lib/requests'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { FilterToggle, SelectedCount } from '../ui/Feedback'
import { Icon } from '../ui/Icon'
import { Loading } from '../ui/Loading'
import { Panel } from '../ui/Panel'
import { GridUpload, OrgFilters, orgQuery, Pager, DetailsCell, EmployeeCell, failureText, type Extra, type Values } from './Shared'
import { toIso } from '../../lib/dates'

const EXTRAS: Extra[] = [
  { key: 'code', label: 'Employee Code', type: 'text', placeholder: 'Employee Code' },
  { key: 'search', label: 'Employee Name', type: 'text', placeholder: 'Employee Name' },
  { key: 'from', label: 'From Date', type: 'date', initial: todayIso() },
  { key: 'to', label: 'To Date', type: 'date', initial: todayIso() },
  { key: 'irregular', label: 'Only Irregular Shifts', type: 'check' },
]

type Draft = { shift: string; reason: string; remarks: string }
const keyOf = (row: Pick<DayRow, 'employee_id' | 'day'>) => `${row.employee_id}|${row.day}`
/** Late, early or an unclear day: the shift worked is not the shift planned. */
const irregular = (row: DayRow) => row.flags.length > 0 || /Missing|Short|Break/.test(row.status)

/** Shift Request > Add Multiple Shift Request: look up employees and days, then ask for a different shift for many of them at once. */
export function MultipleShift({ spec, onBack }: { spec: Spec; onBack: (reload?: boolean) => void }) {
  const app = useApp()
  const [open, setOpen] = useState(true)
  const [filters, setFilters] = useState<Values | null>(null)
  const [rows, setRows] = useState<DayRow[]>([])
  const [loading, setLoading] = useState(false)
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(30)
  const [shifts, setShifts] = useState<string[]>([])
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  const [checked, setChecked] = useState<Record<string, boolean>>({})
  const [busy, setBusy] = useState(false)
  const [uploading, setUploading] = useState(false)
  const extras = useMemo(() => EXTRAS, [])

  useEffect(() => { apiAll<{ cells: string[] }>('/records/catalog-shift').then((items) => setShifts(items.map((item) => String(item.cells[0])).filter(Boolean))).catch(() => setShifts([])) }, [])

  const load = useCallback(async (values: Values) => {
    setLoading(true)
    try {
      const params = `${orgQuery(values)}&${query({ code: values.code, name: values.search, from_date: values.from, to_date: values.to, page: 1, size: 200 })}`
      const result = await listDays(params)
      setRows(values.irregular === 'true' ? result.items.filter(irregular) : result.items)
    } catch (failure) {
      setRows([])
      app.notify(failureText(failure, 'Could not load the shifts.'), 'bad')
    } finally {
      setLoading(false)
    }
  }, [app.notify])
  const apply = (values: Values) => { setFilters(values); setPage(1); setChecked({}); void load(values) }

  const visible = rows.slice((page - 1) * size, page * size)
  const draftOf = (row: DayRow): Draft => drafts[keyOf(row)] ?? { shift: '', reason: '', remarks: '' }
  const change = (row: DayRow, patch: Partial<Draft>) => {
    const key = keyOf(row)
    setDrafts((current) => ({ ...current, [key]: { ...draftOf(row), ...patch } }))
    if (patch.shift) setChecked((current) => ({ ...current, [key]: true }))
  }
  const chosen = rows.filter((row) => checked[keyOf(row)])

  const submit = async () => {
    const missing = chosen.find((row) => !draftOf(row).shift || !draftOf(row).reason.trim())
    if (!chosen.length) { app.notify('Tick the employees to ask a shift for.', 'warn'); return }
    if (missing) { app.notify(`${missing.name} (${missing.day}): choose the Desired Shift and give a Reason.`, 'bad'); return }
    setBusy(true)
    let done = 0
    try {
      for (const row of chosen) {
        const employee = app.employees.find((item) => item.id === String(row.employee_id))
        const draft = draftOf(row)
        await submitRequest(spec.screen, {
          employeeId: String(row.employee_id), employee: row.name, code: row.code, snap: employee ? snapshot(employee) : undefined,
          values: { ShiftDate: row.day, CurrentShift: row.shift, DesiredShift: draft.shift, Reason: draft.reason.trim(), Remarks: draft.remarks.trim() },
        })
        done += 1
      }
      app.notify(`${done} shift request(s) submitted.`)
      onBack(true)
    } catch (failure) {
      app.notify(`${done} submitted. ${failure instanceof ApiError ? failure.message : 'Could not submit the rest.'}`, 'bad')
    } finally {
      setBusy(false)
    }
  }

  const uploadFile = async (table: string[][]) => {
    const header = (table[0] ?? []).map((cell) => cell.replace(/\s+/g, '').toLowerCase())
    const at = (name: string) => header.indexOf(name)
    if (at('employeecode') < 0 || at('desiredshift') < 0) throw new Error('The header row must include EmployeeCode, ShiftDate and DesiredShift. Download the sample template.')
    let added = 0
    const skipped: string[] = []
    for (const [line, cells] of table.slice(1).entries()) {
      if (!cells.some((cell) => cell.trim())) continue
      const employee = app.employees.find((item) => item.code === (cells[at('employeecode')] ?? '').trim())
      if (!employee) { skipped.push(`Row ${line + 2}: employee not found`); continue }
      try {
        await submitRequest(spec.screen, { employeeId: employee.id, employee: employee.name, code: employee.code, snap: snapshot(employee),
          values: { ShiftDate: toIso(cells[at('shiftdate')]), CurrentShift: cells[at('currentshift')] ?? '', DesiredShift: cells[at('desiredshift')], Reason: cells[at('reason')] ?? '', Remarks: cells[at('remarks')] ?? '' } })
        added += 1
      } catch (failure) { skipped.push(`Row ${line + 2}: ${failure instanceof ApiError ? failure.message : 'not saved'}`) }
    }
    if (added) onBack(true)
    return `${added} request(s) added${skipped.length ? `, ${skipped.length} skipped (${skipped[0]})` : ''}.`
  }

  const all = visible.length > 0 && visible.every((row) => checked[keyOf(row)])
  return (
    <Panel title="Multiple Shift Request" extra={<><FilterToggle onClick={() => setOpen(!open)} /> <button type="button" className="link-btn" onClick={() => onBack()}>&laquo; Back</button></>}>
      {open ? <OrgFilters extras={extras} onApply={apply} /> : null}
      <div className="table-tools">
        <label className="show-rec">Show
          <select className="input mini" value={size} onChange={(event) => { setSize(Number(event.target.value)); setPage(1) }}>{[30, 50, 100, 200].map((option) => <option key={option}>{option}</option>)}</select>Records
        </label>
        <SelectedCount count={chosen.length} />
        <div className="toolbar-btns">
          <Button variant="ghost" onClick={() => setUploading(true)}><Icon name="upload" /> Upload Excel</Button>
          <Button disabled={busy || !chosen.length} onClick={() => void submit()}>{busy ? 'Submitting…' : `Submit${chosen.length ? ` (${chosen.length})` : ''}`}</Button>
        </div>
      </div>
      <div className="table-wrap">
        <table className="wide">
          <thead>
            <tr>
              <th><input type="checkbox" aria-label="Select all" checked={all} onChange={(event) => setChecked((current) => ({ ...current, ...Object.fromEntries(visible.map((row) => [keyOf(row), event.target.checked])) }))} /></th>
              <th>S#</th><th>Employee</th><th>Employee Details</th><th>Current Shift</th><th>Shift Time</th><th>Actual Time</th><th>Desired Shift</th><th>Reason</th><th>Remarks</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((row, index) => {
              const draft = draftOf(row)
              const key = keyOf(row)
              return (
                <tr key={key}>
                  <td><input type="checkbox" aria-label="Select row" checked={Boolean(checked[key])} onChange={(event) => setChecked({ ...checked, [key]: event.target.checked })} /></td>
                  <td>{(page - 1) * size + index + 1}</td>
                  <td><EmployeeCell code={row.code} name={row.name} /><div className="muted">{displayDate(row.day)}</div></td>
                  <td><DetailsCell details={row.details} /></td>
                  <td>{row.shift || '--'}</td>
                  <td>{clock12(row.schedule_in)} - {clock12(row.schedule_out)}</td>
                  <td>{clock12(row.time_in)} - {clock12(row.time_out)}</td>
                  <td><select className="input" aria-label="Desired shift" value={draft.shift} onChange={(event) => change(row, { shift: event.target.value })}><option value="">Select One</option>{shifts.map((name) => <option key={name}>{name}</option>)}</select></td>
                  <td><input className="input" aria-label="Reason" value={draft.reason} placeholder="Reason" onChange={(event) => change(row, { reason: event.target.value })} /></td>
                  <td><input className="input" aria-label="Remarks" value={draft.remarks} placeholder="Remarks" onChange={(event) => change(row, { remarks: event.target.value })} /></td>
                </tr>
              )
            })}
            {visible.length ? null : <tr><td colSpan={10} className="empty">{loading ? <Loading /> : filters ? 'No Record Found' : 'Select Criteria and Press Apply Button.'}</td></tr>}
          </tbody>
        </table>
      </div>
      <Pager page={page} size={size} total={rows.length} onPage={setPage} />
      {uploading ? <GridUpload title="Upload Shift Request Excel" templateKey="multiple-shift" templateFile="MultipleShiftRequestTemplate" onSave={uploadFile} onClose={() => setUploading(false)} /> : null}
    </Panel>
  )
}
