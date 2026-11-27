import { useCallback, useMemo, useState } from 'react'
import { api } from '../../lib/api'
import { columnDate, dateList, headerDay, listDays, query, type DayRow } from '../../lib/attendance'
import { clock12, displayDate, endDateOf } from '../../lib/dates'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { countOn, FilterToggle, KeyValue, SelectedCount } from '../ui/Feedback'
import { Icon } from '../ui/Icon'
import { Panel } from '../ui/Panel'
import { DetailsCell, failureText, GridUpload, OrgFilters, orgQuery, Pager, RepostModal, type Extra, type Values } from './Shared'
import { Loading } from '../ui/Loading'

export const DAY_TYPES = ['Present', 'Absent', 'Missing Attendance', 'Break Error', 'Holiday', 'Present On Holiday', 'Missing Att On Holiday', 'Leave', 'Half Day Leave',
  'Gazetted Holiday', 'Special Holiday', 'Late', 'Early', 'Short Day', 'Absent For Short Time', 'Half Day', 'Quarter Day Leave']

const EXTRAS: Extra[] = [
  { key: 'code', label: 'Employee Code', type: 'text', placeholder: 'Employee Code' },
  { key: 'duration', label: 'Duration', type: 'duration', initial: 'Today' },
  { key: 'from', label: 'From Date', type: 'date' },
  { key: 'to', label: 'To Date', type: 'date' },
  { key: 'type', label: 'Type', type: 'select', options: DAY_TYPES, all: '--ALL--' },
]

type Edit = Pick<DayRow, 'date_in' | 'time_in' | 'date_out' | 'time_out'>
const keyOf = (row: Pick<DayRow, 'employee_id' | 'day'>) => `${row.employee_id}|${row.day}`

const SHORT: Record<string, string> = { Present: 'P', Absent: 'A', Leave: 'L', Holiday: 'H', 'Present On Holiday': 'PH', 'Gazetted Holiday': 'GH' }

function StatusPill({ status, flags }: { status: string; flags: string[] }) {
  if (!status) return <span className="muted">--</span>
  const tone = /Absent|Missing/.test(status) ? 'bad' : status.startsWith('Present') ? 'ok' : 'gold'
  const full = `${status}${flags.length ? ` (${flags.join(', ')})` : ''}`
  return <span className={`pill ${tone}`} title={full}>{SHORT[status] ? `${SHORT[status]}${flags.length ? ` (${flags.map((flag) => flag[0]).join(',')})` : ''}` : full}</span>
}

const WEEKDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
/** The schedule of one day as the original lists it: its weekday, in and out dates (the out date is the next day for a night shift), shift name and times. */
function scheduleRows(row: DayRow): [string, string][] {
  const day = new Date(`${row.day}T00:00:00`)
  const out = endDateOf(row.day, row.schedule_in, row.schedule_out)  // a night shift ends the next day
  return [['Schedule Day', WEEKDAYS[day.getDay()]], ['Sch InDate', displayDate(row.day).replace(/-/g, '/')], ['Sch OutDate', displayDate(out).replace(/-/g, '/')],
    ['Shift Name', row.shift || '--'], ['Time In', clock12(row.schedule_in)], ['Time Out', clock12(row.schedule_out)]]
}

/** The date out of a day: the next day for a night shift, as in the original (a night shift's empty day already lists 21/Oct in and 22/Oct out). Before any time is typed the shift's own times decide. */
const outDateFor = (row: DayRow, timeIn: string, timeOut: string, dateIn?: string | null) =>
  endDateOf(dateIn ?? row.day, timeIn || row.schedule_in, timeOut || row.schedule_out)

/** Amend Attendance: correct actual in/out times for a filtered set of employees and dates, then Save Attendance. */
export function AmendAttendance() {
  const app = useApp()
  const [open, setOpen] = useState(true)
  const [filters, setFilters] = useState<Values | null>(null)
  const [rows, setRows] = useState<DayRow[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(30)
  const [loading, setLoading] = useState(false)
  const [edits, setEdits] = useState<Record<string, Edit>>({})
  const [checked, setChecked] = useState<Record<string, boolean>>({})
  const [modal, setModal] = useState<'repost' | 'upload' | null>(null)
  const [saving, setSaving] = useState(false)

  const load = useCallback(async (values: Values, at: number, perPage: number) => {
    setLoading(true)
    try {
      const params = `${orgQuery(values)}&${query({ code: values.code, from_date: values.from, to_date: values.to, type: values.type, scheduled: 'true', page: at, size: perPage })}`
      const result = await listDays(params)
      setRows(result.items)
      setTotal(result.total)
    } catch (failure) {
      app.notify(failureText(failure, 'Could not load attendance.'), 'bad')
    } finally {
      setLoading(false)
    }
  }, [app.notify])

  const apply = (values: Values) => { setFilters(values); setPage(1); setEdits({}); setChecked({}); void load(values, 1, size) }
  const goto = (next: number) => { if (filters) { setPage(next); void load(filters, next, size) } }
  const pending = Object.keys(edits).length

  const change = (row: DayRow, patch: Partial<Edit>) => {
    const key = keyOf(row)
    setEdits((current) => {
      const next = { ...(current[key] ?? value(row)), ...patch }
      // A time out before the time in is the next morning (09:30 PM in, 06:29 AM out): the date out follows the times unless the date itself was edited.
      if (!('date_out' in patch)) next.date_out = outDateFor(row, next.time_in, next.time_out, next.date_in)
      return { ...current, [key]: next }
    })
    setChecked((current) => ({ ...current, [key]: true }))
  }
  const value = (row: DayRow) => edits[keyOf(row)] ?? { date_in: row.date_in ?? row.day, time_in: row.time_in, date_out: row.date_out ?? outDateFor(row, row.time_in, row.time_out), time_out: row.time_out }

  const save = async () => {
    const changed = rows.filter((row) => edits[keyOf(row)] && checked[keyOf(row)])
    if (!changed.length) { app.notify('Edit and tick at least one row.', 'warn'); return }
    setSaving(true)
    try {
      await api('/attendance/days', { method: 'PUT', body: { rows: changed.map((row) => ({ employee_id: row.employee_id, day: row.day, ...edits[keyOf(row)] })) } })
      app.notify(`${changed.length} attendance row(s) saved.`)
      setEdits({})
      setChecked({})
      if (filters) await load(filters, page, size)
    } catch (failure) {
      app.notify(failureText(failure, 'Could not save attendance.'), 'bad')
    } finally {
      setSaving(false)
    }
  }

  const uploadRegister = async (table: string[][], range: { from: string; to: string }) => {
    const dates = dateList(range.from, range.to)
    const header = table[0] ?? []
    const wanted = new Set(dates)
    const dayAt = header.map((cell, at) => [headerDay(cell), at] as const).filter(([iso]) => wanted.has(iso))
    if (!dayAt.length) throw new Error('No column of the file matches a date in the range. Download the sample template for the same dates.')
    const codeAt = header.findIndex((cell) => cell.replace(/\s+/g, '').toLowerCase() === 'employeecode')
    if (codeAt < 0) throw new Error('The header row must include EmployeeCode.')
    const body = { from_date: range.from, to_date: range.to, rows: table.slice(1).map((line) => ({ code: line[codeAt] ?? '', days: Object.fromEntries(dayAt.map(([iso, at]) => [iso, line[at] ?? ''])) })) }
    const result = await api<{ saved: number; skipped: string[] }>('/attendance/register', { method: 'POST', body })
    if (filters) await load(filters, page, size)
    return `${result.saved} day(s) saved${result.skipped.length ? `, ${result.skipped.length} skipped (${result.skipped[0]})` : ''}.`
  }

  const allChecked = rows.length > 0 && rows.every((row) => checked[keyOf(row)])
  const extras = useMemo(() => EXTRAS, [])
  return (
    <Panel title="Amend Attendance" extra={<FilterToggle onClick={() => setOpen(!open)} />}>
      {open ? <OrgFilters extras={extras} onApply={apply} /> : null}
      <div className="table-tools">
        <label className="show-rec">Show
          <select className="input mini" value={size} onChange={(event) => { const next = Number(event.target.value); setSize(next); setPage(1); if (filters) void load(filters, 1, next) }}>
            {[30, 50, 100, 200].map((option) => <option key={option}>{option}</option>)}
          </select>Records
        </label>
        <SelectedCount count={countOn(checked)} />
        <div className="toolbar-btns">
          <Button variant="ghost" onClick={() => setModal('repost')}><Icon name="log" /> Attendance Repost</Button>
          <Button variant="ghost" onClick={() => setModal('upload')}><Icon name="upload" /> Upload Excel</Button>
          <Button disabled={!pending || saving} onClick={() => void save()}>{saving ? 'Saving…' : 'Save Attendance'}</Button>
        </div>
      </div>
      <div className="table-wrap">
        <table className="wide">
          <thead>
            <tr>
              <th><input type="checkbox" aria-label="Select all" checked={allChecked} onChange={(event) => setChecked(Object.fromEntries(rows.map((row) => [keyOf(row), event.target.checked])))} /></th>
              <th>S#</th><th>Employee</th><th>Employee Details</th><th>Schedule Details</th><th>Date In</th><th>Date Out</th><th>Time In</th><th>Time Out</th><th>Status</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => {
              const current = value(row)
              const key = keyOf(row)
              return (
                <tr key={key} className={edits[key] ? 'marked' : undefined}>
                  <td><input type="checkbox" aria-label="Select row" checked={Boolean(checked[key])} onChange={(event) => setChecked({ ...checked, [key]: event.target.checked })} /></td>
                  <td>{(page - 1) * size + index + 1}</td>
                  <td><span className="log-name">({row.code}) {row.name}</span></td>
                  <td><DetailsCell details={row.details} /></td>
                  <td><KeyValue rows={scheduleRows(row)} /></td>
                  <td><input className="input" type="date" aria-label="Date in" disabled={!checked[key]} value={current.date_in ?? ''} onChange={(event) => change(row, { date_in: event.target.value })} /></td>
                  <td><input className="input" type="date" aria-label="Date out" disabled={!checked[key]} value={current.date_out ?? ''} onChange={(event) => change(row, { date_out: event.target.value })} /></td>
                  <td><input className="input" type="time" aria-label="Time in" disabled={!checked[key]} value={current.time_in} onChange={(event) => change(row, { time_in: event.target.value })} /></td>
                  <td><input className="input" type="time" aria-label="Time out" disabled={!checked[key]} value={current.time_out} onChange={(event) => change(row, { time_out: event.target.value })} /></td>
                  <td><StatusPill status={row.status} flags={row.flags} /></td>
                </tr>
              )
            })}
            {rows.length ? null : <tr><td colSpan={10} className="empty">{loading ? <Loading /> : filters ? 'No Record Found' : 'Select Criteria and Press Apply Button'}</td></tr>}
          </tbody>
        </table>
      </div>
      <Pager page={page} size={size} total={total} onPage={goto} />
      {modal === 'repost' ? <RepostModal onClose={() => { setModal(null); if (filters) void load(filters, page, size) }} /> : null}
      {modal === 'upload' ? <GridUpload title="Upload Attendance Register Excel" templateKey="attendance-register" templateFile="AttendanceRegisterTemplate" from to onSave={uploadRegister} onClose={() => setModal(null)} /> : null}
    </Panel>
  )
}
