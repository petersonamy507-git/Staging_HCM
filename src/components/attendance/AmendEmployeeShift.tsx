import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../../lib/api'
import { columnDate, dateList, headerDay, listShiftDays, query, weekdayOf, type ShiftRow } from '../../lib/attendance'
import { clock12, displayDate } from '../../lib/dates'
import { recordNames } from '../../lib/options'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { FilterToggle, KeyValue, SelectedCount } from '../ui/Feedback'
import { Icon } from '../ui/Icon'
import { Panel } from '../ui/Panel'
import { DetailsCell, EmployeeCell, failureText, GridUpload, OrgFilters, orgQuery, Pager, RepostModal, type Extra, type Values } from './Shared'
import { Loading } from '../ui/Loading'

const EXTRAS: Extra[] = [
  { key: 'code', label: 'Employee Code', type: 'text', placeholder: 'Employee Code' },
  { key: 'duration', label: 'Duration', type: 'duration', initial: 'Today' },
  { key: 'from', label: 'From Date', type: 'date' },
  { key: 'to', label: 'To Date', type: 'date' },
]

const keyOf = (row: Pick<ShiftRow, 'employee_id' | 'day'>) => `${row.employee_id}|${row.day}`
/** null resets the day to its schedule. */
type Change = string | null

/** Amend Employee Shift: change the shift of single days (or reset them to the schedule), then Save Shift. */
export function AmendEmployeeShift() {
  const app = useApp()
  const [open, setOpen] = useState(true)
  const [filters, setFilters] = useState<Values | null>(null)
  const [rows, setRows] = useState<ShiftRow[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(30)
  const [loading, setLoading] = useState(false)
  const [changes, setChanges] = useState<Record<string, Change>>({})
  const [checked, setChecked] = useState<Record<string, boolean>>({})
  const [copied, setCopied] = useState<string | null>(null)
  const [shifts, setShifts] = useState<string[]>([])
  const [modal, setModal] = useState<'repost' | 'upload' | null>(null)
  const [saving, setSaving] = useState(false)
  useEffect(() => { recordNames('catalog-shift').then(setShifts).catch(() => setShifts([])) }, [])

  const load = useCallback(async (values: Values, at: number, perPage: number) => {
    setLoading(true)
    try {
      const result = await listShiftDays(`${orgQuery(values)}&${query({ code: values.code, from_date: values.from, to_date: values.to, page: at, size: perPage })}`)
      setRows(result.items)
      setTotal(result.total)
    } catch (failure) {
      app.notify(failureText(failure, 'Could not load shifts.'), 'bad')
    } finally {
      setLoading(false)
    }
  }, [app.notify])

  const apply = (values: Values) => { setFilters(values); setPage(1); setChanges({}); setChecked({}); void load(values, 1, size) }
  const current = (row: ShiftRow) => { const key = keyOf(row); return key in changes ? changes[key] ?? row.schedule_shift : row.shift }
  const setShift = (row: ShiftRow, shift: Change) => { const key = keyOf(row); setChanges((all) => ({ ...all, [key]: shift })); setChecked((all) => ({ ...all, [key]: true })) }
  const selected = rows.filter((row) => checked[keyOf(row)])

  const save = async () => {
    const list = rows.filter((row) => keyOf(row) in changes)
    if (!list.length) { app.notify('Change at least one shift.', 'warn'); return }
    setSaving(true)
    try {
      await api('/attendance/shifts', { method: 'PUT', body: { rows: list.map((row) => ({ employee_id: row.employee_id, day: row.day, shift: changes[keyOf(row)] })) } })
      app.notify(`${list.length} shift(s) saved.`)
      setChanges({})
      setChecked({})
      if (filters) await load(filters, page, size)
    } catch (failure) {
      app.notify(failureText(failure, 'Could not save shifts.'), 'bad')
    } finally {
      setSaving(false)
    }
  }

  const upload = async (table: string[][], range: { from: string; to: string }) => {
    const header = table[0] ?? []
    const codeAt = header.findIndex((cell) => cell.replace(/\s+/g, '').toLowerCase() === 'employeecode')
    if (codeAt < 0) throw new Error('The header row must include EmployeeCode.')
    const wanted = new Set(dateList(range.from, range.to))
    const dayAt = header.map((cell, at) => [headerDay(cell), at] as const).filter(([iso]) => wanted.has(iso))
    if (!dayAt.length) throw new Error('No column of the file matches a date in the range. Download the sample template for the same dates.')
    const body = { from_date: range.from, to_date: range.to, rows: table.slice(1).map((line) => ({ code: line[codeAt] ?? '', days: Object.fromEntries(dayAt.map(([iso, at]) => [iso, line[at] ?? ''])) })) }
    const result = await api<{ saved: number; skipped: string[] }>('/attendance/shift-upload', { method: 'POST', body })
    if (filters) await load(filters, page, size)
    return `${result.saved} shift(s) saved${result.skipped.length ? `, ${result.skipped.length} skipped (${result.skipped[0]})` : ''}.`
  }

  const extras = useMemo(() => EXTRAS, [])
  const allChecked = rows.length > 0 && rows.every((row) => checked[keyOf(row)])
  return (
    <Panel title="Amend Employee Shift" extra={<FilterToggle onClick={() => setOpen(!open)} />}>
      {open ? <OrgFilters extras={extras} onApply={apply} /> : null}
      <div className="table-tools">
        <label className="show-rec">Show
          <select className="input mini" value={size} onChange={(event) => { const next = Number(event.target.value); setSize(next); setPage(1); if (filters) void load(filters, 1, next) }}>
            {[30, 50, 100, 200].map((option) => <option key={option}>{option}</option>)}
          </select>Records
        </label>
        <SelectedCount count={selected.length} />
        <div className="toolbar-btns">
          <Button variant="ghost" disabled={selected.length !== 1} title="Tick one row to copy its shift" onClick={() => { setCopied(current(selected[0]) ?? ''); app.notify(`Copied "${current(selected[0]) || 'no shift'}".`) }}>Copy Shift</Button>
          <Button variant="ghost" disabled={copied === null || !selected.length} onClick={() => selected.forEach((row) => setShift(row, copied || null))}>Apply Same Shift</Button>
          <Button variant="ghost" onClick={() => setModal('repost')}><Icon name="log" /> Attendance Repost</Button>
          <Button variant="ghost" onClick={() => setModal('upload')}><Icon name="upload" /> Upload Excel</Button>
          <Button disabled={!Object.keys(changes).length || saving} onClick={() => void save()}>{saving ? 'Saving…' : 'Save Shift'}</Button>
        </div>
      </div>
      <div className="table-wrap">
        <table className="wide">
          <thead>
            <tr>
              <th><input type="checkbox" aria-label="Select all" checked={allChecked} onChange={(event) => setChecked(Object.fromEntries(rows.map((row) => [keyOf(row), event.target.checked])))} /></th>
              <th>S#</th><th>Employee</th><th>Employee Details</th><th>Date</th><th>Schedule Day</th><th>Schedule Date</th><th>Schedule Time</th><th>Reset to Default</th><th>Shift</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => {
              const key = keyOf(row)
              const value = current(row) ?? ''
              const reset = key in changes ? changes[key] === null : !row.overridden
              return (
                <tr key={key} className={key in changes ? 'marked' : undefined}>
                  <td><input type="checkbox" aria-label="Select row" checked={Boolean(checked[key])} onChange={(event) => setChecked({ ...checked, [key]: event.target.checked })} /></td>
                  <td>{(page - 1) * size + index + 1}</td>
                  <td><EmployeeCell code={row.code} name={row.name} /></td>
                  <td><DetailsCell details={row.details} /></td>
                  <td>{displayDate(row.day)}</td>
                  <td>{weekdayOf(row.day)}</td>
                  <td><KeyValue rows={[['In', displayDate(row.day)], ['Out', displayDate(row.day)]]} /></td>
                  <td><KeyValue rows={[['Shift', row.schedule_shift || '--'], ['In', clock12(row.schedule_in)], ['Out', clock12(row.schedule_out)]]} /></td>
                  <td><input type="checkbox" aria-label="Reset to default" checked={reset} onChange={(event) => setShift(row, event.target.checked ? null : row.shift || row.schedule_shift || shifts[0] || 'OFF')} /></td>
                  <td>
                    <select className="input" aria-label="Shift" value={value} onChange={(event) => setShift(row, event.target.value)}>
                      <option value="">Select One</option>
                      <option value="OFF">OFF</option>
                      {value && value !== 'OFF' && !shifts.includes(value) ? <option>{value}</option> : null}
                      {shifts.map((shift) => <option key={shift}>{shift}</option>)}
                    </select>
                  </td>
                </tr>
              )
            })}
            {rows.length ? null : <tr><td colSpan={10} className="empty">{loading ? <Loading /> : filters ? 'No Record Found' : 'Select Criteria and Press Apply Button'}</td></tr>}
          </tbody>
        </table>
      </div>
      <Pager page={page} size={size} total={total} onPage={(next) => { if (filters) { setPage(next); void load(filters, next, size) } }} />
      {modal === 'repost' ? <RepostModal onClose={() => setModal(null)} /> : null}
      {modal === 'upload' ? <GridUpload title="Upload Ammend Employee Shift Excel" templateKey="ammend-employee-shift" templateFile="AmmendEmployeeShiftTemplate" from to onSave={upload} onClose={() => setModal(null)} /> : null}
    </Panel>
  )
}
