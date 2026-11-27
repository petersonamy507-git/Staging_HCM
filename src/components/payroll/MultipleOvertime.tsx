import { useCallback, useMemo, useState } from 'react'
import { type Spec } from '../../data/requests'
import { ApiError } from '../../lib/api'
import { listDays, query, type DayRow } from '../../lib/attendance'
import { clock12, displayDate, todayIso } from '../../lib/dates'
import { snapshot, submitRequest } from '../../lib/requests'
import { useApp } from '../../state/AppProvider'
import { DetailsCell, EmployeeCell, failureText, OrgFilters, orgQuery, Pager, type Extra, type Values } from '../attendance/Shared'
import { Button } from '../ui/Button'
import { FilterToggle, SelectedCount } from '../ui/Feedback'
import { Loading } from '../ui/Loading'
import { Panel } from '../ui/Panel'

const EXTRAS: Extra[] = [
  { key: 'status', label: 'Employee Status', type: 'select', options: ['Permanent', 'Probation', 'Contractual', 'Part time'], all: '--ALL--' },
  { key: 'from', label: 'From Date', type: 'date', initial: todayIso() },
  { key: 'to', label: 'To Date', type: 'date', initial: todayIso() },
]

const minutes = (value: string) => { const [h, m] = (value || '0:0').split(':'); return Number(h) * 60 + Number(m) }
const round2 = (value: number) => Math.round(value * 100) / 100

/** Time worked outside the shift, in hours: before it starts and after it ends (all of it on a day off). */
function overtimeOf(row: DayRow): { hours: number; kind: string } {
  if (!row.time_in || !row.time_out) return { hours: 0, kind: 'WeekDay Overtime' }
  const holiday = /Holiday/.test(row.status)
  const span = (((minutes(row.time_out) - minutes(row.time_in)) % 1440) + 1440) % 1440
  if (holiday || !row.schedule_in || !row.schedule_out) {
    return { hours: round2(span / 60), kind: /Gazetted/.test(row.status) ? 'Gazetted Holiday Overtime' : holiday ? 'Holiday Overtime' : 'WeekDay Overtime' }
  }
  const planned = ((((minutes(row.schedule_out) - minutes(row.schedule_in)) % 1440) + 1440) % 1440) || 1440
  return { hours: round2(Math.max(0, span - planned) / 60), kind: 'WeekDay Overtime' }
}

type Draft = { hours: string; reason: string; remarks: string }
const keyOf = (row: Pick<DayRow, 'employee_id' | 'day'>) => `${row.employee_id}|${row.day}`

/** Overtime Request > Apply Multiple Overtime: look up employees and days, then ask for overtime for many of them at once. */
export function MultipleOvertime({ spec, onBack }: { spec: Spec; onBack: (reload?: boolean) => void }) {
  const app = useApp()
  const [open, setOpen] = useState(true)
  const [rows, setRows] = useState<DayRow[]>([])
  const [filters, setFilters] = useState<Values | null>(null)
  const [loading, setLoading] = useState(false)
  const [page, setPage] = useState(1)
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  const [checked, setChecked] = useState<Record<string, boolean>>({})
  const [busy, setBusy] = useState(false)
  const size = 30
  const extras = useMemo(() => EXTRAS, [])

  const load = useCallback(async (values: Values) => {
    setLoading(true)
    try {
      const result = await listDays(`${orgQuery(values)}&${query({ status: values.status, from_date: values.from, to_date: values.to, page: 1, size: 200 })}`)
      setRows(result.items.filter((row) => row.time_in && row.time_out))
    } catch (failure) {
      setRows([])
      app.notify(failureText(failure, 'Could not load the days.'), 'bad')
    } finally {
      setLoading(false)
    }
  }, [app.notify])
  const apply = (values: Values) => { setFilters(values); setPage(1); setChecked({}); setDrafts({}); void load(values) }

  const draftOf = (row: DayRow): Draft => drafts[keyOf(row)] ?? { hours: String(overtimeOf(row).hours), reason: '', remarks: '' }
  const change = (row: DayRow, patch: Partial<Draft>) => setDrafts((current) => ({ ...current, [keyOf(row)]: { ...draftOf(row), ...patch } }))
  const visible = rows.slice((page - 1) * size, page * size)
  const chosen = rows.filter((row) => checked[keyOf(row)])

  const submit = async () => {
    if (!chosen.length) { app.notify('Tick the days to ask overtime for.', 'warn'); return }
    const bad = chosen.find((row) => !(Number(draftOf(row).hours) > 0) || !draftOf(row).reason.trim())
    if (bad) { app.notify(`${bad.name} (${displayDate(bad.day)}): give the overtime hours and a reason.`, 'bad'); return }
    setBusy(true)
    let done = 0
    try {
      for (const row of chosen) {
        const employee = app.employees.find((item) => item.id === String(row.employee_id))
        const draft = draftOf(row)
        const { kind } = overtimeOf(row)
        const hours = { WeekdayHours: '0', HolidayHours: '0', GazettedHours: '0', SpecialHours: '0' }
        hours[kind === 'Holiday Overtime' ? 'HolidayHours' : kind === 'Gazetted Holiday Overtime' ? 'GazettedHours' : 'WeekdayHours'] = draft.hours
        await submitRequest(spec.screen, {
          employeeId: String(row.employee_id), employee: row.name, code: row.code, snap: employee ? snapshot(employee) : undefined,
          values: { Title: `Overtime ${displayDate(row.day)}`, Date: row.day, OvertimeType: kind, ...hours, Description: [draft.reason.trim(), draft.remarks.trim()].filter(Boolean).join(' - ') },
        })
        done += 1
      }
      app.notify(`${done} overtime request(s) submitted.`)
      onBack(true)
    } catch (failure) {
      app.notify(`${done} submitted. ${failure instanceof ApiError ? failure.message : 'Could not submit the rest.'}`, 'bad')
    } finally {
      setBusy(false)
    }
  }

  const all = visible.length > 0 && visible.every((row) => checked[keyOf(row)])
  return (
    <Panel title="Add Multiple Overtime Request" extra={<><FilterToggle onClick={() => setOpen(!open)} /> <button type="button" className="link-btn" onClick={() => onBack()}>&laquo; Back</button></>}>
      {open ? <OrgFilters extras={extras} onApply={apply} /> : null}
      <div className="table-tools">
        <div className="tools-left"><span className="muted">{rows.length ? `${rows.length} day(s) with a sign in and out.` : ''}</span><SelectedCount count={chosen.length} /></div>
        <div className="toolbar-btns"><Button disabled={busy || !chosen.length} onClick={() => void submit()}>{busy ? 'Submitting…' : `Submit${chosen.length ? ` (${chosen.length})` : ''}`}</Button></div>
      </div>
      <div className="table-wrap">
        <table className="wide">
          <thead>
            <tr>
              <th><input type="checkbox" aria-label="Select all" checked={all} onChange={(event) => setChecked((current) => ({ ...current, ...Object.fromEntries(visible.map((row) => [keyOf(row), event.target.checked])) }))} /></th>
              <th>S#</th><th>Employee</th><th>Employee Details</th><th>Schedule Time</th><th>Actual Time</th><th>OT Detail</th><th>OT Hours</th><th>Reason</th><th>Remarks</th>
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
                  <td>{clock12(row.schedule_in)} - {clock12(row.schedule_out)}<div className="muted">{row.shift || ''}</div></td>
                  <td>{clock12(row.time_in)} - {clock12(row.time_out)}</td>
                  <td>{overtimeOf(row).kind}</td>
                  <td><input className="input" type="number" min={0} step="0.25" aria-label="OT hours" value={draft.hours} onChange={(event) => change(row, { hours: event.target.value })} /></td>
                  <td><input className="input" aria-label="Reason" value={draft.reason} placeholder="Reason" onChange={(event) => change(row, { reason: event.target.value })} /></td>
                  <td><input className="input" aria-label="Remarks" value={draft.remarks} placeholder="Remarks" onChange={(event) => change(row, { remarks: event.target.value })} /></td>
                </tr>
              )
            })}
            {visible.length ? null : <tr><td colSpan={10} className="empty">{loading ? <Loading /> : filters ? 'No Record Found' : 'Select Criteria and Press Apply Button'}</td></tr>}
          </tbody>
        </table>
      </div>
      <Pager page={page} size={size} total={rows.length} onPage={setPage} />
    </Panel>
  )
}
