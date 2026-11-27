import { displayDate, todayIso } from '../../lib/dates'
import { useEffect, useState } from 'react'
import { useApp } from '../../state/AppProvider'
import { Segment } from '../ui/Feedback'
import { DashCard, FilterCard, queryOf, SimpleTable, useFetch, type Selection } from './Common'
import { Loading } from '../ui/Loading'

type Overview = {
  day: string
  /** Every employee in the filtered scope, for the In/Out Activity employee picker. */
  people: string[]
  /** Said when the figures are for the last day with attendance loaded instead of today. */
  note: string
  overall: [string, number][]
  quick: string[][]
  in_out: string[][]
  available: string[][]
  summary: { groups: string[]; rows: (string | number)[][] }
  reminders: Record<string, string[]>
}
type Entries = { rows: string[][] }

const QUICK = ['Late', 'Early', 'Half Day', 'Short Day', 'Absent for short time', 'Leave', 'Half Day Leave', 'Quarter Day Leave', 'Absent']
const DAYS = ['Today', 'Yesterday']

const Select = ({ value, options, onChange, label }: { value: string; options: string[]; onChange: (value: string) => void; label: string }) => (
  <select className="input" aria-label={label} value={value} onChange={(event) => onChange(event.target.value)}>{options.map((option) => <option key={option}>{option}</option>)}</select>
)

function Pager({ page, total, size, onPage }: { page: number; total: number; size: number; onPage: (page: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / size))
  return (
    <div className="log-pager">
      <span>Records {total ? (page - 1) * size + 1 : 0} - {Math.min(page * size, total)} of {total}</span>
      <div>
        <button type="button" disabled={page === 1} onClick={() => onPage(page - 1)}>Previous</button>
        <button type="button" className="on">{page}</button>
        <button type="button" disabled={page === pages} onClick={() => onPage(page + 1)}>Next</button>
      </div>
    </div>
  )
}

/** Attendance Dashboard: today's numbers for the filtered employees, with the reference cards. */
export function AttendanceDashboard() {
  const app = useApp()
  const devices = useFetch<{ items: { id: number; cells: unknown[] }[] }>('/records/org-biometric-device?size=100')
  const [filters, setFilters] = useState<Selection>({})
  // Every card has its own day: choosing one does not move the others.
  const [day, setDay] = useState('Today')
  const [quickDay, setQuickDay] = useState('Today')
  const [activityDay, setActivityDay] = useState('Today')
  const [summaryDay, setSummaryDay] = useState('Today')
  const [quick, setQuick] = useState('Late')
  const [groupBy, setGroupBy] = useState('Department Wise')
  const [summaryStatus, setSummaryStatus] = useState('Present')
  const [activity, setActivity] = useState<'in' | 'available'>('in')
  const [who, setWho] = useState('--ALL--')
  const [reminder, setReminder] = useState('Salary of employee not created')
  const [entryTab, setEntryTab] = useState<'missing' | 'absent'>('missing')
  const [from, setFrom] = useState(`${todayIso().slice(0, 8)}01`)
  const [to, setTo] = useState(todayIso())
  const [pages, setPages] = useState({ quick: 1, reminder: 1 })
  const base = queryOf(filters)
  const { data, error, loading } = useFetch<Overview>(`/dashboard/attendance?day=${day}&quick_day=${quickDay}&activity_day=${activityDay}&summary_day=${summaryDay}&quick=${encodeURIComponent(quick)}&group_by=${encodeURIComponent(groupBy)}&summary_status=${summaryStatus}${base ? `&${base}` : ''}`)
  const entries = useFetch<Entries>(`/dashboard/attendance/entries?from_date=${from}&to_date=${to}&kind=${entryTab}${base ? `&${base}` : ''}`)
  // When attendance is only loaded up to an earlier day, the missing/absent list starts from that month too.
  useEffect(() => { if (data?.day && data.day !== todayIso()) { setFrom(`${data.day.slice(0, 8)}01`); setTo(data.day) } }, [data?.day])
  const dayControl = (value: string, set: (next: string) => void) => <Select label="Day" value={value} options={DAYS} onChange={(next) => { set(next); setPages({ quick: 1, reminder: 1 }) }} />
  const activityRows = (activity === 'in' ? data?.in_out : data?.available) ?? []
  const people = data?.people ?? []
  const shownActivity = who === '--ALL--' ? activityRows : activityRows.filter((row) => row[0] === who)
  const reminderList = data?.reminders[reminder] ?? []
  const quickRows = data?.quick ?? []

  return (
    <div className="dash">
      {data?.note ? <p className="dash-note" role="status">{data.note}</p> : null}
      <div className="triple dash-top3">
        <FilterCard applied={filters} onApply={(next) => { setFilters(next); setPages({ quick: 1, reminder: 1 }) }} />
        <DashCard title="QUICK VIEW" extra={<><Select label="Status" value={quick} options={QUICK} onChange={(next) => { setQuick(next); setPages({ ...pages, quick: 1 }) }} />{dayControl(quickDay, setQuickDay)}</>}>
          <div className="card-body scroll">
            {quickRows.slice((pages.quick - 1) * 50, pages.quick * 50).map((row) => <div className="count-row" key={row[1]}><span>{row[0]}</span><b className="muted">{row[2]}</b></div>)}
            {quickRows.length ? null : <p className="empty">{loading ? <Loading /> : 'No Record Found'}</p>}
          </div>
          <Pager page={pages.quick} total={quickRows.length} size={50} onPage={(next) => setPages({ ...pages, quick: next })} />
        </DashCard>
        <DashCard title="OVERALL ATTENDANCE" extra={dayControl(day, setDay)}>
          <SimpleTable columns={['Title', 'Balance']} rows={data?.overall ?? []} empty={loading ? <Loading /> : 'No Record Found'} />
        </DashCard>
      </div>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="split2">
        <DashCard title="" wide extra={(
          <>
            <Segment value={activity} options={[['in', 'IN/OUT ACTIVITY'], ['available', 'AVAILABLE EMPLOYEES']]} onChange={(next) => setActivity(next as 'in' | 'available')} />
            <select className="input" aria-label="Employee" value={who} onChange={(event) => setWho(event.target.value)}><option>--ALL--</option>{people.map((name) => <option key={name}>{name}</option>)}</select>
            {dayControl(activityDay, setActivityDay)}
          </>
        )}>
          <SimpleTable columns={['S#', 'Employee', 'Department', 'Designation', 'Station', 'In', 'Out']} rows={shownActivity.slice(0, 100).map((row, index) => [index + 1, ...row])} empty={loading ? <Loading /> : 'No Record Found'} />
        </DashCard>
        <DashCard title="AUTO REMINDERS" extra={<Select label="Reminder" value={reminder} options={Object.keys(data?.reminders ?? { [reminder]: [] })} onChange={(next) => { setReminder(next); setPages({ ...pages, reminder: 1 }) }} />}>
          <SimpleTable columns={['Title']} rows={reminderList.slice((pages.reminder - 1) * 6, pages.reminder * 6).map((line) => [line])} />
          <Pager page={pages.reminder} total={reminderList.length} size={6} onPage={(next) => setPages({ ...pages, reminder: next })} />
        </DashCard>
      </div>
      <div className="split2">
        <DashCard title="" wide extra={(
          <>
            <Segment value={entryTab} options={[['missing', 'OVERALL MISSING ENTRIES'], ['absent', 'OVERALL ABSENT ENTRIES']]} onChange={(next) => setEntryTab(next as 'missing' | 'absent')} />
            <input className="input" type="date" aria-label="From" value={from} onChange={(event) => setFrom(event.target.value)} />
            <input className="input" type="date" aria-label="To" value={to} onChange={(event) => setTo(event.target.value)} />
          </>
        )}>
          {entries.error ? <p className="form-error" role="alert">{entries.error}</p> : null}
          <SimpleTable columns={['S#', 'Date', 'Name', 'In', 'Out', 'Status', 'Email']} rows={(entries.data?.rows ?? []).slice(0, 200).map((row, index) => [index + 1, ...row])} empty={entries.loading ? <Loading /> : 'No Record Found'} />
        </DashCard>
        <DashCard title="BIOMETRIC DEVICE LAST SYNCED">
          <SimpleTable columns={['S#', 'Details', 'Station', 'Last Sync']} rows={(devices.data?.items ?? []).map((device, index) => [
            index + 1,
            <div key={device.id} className="device-detail"><b>IP:</b> {String(device.cells[0] ?? '--')}<br /><b>Port:</b> {String(device.cells[1] || '--')}<br /><b>Serial No:</b> N/A<br /><b>RealTime:</b> No</div>,
            String(device.cells[3] ?? '--'), displayDate(String(device.cells[5] ?? '')) || '--',
          ])} empty={devices.loading ? <Loading /> : 'No biometric devices are set up. Add them in Organization Settings > Biometric Device Settings.'} />
        </DashCard>
      </div>
      <DashCard title="ATTENDANCE SUMMARY DEPARTMENT WISE" extra={(
        <>
          <button type="button" className="link-btn" disabled={!data?.summary.rows.length} onClick={() => app.download('AttendanceSummary.csv', [['Station', 'Count', ...(data?.summary.groups ?? [])], ...(data?.summary.rows.map((row) => row.map(String)) ?? [])])}>Excel</button>
          {dayControl(summaryDay, setSummaryDay)}
          <Select label="Group" value={groupBy} options={['Department Wise', 'Designation Wise']} onChange={setGroupBy} />
          <Select label="Summary status" value={summaryStatus} options={['Present', 'Available', 'Leave']} onChange={setSummaryStatus} />
        </>
      )}>
        <SimpleTable columns={['Station', 'Count', ...(data?.summary.groups ?? [])]} rows={data?.summary.rows ?? []} empty={loading ? <Loading /> : 'No Record Found'} />
      </DashCard>
    </div>
  )
}
