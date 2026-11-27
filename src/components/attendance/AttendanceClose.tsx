import { useCallback, useMemo, useState } from 'react'
import { specFor, type Spec } from '../../data/requests'
import { listClose, MONTHS, query, type CloseRow } from '../../lib/attendance'
import { snapshot, submitRequest } from '../../lib/requests'
import { useApp } from '../../state/AppProvider'
import { RequestPage } from '../pages/RequestPage'
import { Button } from '../ui/Button'
import { countOn, FilterToggle, KeyValue, SelectedCount } from '../ui/Feedback'
import { Panel } from '../ui/Panel'
import { DetailsCell, EmployeeCell, failureText, OrgFilters, orgQuery, Pager, type Extra, type Values } from './Shared'
import { Loading } from '../ui/Loading'

const now = new Date()
const EXTRAS: Extra[] = [
  { key: 'inactive', label: 'In-Active Employees', type: 'select', options: ['No', 'Yes'], initial: 'No' },
  { key: 'period', label: 'Payslip Period', type: 'select', options: ['Monthly Payslip', 'Daily Payslip', 'Hourly Payslip'], initial: 'Monthly Payslip' },
  { key: 'month', label: 'Payslip Month', type: 'select', options: MONTHS, initial: MONTHS[now.getMonth()] },
  { key: 'year', label: 'Year', type: 'select', options: Array.from({ length: 5 }, (_, at) => String(now.getFullYear() - 2 + at)), initial: String(now.getFullYear()) },
]

const n = (value: string | number) => String(Number(value) % 1 ? Number(value).toFixed(2) : Number(value))

/** Days, Present, Off Days, Absent, Invalid Entry, leaves, Sandwich/Club, Penalty, Total Deduction and Over Time per employee. */
function CloseGrid({ onClose }: { onClose: (reload?: boolean) => void }) {
  const app = useApp()
  const [open, setOpen] = useState(true)
  const [filters, setFilters] = useState<Values | null>(null)
  const [rows, setRows] = useState<CloseRow[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(10)
  const [loading, setLoading] = useState(false)
  const [checked, setChecked] = useState<Record<number, boolean>>({})
  const [busy, setBusy] = useState(false)

  const params = (values: Values, at: number, perPage: number) =>
    `${orgQuery(values)}&${query({ year: values.year, month: MONTHS.indexOf(values.month) + 1, inactive: values.inactive === 'Yes' ? 'true' : undefined, page: at, size: perPage })}`
  const load = useCallback(async (values: Values, at: number, perPage: number) => {
    setLoading(true)
    try {
      const result = await listClose(params(values, at, perPage))
      setRows(result.items)
      setTotal(result.total)
    } catch (failure) {
      app.notify(failureText(failure, 'Could not load the attendance summary.'), 'bad')
    } finally {
      setLoading(false)
    }
  }, [app.notify])
  const apply = (values: Values) => { setFilters(values); setPage(1); setChecked({}); void load(values, 1, size) }

  const lines = (row: CloseRow): string[] => [
    row.code, row.name, String(row.total_days), String(row.scheduled_days), n(row.paid_days), String(row.present), String(row.on_holiday), String(row.holidays),
    String(row.gazetted), String(row.special), String(row.absent), String(row.missing), String(row.irregular), n(row.lwp), n(row.lwop), String(row.sandwich),
    String(row.club), row.penalties.join('; '), n(row.total_deduction), n(row.ot_weekday), n(row.ot_holiday), n(row.ot_gazetted), n(row.ot_special), n(row.ot_total),
  ]
  const download = async () => {
    if (!filters) return
    try {
      const items: CloseRow[] = []
      for (let at = 1; at <= 100; at += 1) {
        const part = await listClose(params(filters, at, 200))
        items.push(...part.items)
        if (!part.items.length || items.length >= part.total) break
      }
      app.download(`AttendanceClose-${filters.month}-${filters.year}.csv`, [[
        'Code', 'Name', 'Total Days', 'Sch Days', 'Paid Days', 'Present On Sch Days', 'Present On HD', 'Holidays', 'GH', 'SH', 'Absent', 'Missing', 'Irregular',
        'LWP', 'LWOP', 'Sandwich', 'Club', 'Penalty', 'Total Deduction', 'OT WeekDay', 'OT Holiday', 'OT Gaztd', 'OT Special', 'Total OT Hrs',
      ], ...items.map(lines)])
    } catch (failure) {
      app.notify(failureText(failure, 'Could not export.'), 'bad')
    }
  }
  const close = async () => {
    const chosen = rows.filter((row) => checked[row.employee_id])
    if (!filters || !chosen.length) { app.notify('Tick the employees to close.', 'warn'); return }
    setBusy(true)
    let done = 0
    try {
      for (const row of chosen) {
        const employee = app.employees.find((item) => item.id === String(row.employee_id))
        await submitRequest('attendance-close', {
          employeeId: String(row.employee_id), employee: row.name, code: row.code, snap: employee ? snapshot(employee) : undefined,
          values: {
            PayslipPeriod: filters.period, PayslipMonth: filters.month, Year: filters.year, PaidDays: n(row.paid_days), Present: String(row.present),
            Absent: String(row.absent), Missing: String(row.missing), LWOP: n(row.lwop), Penalty: row.penalties.join('; '), TotalDeduction: n(row.total_deduction), TotalOT: n(row.ot_total),
          },
        })
        done += 1
      }
      app.notify(`Attendance close submitted for ${done} employee(s).`)
      onClose(true)
    } catch (failure) {
      app.notify(`${done} submitted. ${failureText(failure, 'Could not submit the rest.')}`, 'bad')
    } finally {
      setBusy(false)
    }
  }

  const extras = useMemo(() => EXTRAS, [])
  const all = rows.length > 0 && rows.every((row) => checked[row.employee_id])
  return (
    <Panel title="Attendance Close" extra={<><FilterToggle onClick={() => setOpen(!open)} /> <button type="button" className="link-btn" onClick={() => onClose()}>&laquo; Back</button></>}>
      {open ? <OrgFilters extras={extras} onApply={apply} /> : null}
      <div className="table-tools">
        <label className="show-rec">Show
          <select className="input mini" value={size} onChange={(event) => { const next = Number(event.target.value); setSize(next); setPage(1); if (filters) void load(filters, 1, next) }}>
            {[10, 25, 50, 100].map((option) => <option key={option}>{option}</option>)}
          </select>Records
        </label>
        <SelectedCount count={countOn(checked)} />
        <div className="toolbar-btns">
          <Button variant="ghost" disabled={!filters} onClick={() => void download()}>Download Excel</Button>
          <Button disabled={busy || !Object.values(checked).some(Boolean)} onClick={() => void close()}>{busy ? 'Submitting…' : 'Close Attendance'}</Button>
        </div>
      </div>
      <div className="table-wrap">
        <table className="wide close-cell">
          <thead>
            <tr>
              <th><input type="checkbox" aria-label="Select all" checked={all} onChange={(event) => setChecked(Object.fromEntries(rows.map((row) => [row.employee_id, event.target.checked])))} /></th>
              <th>S#</th><th>Employee</th><th>Employee Details</th><th>Days</th><th>Present</th><th>Holidays</th><th>Absent</th><th>Invalid Entry</th>
              <th>Leave (LWP/LWOP)</th><th>Sandwich/Club</th><th>Penalty</th><th>Total Deduction</th><th>Over Time</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={row.employee_id}>
                <td><input type="checkbox" aria-label="Select row" checked={Boolean(checked[row.employee_id])} onChange={(event) => setChecked({ ...checked, [row.employee_id]: event.target.checked })} /></td>
                <td>{(page - 1) * size + index + 1}</td>
                <td><EmployeeCell code={row.code} name={row.name} /></td>
                <td><DetailsCell details={row.details} /></td>
                <td><KeyValue rows={[['Total Days', String(row.total_days)], ['Sch Days', String(row.scheduled_days)], ['Paid Days', n(row.paid_days)]]} /></td>
                <td><KeyValue rows={[['On Sch Days', String(row.present)], ['On HD', String(row.on_holiday)]]} /></td>
                <td><KeyValue rows={[['Holidays', String(row.holidays)], ['GH', String(row.gazetted)], ['SH', String(row.special)]]} /></td>
                <td>{row.absent}</td>
                <td><KeyValue rows={[['Missing', String(row.missing)], ['Irregular', String(row.irregular)]]} /></td>
                <td><KeyValue rows={[['LWP', n(row.lwp)], ['LWOP', n(row.lwop)]]} /></td>
                <td><KeyValue rows={[['Sandwich', String(row.sandwich)], ['Club', String(row.club)]]} /></td>
                <td>{row.penalties.length ? row.penalties.map((line) => <div key={line}>{line}</div>) : '--'}</td>
                <td>{n(row.total_deduction)}</td>
                <td><KeyValue rows={[['OT WeekDay', n(row.ot_weekday)], ['OT Holiday', n(row.ot_holiday)], ['OT Gaztd', n(row.ot_gazetted)], ['OT Special', n(row.ot_special)], ['Total OT Hrs', n(row.ot_total)]]} /></td>
              </tr>
            ))}
            {rows.length ? null : <tr><td colSpan={14} className="empty">{loading ? <Loading /> : filters ? 'No Record Found' : 'Select Criteria and Press Apply Button'}</td></tr>}
          </tbody>
        </table>
      </div>
      <Pager page={page} size={size} total={total} onPage={(next) => { if (filters) { setPage(next); void load(filters, next, size) } }} />
    </Panel>
  )
}

/** The Attendance Close request list; "+ Add Attendance Close" opens the monthly summary grid. */
export function AttendanceClosePage() {
  return <RequestPage spec={specFor('attendanceClose') as Spec} addView={(done) => <CloseGrid onClose={done} />} />
}
