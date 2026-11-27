import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, api, setPayslipToken } from '../../lib/api'
import { clock12, displayDate } from '../../lib/dates'
import { canOpen } from '../../lib/access'
import { useApp } from '../../state/AppProvider'
import { PayslipView, type Payslip } from '../payroll/PayrollRuns'
import { Button } from '../ui/Button'
import { Segment } from '../ui/Feedback'
import { Icon } from '../ui/Icon'
import { Loading } from '../ui/Loading'
import { Modal } from '../ui/Modal'
import { PasswordInput } from '../ui/PasswordInput'
import { LineChart } from './Charts'
import { DashCard, SimpleTable, useFetch } from './Common'

type Person = { id: number; name: string; code: string; designation: string; department: string; station: string }
/** 20.9575 hours as 20:57:27. */
const clock = (hours: number) => {
  const seconds = Math.round(hours * 3600)
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${pad(Math.floor(seconds / 3600))}:${pad(Math.floor((seconds % 3600) / 60))}:${pad(seconds % 60)}`
}

type Day = { day: number; month: string; weekday: string; hours: number; shift_hours: number; scheduled: number; status: string; in: string; out: string; flags: string[] }
type RequestStat = { screen: string; applied: number; approved: number; pending: number; rejected: number; cancelled: number }
type Ess = {
  employee: (Person & { photo: string }) | null
  viewing: Person | null
  days: Day[]
  weeks: [string, number, number][]
  summary: [string, number][]
  missing: string[][]
  has_shift?: boolean
  leave: [string, string][]
  requests: [string, number][]
  request_stats: RequestStat[]
  approvals: { screen: string; count: number }[]
  payslips: [number, string, string][]
  celebrations: { birthdays: string[]; anniversaries: string[] }
  signed: { time_in?: string; time_out?: string; allowed?: boolean }
  team: { manager: Person | null; members: Person[] }
  info: [string, string][]
  people: [number, string][]
  /** The month shown (YYYY-MM), its label, the last day with attendance loaded (when that is older than today) and whether it is this month. */
  month: string
  month_label: string
  cycle_start?: number
  data_through: string
  is_current: boolean
}
type News = { id: number; title: string; kind: string; description: string; start_date: string; end_date: string }
type Poll = { id: number; title: string; ends_on: string; status: string; options: string[] | null; votes: Record<string, number>; my_vote: string; can_vote: boolean }

const STATUS_COLOR: Record<string, string> = {
  Present: '#0F9D91', 'Present On Holiday': '#356AE6', Late: '#FFD60A', Early: '#F28C28', Absent: '#E11D2E', 'Missing Attendance': '#7C6BC4', Leave: '#7C93BD', 'Half Day Leave': '#2f6fe0',
  'Quarter Day Leave': '#7C93BD', Holiday: '#A9B7C9', 'Gazetted Holiday': '#A9B7C9', 'Missing Att On Holiday': '#7C6BC4',
}
const REQUEST_LABEL: Record<string, string> = {
  'attendance-request': 'Attendance Requests', 'leave-request': 'Leave Requests', 'exemption-request': 'Exemption Requests', worksheet: 'Work Sheets', 'shift-request': 'Shift Requests',
  'advance-salary': 'Advance Salary', 'employee-exit': 'Employee Exit', 'employee-resignation': 'Resignation', 'employee-transfer': 'Transfer', 'letter-request': 'Letters', 'employee-change': 'Detail Change',
  'loan-request': 'Loans', 'hold-salary': 'Hold Salary', 'salary-changes': 'Salary Changes', 'overtime-request': 'Overtime', bonus: 'Bonus', allowance: 'Allowance',
}
const REQUEST_HREF: Record<string, string> = {
  'attendance-request': '/attendance/request', 'leave-request': '/leave/request', 'exemption-request': '/attendance/ExemptionRequest', worksheet: '/attendance/worksheet', 'shift-request': '/attendance/ShiftRequest',
  'advance-salary': '/payroll/AdvanceSalary', 'employee-exit': '/separation/EmployeeExit', 'employee-resignation': '/employee/EmployeeResignation', 'employee-transfer': '/employee/employeeTransfer',
  'employee-change': '/employee/employeeChange',
}
/** The kinds of request listed under My Requests (each with how many are pending and approved) and My Approvals (how many wait for my decision). */
const MY_REQUESTS: [string, string][] = [
  ['attendance-request', 'Attendance Requests'], ['exemption-request', 'Exemption Requests'], ['worksheet', 'Worksheet Requests'], ['hold-salary', 'Hold Salary Requests'], ['advance-salary', 'Adv Salary Requests'],
  ['leave-encashment', 'LeaveEncash Requests'], ['leave-request', 'Leave Requests'], ['shift-request', 'Shift Requests'], ['overtime-request', 'Overtime Requests'], ['loan-request', 'Loan Requests'],
  ['allowance', 'Allowance Requests'], ['bonus', 'Bonus Requests'], ['reimbursement', 'Reimbursement Requests'], ['letter-request', 'Letter Requests'], ['employee-transfer', 'Transfer Requests'], ['employee-resignation', 'Resignations'],
]
const MY_APPROVALS: [string[], string][] = [
  [['clearance'], 'Clearance Approvals'], [['attendance-request'], 'Attendance Approvals'], [['leave-request'], 'Leave Approvals'], [['exemption-request'], 'Exemption Approvals'], [['worksheet'], 'Worksheet Approvals'],
  [['shift-request', 'shift-transfer'], 'Shift Approvals'], [['advance-salary', 'loan-request', 'allowance', 'bonus', 'overtime-request', 'reimbursement', 'leave-encashment', 'salary-changes'], 'Payroll Approvals'], [['payslips', 'final-settlement'], 'Process Payroll & FNF Approvals'],
]
/** The payroll kinds: a login that cannot open the Payroll menu (the User role) does not see them listed. */
const PAYROLL_SCREENS = new Set(['advance-salary', 'loan-request', 'hold-salary', 'salary-changes', 'overtime-request', 'bonus', 'allowance', 'reimbursement', 'leave-encashment', 'payslips', 'final-settlement', 'commission', 'deduction', 'tax-adjustment', 'loan-adjustment', 'pf-withdrawal', 'gratuity-withdrawal'])
const hours0 = (day: Day, mode: string) => (mode === MODES[1] ? day.shift_hours : day.hours)
const hhmm = (hours: number) => `${Math.floor(hours)}:${String(Math.round((hours % 1) * 60)).padStart(2, '0')}`
const LEGEND = ['Present', 'Present On Holiday', 'Late', 'Early', 'Absent', 'Missing Attendance', 'Leave', 'Holiday']
const MODES = ['Total Worked Hours', 'Worked Between Shifts']
const SLOT = 160  // px, the height of the bar area (style.css .hours-slot)
const LABELS = 36  // px, the day labels under the bars (style.css .hours-col span)
const TIP_HALF = 100  // half the width of the hover card, so it stays inside the chart at either end
const TIP_HEIGHT = 148  // approx. height of the hover card with all lines — keep it inside the plot so the sticky nav never covers it
const PLOT_HEIGHT = SLOT + LABELS
/** The bar of a day as a share of the axis: a day with no hours still shows a small bar, and Absent or Missing Attendance a clearly visible one. */
const barHeight = (day: Day, hours: number, axisTop: number) => (day.status ? Math.max(hours > 0 ? Math.min(100, (hours / axisTop) * 100) : 0, day.status === 'Absent' || day.status.startsWith('Missing') ? 14 : 3) : 0)
const initials = (name: string) => name.split(/\s+/).slice(0, 2).map((part) => part[0]?.toUpperCase() ?? '').join('')
const monthKey = (at: Date) => `${at.getFullYear()}-${String(at.getMonth() + 1).padStart(2, '0')}`

/** The last twelve months as dropdown choices: the first two are named as in the reference ("Current Month", "Previous Month"). A month is the pay cycle that ends in it (26 Sep - 25 Oct is October). */
function monthChoices(cycleStart = 1): { key: string; label: string }[] {
  const now = new Date()
  const ahead = cycleStart > 1 && now.getDate() >= cycleStart ? 1 : 0  // from the 26th on, today is in the next month's cycle
  return Array.from({ length: 12 }, (_, back) => {
    const at = new Date(now.getFullYear(), now.getMonth() + ahead - back, 1)
    const name = at.toLocaleDateString('en-GB', { month: 'short', year: 'numeric' })
    return { key: monthKey(at), label: back === 0 ? `Current Month (${name})` : back === 1 ? `Previous Month (${name})` : name }
  })
}

/** A profile picture scaled down to fit the server's size limit, as a data URL. */
function scaled(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('Could not read the picture.'))
    reader.onload = () => {
      const image = new Image()
      image.onerror = () => reject(new Error('That file is not a picture.'))
      image.onload = () => {
        const canvas = document.createElement('canvas')
        const scale = Math.min(1, 256 / Math.max(image.width, image.height))
        canvas.width = Math.round(image.width * scale)
        canvas.height = Math.round(image.height * scale)
        canvas.getContext('2d')?.drawImage(image, 0, 0, canvas.width, canvas.height)
        resolve(canvas.toDataURL('image/jpeg', 0.8))
      }
      image.src = String(reader.result)
    }
    reader.readAsDataURL(file)
  })
}

function Avatar({ person, large = false }: { person: { name: string; photo?: string } | null; large?: boolean }) {
  return (
    <div className={large ? 'avatar-lg org-avatar-lg' : 'avatar-lg'} aria-hidden="true">
      {person?.photo ? <img src={person.photo} alt="" className="avatar-img" /> : person ? initials(person.name) : '--'}
    </div>
  )
}

/** MY INFO: the employee's details, with the picture changed or cleared. */
function MyInfo({ data, onClose, onChanged }: { data: Ess; onClose: () => void; onChanged: () => void }) {
  const app = useApp()
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const save = async (image: string) => {
    setBusy(true)
    try {
      await api('/dashboard/ess/photo', { method: 'PUT', body: { image } })
      app.notify(image ? 'Profile picture updated.' : 'Profile picture cleared.')
      onChanged()
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not change the picture.', 'bad')
    } finally {
      setBusy(false)
    }
  }
  const choose = async (file: File | undefined) => {
    if (!file) return
    try { await save(await scaled(file)) } catch (failure) { app.notify(failure instanceof Error ? failure.message : 'Could not use that picture.', 'bad') }
  }
  return (
    <Modal title="My Info" onClose={onClose} locked={busy}>
      <div className="myinfo">
        <div className="myinfo-photo">
          <Avatar person={data.employee} large />
          <input ref={input} type="file" accept="image/*" hidden onChange={(event) => { void choose(event.target.files?.[0]); event.currentTarget.value = '' }} />
          <div className="myinfo-actions">
            <Button variant="ghost" size="sm" disabled={busy} onClick={() => input.current?.click()}>Upload Photo</Button>
            <Button variant="ghost" size="sm" disabled={busy || !data.employee?.photo} onClick={() => void save('')}>Clear Photo</Button>
          </div>
        </div>
        <dl className="myinfo-list">{data.info.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value || '--'}</dd></div>)}</dl>
      </div>
    </Modal>
  )
}

/** One poll: the options as buttons while it is open (a vote can be changed), with the share each option has. */
function PollCard({ poll, onVote }: { poll: Poll; onVote: (poll: Poll, option: string) => void }) {
  const total = Object.values(poll.votes).reduce((sum, count) => sum + count, 0)
  return (
    <div className="poll">
      <div className="poll-head"><b>{poll.title}</b><span className={poll.can_vote ? 'ok' : 'muted'}>{poll.can_vote ? `Open · ends ${poll.ends_on || 'when HR closes it'}` : 'Closed'}</span></div>
      {(poll.options ?? []).map((option) => {
        const count = poll.votes[option] ?? 0
        const share = total ? Math.round((count / total) * 100) : 0
        return (
          <button type="button" key={option} className={`poll-option${poll.my_vote === option ? ' mine' : ''}`} disabled={!poll.can_vote} onClick={() => onVote(poll, option)} aria-pressed={poll.my_vote === option}>
            <span className="poll-bar" style={{ width: `${share}%` }} aria-hidden="true" />
            <span className="poll-text">{option}{poll.my_vote === option ? ' ✓' : ''}</span>
            <span className="poll-count">{count} · {share}%</span>
          </button>
        )
      })}
      {poll.options?.length ? null : <p className="muted">This poll has no options to vote on.</p>}
    </div>
  )
}

/** ESS Dashboard: the signed-in employee's own month of attendance, leave, requests, team, payslips, news and polls. */
export function EssDashboard() {
  const app = useApp()
  const separationOn = canOpen(app.account, 'separation', 'ClearanceApproval')
  const payrollOn = canOpen(app.account, 'payroll', 'AdvanceSalary') || canOpen(app.account, 'payroll', 'PayslipApprovals')
  const [nonce, setNonce] = useState(0)
  const [month, setMonth] = useState<string | null>(null)
  const [viewing, setViewing] = useState<string>('')
  const [mode, setMode] = useState(MODES[0])
  const [entryTab, setEntryTab] = useState<'missing' | 'absent'>('missing')
  const [requestTab, setRequestTab] = useState<'mine' | 'approvals'>('mine')
  const [hover, setHover] = useState<{ day: Day; left: number; width: number; lift: number } | null>(null)
  const query = [`n=${nonce}`, month ? `month=${month}` : '', viewing ? `employee_id=${viewing}` : ''].filter(Boolean).join('&')
  const { data, error, loading } = useFetch<Ess>(`/dashboard/ess?${query}`)
  const [news, setNews] = useState<News[]>([])
  const [polls, setPolls] = useState<Poll[] | null>(null)
  const [slip, setSlip] = useState<Payslip | null>(null)
  const [marking, setMarking] = useState(false)
  const [info, setInfo] = useState(false)
  useEffect(() => {
    api<News[]>('/announcements').then(setNews).catch(() => setNews([]))
    api<Poll[]>('/polls').then(setPolls).catch(() => setPolls([]))
  }, [])

  const mark = async () => {
    setMarking(true)
    try {
      const result = await api<{ state: string; time: string }>('/dashboard/ess/mark', { method: 'POST' })
      app.notify(result.state === 'in' ? `Signed in at ${result.time}.` : `Signed out at ${result.time}.`)
      setNonce((value) => value + 1)
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not mark attendance.', 'bad')
    } finally {
      setMarking(false)
    }
  }
  const [asking, setAsking] = useState<number | null>(null)  // the payslip waiting for the password
  const [secret, setSecret] = useState('')
  const [opening, setOpening] = useState(false)
  const [wrong, setWrong] = useState('')
  const openSlip = async () => {
    if (asking === null) return
    setOpening(true)
    setWrong('')
    try {
      const { token } = await api<{ token: string }>(`/payroll/payslips/${asking}/unlock`, { method: 'POST', body: { password: secret } })
      setPayslipToken(asking, token)
      setSlip(await api<Payslip>(`/payroll/payslips/${asking}`))
      setAsking(null)
      setSecret('')
    } catch (failure) { setWrong(failure instanceof ApiError ? failure.message : 'Could not open the payslip.') } finally { setOpening(false) }
  }
  const vote = async (poll: Poll, option: string) => {
    try {
      const updated = await api<Poll>(`/polls/${poll.id}/vote`, { method: 'POST', body: { option } })
      setPolls((current) => (current ?? []).map((item) => (item.id === updated.id ? updated : item)))
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not record your vote.', 'bad')
    }
  }

  const person = data?.employee
  const days = data?.days ?? []
  const hoursOf = (day: Day) => (mode === MODES[1] ? day.shift_hours : day.hours)
  const hoursRecorded = days.some((day) => hoursOf(day) > 0 || ['Absent', 'Leave', 'Half Day Leave', 'Quarter Day Leave', 'Missing Attendance'].includes(day.status))
  const axisTop = Math.min(24, Math.max(2, Math.ceil(Math.max(...days.map(hoursOf), 1) / 2) * 2))  // a day has 24 hours: one wrong punch must not flatten every other bar
  const signed = data?.signed ?? {}
  const today = new Date().toLocaleDateString('en-GB', { weekday: 'long', day: '2-digit', month: 'long', year: 'numeric' })
  const choices = useMemo(() => monthChoices(data?.cycle_start ?? 1), [data?.cycle_start])
  const picker = data && data.people.length > 1 ? (
    <select className="input" aria-label="Employee" value={viewing || String(data.employee?.id ?? '')} onChange={(event) => setViewing(event.target.value === String(data.employee?.id) ? '' : event.target.value)}>
      {data.people.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
    </select>
  ) : null
  const stat = (screen: string) => data?.request_stats.find((row) => row.screen === screen)
  const waiting = (screens: string[]) => (data?.approvals ?? []).filter((row) => screens.includes(row.screen)).reduce((sum, row) => sum + row.count, 0)
  const chosenMonth = month ?? data?.month ?? choices[0].key
  const rows = (data?.missing ?? []).filter((row) => (entryTab === 'missing' ? row[1].startsWith('Missing') : row[1] === 'Absent'))
  const known = days.filter((day) => day.status)
  // The visualization: daily worked and scheduled hours, and the average worked hours of each week of the month.
  const weekAverage = days.map((day, index) => {
    const week = days.filter((other, at) => Math.floor(at / 7) === Math.floor(index / 7) && other.status)
    return day.status && week.length ? +(week.reduce((sum, other) => sum + other.hours, 0) / week.length).toFixed(2) : null
  })

  return (
    <div className="dash">
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="dash-top">
        <section className="card profile">
          <Avatar person={person ?? null} large />
          <h2>{person ? `${person.name} (${person.code})` : app.account?.name ?? ''}</h2>
          <div className="role">{person ? ([person.designation, person.department].filter((part) => part && part !== '--').join(' · ') || 'No designation set') : loading ? <Loading /> : 'No employee record is linked to this login.'}</div>
          {data && person ? <Button variant="ghost" size="sm" onClick={() => setInfo(true)}>MY INFO</Button> : null}
          <div className="profile-foot">
            <div className="bday"><Icon name="cake" />{data?.celebrations.birthdays.length ? `Birthday today: ${data.celebrations.birthdays.join(', ')}` : 'No birthdays today'}</div>
            <div className="anniv"><Icon name="gift" />{data?.celebrations.anniversaries.length ? `Work anniversary: ${data.celebrations.anniversaries.join(', ')}` : 'No work anniversaries today'}</div>
          </div>
        </section>
        <DashCard
          title={data?.is_current === false ? 'ATTENDANCE SUMMARY' : 'ATTENDANCE SUMMARY · THIS MONTH'}
          extra={(
            <>
              {picker}
              <select className="input" aria-label="Month" value={chosenMonth} onChange={(event) => setMonth(event.target.value)}>
                {!choices.some((choice) => choice.key === chosenMonth) ? <option value={chosenMonth}>{data?.month_label}</option> : null}
                {choices.map((choice) => <option key={choice.key} value={choice.key}>{choice.label}</option>)}
              </select>
              <select className="input" aria-label="Graph" value={mode} onChange={(event) => setMode(event.target.value)}>{MODES.map((item) => <option key={item}>{item}</option>)}</select>
              <Link className="linkish" to="/attendance/request">Attendance Requests</Link>
            </>
          )}
        >
          <div className="legend">{LEGEND.map((label) => <span key={label}><i className="swatch" style={{ background: STATUS_COLOR[label] }} />{label}</span>)}</div>
          {data?.viewing && data.employee && data.viewing.id !== data.employee.id ? <p className="muted hours-note">Showing {data.viewing.name} ({data.viewing.code}).</p> : null}
          {data?.data_through ? <p className="muted hours-note">Attendance has been loaded up to {displayDate(data.data_through)}; later days show as No Data, not as absences.</p> : null}
          {loading && !data ? <p className="empty"><Loading /></p> : data && data.has_shift === false ? <p className="empty">No Record Found</p> : hoursRecorded ? (
            <div className={`hours-chart${loading ? ' busy' : ''}`} role="img" aria-label="Hours worked on each day of the month">
              <div className="hours-axis" aria-hidden="true">{[axisTop, axisTop / 2, 0].map((tick) => <span key={tick}>{tick % 1 ? tick.toFixed(1) : tick}h</span>)}</div>
              <div className="hours-plot">
                <div className="hours-grid" aria-hidden="true"><i /><i /><i /></div>
                <div className="hours-cols">
                  {days.map((day) => {
                    const hours = hoursOf(day)
                    const height = barHeight(day, hours, axisTop)
                    return (
                      <div className="hours-col" key={day.day} onMouseEnter={(event) => { const box = event.currentTarget.getBoundingClientRect(); const parent = event.currentTarget.parentElement?.getBoundingClientRect(); setHover({ day, left: parent ? box.left - parent.left + box.width / 2 : 0, width: parent?.width ?? 0, lift: SLOT * barHeight(day, hoursOf(day), axisTop) / 100 }) }} onMouseLeave={() => setHover(null)}>
                        <div className="hours-slot">{day.status ? <div className="hours-bar" style={{ height: `${height}%`, background: STATUS_COLOR[day.status] ?? '#cbd3dd' }} /> : <div className="hours-bar nodata" />}</div>
                        <span>{day.day}<small>{day.weekday}</small></span>
                      </div>
                    )
                  })}
                </div>
                {hover ? (() => {
                  const left = Math.min(Math.max(hover.left, TIP_HALF), Math.max(hover.width - TIP_HALF, TIP_HALF))
                  const preferred = LABELS + hover.lift + 10
                  // Tall bars would push the tip under the sticky menu; keep the whole card inside the plot.
                  const maxBottom = Math.max(8, PLOT_HEIGHT - TIP_HEIGHT - 4)
                  const bottom = Math.min(preferred, maxBottom)
                  return (
                    <div className="hours-tip" role="tooltip" style={{ left: `${left}px`, bottom: `${bottom}px`, ['--arrow' as string]: `${hover.left - left}px` }}>
                      <b>{String(hover.day.day).padStart(2, '0')}-{hover.day.month} ({hover.day.weekday})</b>
                      {hover.day.status ? (
                        <>
                          <span>TimeIn : {clock12(hover.day.in)}</span>
                          <span>TimeOut : {clock12(hover.day.out)}</span>
                          <span>BreakHrs : 0:00</span>
                          <span>RemoteHrs : 0:00</span>
                          <span>TotalWorkedHrs : {hhmm(hours0(hover.day, mode))}{hover.day.flags.length ? ` (${hover.day.flags.join(', ')})` : ` (${hover.day.status})`}</span>
                          {hover.day.scheduled ? <span>ScheduledHrs : {hhmm(hover.day.scheduled)}</span> : null}
                        </>
                      ) : <span>No data</span>}
                    </div>
                  )
                })() : null}
              </div>
            </div>
          ) : <p className="empty">No attendance has been recorded for this month yet.</p>}
          <p className="muted hours-month">{data?.month_label ?? ''}</p>
        </DashCard>
      </div>
      <div className="quad">
        <DashCard title="MARK ATTENDANCE">
          <div className="signin">
            <p><b>{today}</b></p>
            <p>In: {clock12(signed.time_in)} &nbsp; Out: {clock12(signed.time_out)}</p>
            {signed.allowed === false ? <p className="muted">Web attendance is not allowed for you.</p> : <Button disabled={marking || !person} onClick={() => void mark()}>{signed.time_in ? 'Sign Out' : 'Sign In'}</Button>}
          </div>
        </DashCard>
        <DashCard title="MISSING / ABSENT ENTRIES" extra={<Segment value={entryTab} options={[['missing', 'Missing Entry'], ['absent', 'Absent Entry']]} onChange={(next) => setEntryTab(next as 'missing' | 'absent')} />}>
          <div className="card-body scroll">
            <table className="mini-table sticky-head">
              <thead><tr><th>SNo</th><th>Date</th><th>Status</th><th>Request</th></tr></thead>
              <tbody>
                {rows.map((row, index) => (
                  <tr key={row[4]}>
                    <td>{index + 1}</td><td>{row[0]}</td>
                    <td>{entryTab === 'absent' ? 'Absent' : row[2] === '--' ? 'In Missing' : 'Out Missing'}</td>
                    <td>{row[5] ? <span className={row[5] === 'Approved' ? 'ok-text' : 'muted'}>{row[5]}</span> : <Link className="linkish" to={`/attendance/request?add=1&AttendanceDate=${row[4]}&InDate=${row[4]}&OutDate=${row[4]}`}>Apply</Link>}</td>
                  </tr>
                ))}
                {rows.length ? null : <tr><td colSpan={4} className="empty">{loading ? <Loading /> : entryTab === 'missing' ? 'No missing entries' : 'No absent days'}</td></tr>}
              </tbody>
            </table>
          </div>
        </DashCard>
        <DashCard title="LEAVE BALANCE">
          <div className="card-body scroll">
            {(data?.leave ?? []).map(([name, balance]) => <div className="count-row" key={name}><span>{name}</span><b className="bal" title={Number(balance).toFixed(2)}>{Math.floor(Number(balance) + 1e-9)}</b></div>)}
            {data?.leave.length ? null : <p className="empty">{loading ? <Loading /> : 'No leave quota yet'}</p>}
          </div>
        </DashCard>
        <DashCard title="REQUESTS AND APPROVALS" extra={<Segment value={requestTab} options={[['mine', 'My Requests'], ['approvals', 'My Approvals']]} onChange={(next) => setRequestTab(next as 'mine' | 'approvals')} />}>
          <div className="card-body scroll">
            {requestTab === 'mine' ? (
              <table className="mini-table sticky-head">
                <thead><tr><th>Type</th><th>Pending</th><th>Approved</th></tr></thead>
                <tbody>
                  {[...MY_REQUESTS, ...(data?.request_stats ?? []).filter((row) => !MY_REQUESTS.some(([screen]) => screen === row.screen)).map((row): [string, string] => [row.screen, REQUEST_LABEL[row.screen] ?? row.screen])].filter(([screen]) => payrollOn || !PAYROLL_SCREENS.has(screen)).map(([screen, label]) => (
                    <tr key={screen}>
                      <td>{REQUEST_HREF[screen] ? <Link className="linkish" to={REQUEST_HREF[screen]}>List of {label}</Link> : `List of ${label}`}</td>
                      <td><span className="count-pill">{stat(screen)?.pending ?? 0}</span></td><td><span className="count-pill">{stat(screen)?.approved ?? 0}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <table className="mini-table sticky-head">
                <thead><tr><th>Type</th><th>Waiting for me</th></tr></thead>
                <tbody>{MY_APPROVALS.filter(([screens]) => (payrollOn || !screens.some((screen) => PAYROLL_SCREENS.has(screen))) && (separationOn || !screens.includes('clearance'))).map(([screens, label]) => <tr key={label}><td>List of {label}</td><td><span className="count-pill">{waiting(screens)}</span></td></tr>)}</tbody>
              </table>
            )}
          </div>
        </DashCard>
      </div>
      <DashCard title="EMPLOYEE ATTENDANCE VISUALIZATION" wide extra={picker}>
        {known.length && data?.has_shift !== false ? (
          <LineChart
            label="Worked hours, scheduled hours and weekly average of the month"
            labels={days.map((day) => String(day.day))}
            series={[
              { name: 'Total Scheduled Hours', color: '#D97706', dashed: true, values: days.map((day) => (day.status ? day.scheduled : null)) },
              { name: 'Total Work Hours', color: '#356AE6', values: days.map((day) => (day.status ? hoursOf(day) : null)) },
              { name: 'Average Hours of the Week', color: '#0F9D91', step: true, values: weekAverage },
            ]}
          />
        ) : <p className="empty">{loading ? <Loading /> : data?.has_shift === false ? 'No Record Found' : 'No attendance to draw for this month yet.'}</p>}
        <table className="mini-table week-table">
          <thead><tr><th>Week</th><th>Description</th><th>Scheduled Hours</th><th>Worked Hours</th><th>Average Hours</th></tr></thead>
          <tbody>
            {(data?.has_shift === false ? [] : data?.weeks ?? []).map(([label, scheduled, worked], index) => {
              const workingDays = (data?.days ?? []).filter((day, at) => Math.floor(at / 7) === index && day.scheduled > 0).length
              return <tr key={label}><td>{label.replace(/^1st/, 'First').replace(/^2nd/, 'Second').replace(/^3rd/, 'Third').replace(/^4th/, 'Fourth').replace(/^5th/, 'Fifth')}</td><td>Working Hours</td><td>{clock(scheduled)}</td><td>{clock(worked)}</td><td>{clock(workingDays ? worked / workingDays : 0)}</td></tr>
            })}
            {data?.weeks.length && data.has_shift !== false ? null : <tr><td colSpan={5} className="empty">{loading ? <Loading /> : data?.has_shift === false ? 'No Record Found' : 'No weeks to show'}</td></tr>}
          </tbody>
        </table>
      </DashCard>
      <div className="triple">
        <DashCard title="ATTENDANCE SUMMARY">
          <div className="card-body scroll">{(data?.summary ?? []).map(([label, value]) => <div className="count-row" key={label}><span>{label}</span><b>{value}</b></div>)}{data ? null : <p className="empty"><Loading /></p>}</div>
        </DashCard>
        <DashCard title="TEAM MANAGEMENT">
          <div className="card-body scroll">
            <h4 className="team-head">My Manager</h4>
            {data?.team.manager ? <TeamRow person={data.team.manager} /> : <p className="empty">{loading ? <Loading /> : 'No manager is set for you.'}</p>}
            <h4 className="team-head">My Team ({data?.team.members.length ?? 0})</h4>
            {(data?.team.members ?? []).map((member) => <TeamRow key={member.id} person={member} />)}
            {data && !data.team.members.length ? <p className="empty">Nobody reports to you.</p> : null}
          </div>
        </DashCard>
        <DashCard title="MY PAYSLIPS" extra={<Link className="linkish" to="/payroll/PayslipApprovals">All payslips</Link>}>
          <div className="card-body scroll">
            {(data?.payslips ?? []).map(([id, period]) => (
              <div className="count-row" key={id}><span>{period}</span><button type="button" className="linkish" onClick={() => { setSecret(''); setWrong(''); setAsking(id) }}>View</button></div>
            ))}
            {data?.payslips.length ? null : <p className="empty">{loading ? <Loading /> : 'No approved payslips yet'}</p>}
          </div>
        </DashCard>
      </div>
      <div className="split2">
        <DashCard title="NEWS / ANNOUNCEMENTS">
          <div className="card-body scroll">
            {news.map((item) => <div className="count-row" key={item.id}><span><b>{item.title}</b><br /><span className="muted">{item.kind} · {item.start_date} to {item.end_date}</span></span></div>)}
            {news.length ? null : <p className="empty">No announcements</p>}
          </div>
        </DashCard>
        <DashCard title="POLLS">
          <div className="card-body scroll">
            {(polls ?? []).map((poll) => <PollCard key={poll.id} poll={poll} onVote={(item, option) => void vote(item, option)} />)}
            {polls === null ? <p className="empty"><Loading /></p> : polls.length ? null : <p className="empty">No polls</p>}
          </div>
        </DashCard>
      </div>
      {asking !== null ? (
        <Modal title="Enter your password" onClose={() => { setAsking(null); setSecret('') }} locked={opening}>
          <form className="pw-ask" onSubmit={(event) => { event.preventDefault(); void openSlip() }}>
            <p className="muted">Your payslip is private. Type your password to view it.</p>
            <label className="field"><span>Password</span><PasswordInput value={secret} autoFocus autoComplete="current-password" onChange={(event) => setSecret(event.target.value)} /></label>
            {wrong ? <p className="form-error" role="alert">{wrong}</p> : null}
            <div className="pw-ask-actions"><Button type="submit" disabled={opening || !secret}>{opening ? 'Checking…' : 'View Payslip'}</Button></div>
          </form>
        </Modal>
      ) : null}
      {slip ? <PayslipView slip={slip} onClose={() => setSlip(null)} /> : null}
      {info && data ? <MyInfo data={data} onClose={() => setInfo(false)} onChanged={() => setNonce((value) => value + 1)} /> : null}
    </div>
  )
}

function TeamRow({ person }: { person: Person }) {
  return (
    <div className="team-row">
      <div className="avatar-sm" aria-hidden="true">{initials(person.name)}</div>
      <span><b>{person.name}</b> <span className="muted">({person.code})</span><br /><span className="muted">{[person.designation, person.department].filter(Boolean).join(' · ') || '--'}</span></span>
    </div>
  )
}
