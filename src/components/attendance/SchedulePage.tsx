import { useCallback, useEffect, useState } from 'react'
import { api, downloadFile } from '../../lib/api'
import { daysInMonth, MONTHS, query, type Schedule } from '../../lib/attendance'
import { clock12, formatStamp } from '../../lib/dates'
import { useApp } from '../../state/AppProvider'
import type { Employee } from '../../types'
import { Bookmark } from '../lists/CatalogTable'
import { MenuButton, RecordMenu } from '../lists/RecordMenu'
import { Button } from '../ui/Button'
import { countOn, FilterToggle, SelectedCount } from '../ui/Feedback'
import { Icon } from '../ui/Icon'
import { Modal } from '../ui/Modal'
import { MultiSelect } from '../ui/MultiSelect'
import { Panel } from '../ui/Panel'
import { failureText, GridUpload, OrgFilters, orgQuery, Pager, type Extra, type Values } from './Shared'
import { Loading } from '../ui/Loading'

type ShiftInfo = { name: string; code: string; start: string; end: string; active: boolean; overnight: boolean; breakFrom: string; breakTo: string }
const OFF = 'OFF'
const YEARS = Array.from({ length: 5 }, (_, at) => new Date().getFullYear() - 2 + at)

function useShifts() {
  const [shifts, setShifts] = useState<ShiftInfo[]>([])
  useEffect(() => {
    api<{ items: { cells: string[]; status: string }[] }>('/records/catalog-shift?size=200')
      .then((page) => setShifts(page.items.map((row) => ({ name: row.cells[0], code: row.cells[1], start: row.cells[2], end: row.cells[3], overnight: row.cells[7] === 'Yes', breakFrom: row.cells[8] === 'Yes' ? row.cells[9] ?? '' : '', breakTo: row.cells[8] === 'Yes' ? row.cells[10] ?? '' : '', active: row.status !== 'Inactive' })).filter((item) => item.active)))
      .catch(() => setShifts([]))
  }, [])
  return shifts
}

/** Weeks of a month as day-number ranges: 1-7, 8-14, ... */
const weeksOf = (year: number, month: number) => {
  const last = daysInMonth(year, month)
  return Array.from({ length: Math.ceil(last / 7) }, (_, at) => [at * 7 + 1, Math.min(last, at * 7 + 7)] as const)
}

/** "Which Shift would you like to assign to this day?" */
function ShiftPicker({ shifts, current, onPick, onClose }: { shifts: ShiftInfo[]; current: string; onPick: (shift: string | null, sameWeekday: boolean) => void; onClose: () => void }) {
  const [choice, setChoice] = useState(current)
  return (
    <Modal title="Which Shift would you like to assign to this day?" wide onClose={onClose}>
      <div className="table-wrap">
        <table className="wide">
          <thead><tr><th /><th>Shift Code</th><th>Shift Name</th><th>Start Time</th><th>End Time</th><th>Grace Time</th><th>Active</th><th>Multiple Day Shift</th></tr></thead>
          <tbody>
            {[{ name: OFF, code: OFF, start: '--', end: '--', overnight: false, active: true, breakFrom: '', breakTo: '' }, ...shifts].map((shift) => (
              <tr key={shift.name} className={choice === shift.name ? 'marked' : undefined} onClick={() => setChoice(shift.name)}>
                <td><input type="radio" name="shift" aria-label={shift.name} checked={choice === shift.name} onChange={() => setChoice(shift.name)} /></td>
                <td>{shift.code}</td><td>{shift.name}</td><td>{clock(shift.start)}</td><td>{clock(shift.end)}</td><td>{shift.name === OFF ? '--' : NO_TIME}</td>
                <td>{shift.active ? <span className="ok"><Icon name="check" /></span> : ''}</td><td>{shift.overnight ? <span className="ok"><Icon name="check" /></span> : ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="filter-actions">
        <Button variant="ghost" onClick={onClose}>Skip &amp; Finish</Button>
        <Button disabled={!choice} onClick={() => onPick(choice, false)}>Assign &amp; Finish</Button>
        <Button variant="ghost" disabled={!choice} title="Assign to this weekday for the rest of the month" onClick={() => onPick(choice, true)}>Update &amp; Finish</Button>
      </div>
    </Modal>
  )
}

const NO_TIME = '00:00:00'
/** "20:00" as "08:00:00 PM", the way FlowHCM shows a shift time. */
const clock = (value: string) => (value ? clock12(value).replace(/ (AM|PM)$/, ':00 $1') : value)
const MIDNIGHT = '12:00:00 AM'
const slashDate = (date: Date) => `${date.getFullYear()}/${date.getMonth() + 1}/${date.getDate()}`

/** Add / edit one schedule: name, month, a shift per day (week by week), then the employees on it. */
function ScheduleEditor({ editing, year, month, onClose, onSaved }: { editing: Schedule | null; year: number; month: number; onClose: () => void; onSaved: () => void }) {
  const app = useApp()
  const shifts = useShifts()
  const [name, setName] = useState(editing?.name ?? '')
  const [when, setWhen] = useState({ year: editing?.year ?? year, month: editing?.month ?? month })
  const [days, setDays] = useState<Record<string, string>>(editing?.days ?? {})
  const [week, setWeek] = useState(0)
  const [picking, setPicking] = useState<number | null>(null)
  const [step, setStep] = useState<'days' | 'employees'>('days')
  const [savedId, setSavedId] = useState<number | null>(editing?.id ?? null)
  const [members, setMembers] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const weeks = weeksOf(when.year, when.month)
  const label = (employee: Employee) => `${employee.name} (${employee.code})`
  const active = app.employees.filter((item) => item.accountStatus === 'Active')

  useEffect(() => {
    if (!savedId) return
    api<number[]>(`/schedules/${savedId}/employees`).then((ids) => setMembers(active.filter((item) => ids.includes(Number(item.id))).map(label))).catch(() => setMembers([]))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [savedId])

  const pick = (day: number, shift: string | null, sameWeekday: boolean) => {
    setDays((current) => {
      const next = { ...current }
      const targets = sameWeekday ? Array.from({ length: daysInMonth(when.year, when.month) }, (_, at) => at + 1).filter((other) => other >= day && (other - day) % 7 === 0) : [day]
      targets.forEach((target) => { if (shift) next[String(target)] = shift; else delete next[String(target)] })
      return next
    })
    setPicking(null)
  }

  /** Give one shift to every day of the week on screen (the days of the week that exist in this month). */
  const copyToWeek = (shift: string) => {
    const [from, to] = weeks[Math.min(week, weeks.length - 1)] ?? [1, 7]
    setDays((current) => {
      const next = { ...current }
      for (let day = from; day <= to; day += 1) next[String(day)] = shift
      return next
    })
    setPicking(null)
  }

  /** Saves the schedule with every day entered so far (the first save creates it); returns it, or null when it could not be saved. */
  const persist = async (): Promise<Schedule | null> => {
    if (!name.trim()) { app.notify('Schedule Name is required.', 'bad'); return null }
    setBusy(true)
    try {
      const body = { name: name.trim(), year: when.year, month: when.month, days }
      const saved = savedId ? await api<Schedule>(`/schedules/${savedId}`, { method: 'PUT', body }) : await api<Schedule>('/schedules', { method: 'POST', body })
      setSavedId(saved.id)
      return saved
    } catch (failure) {
      app.notify(failureText(failure, 'Could not save the schedule.'), 'bad')
      return null
    } finally {
      setBusy(false)
    }
  }

  const saveDays = async () => {
    if (await persist()) {
      setStep('employees')
      app.notify('Schedule saved. Choose the employees on it.')
    }
  }

  /** Save Week: keeps the work of the weeks done so far without leaving the days. */
  const saveWeek = async () => {
    if (await persist()) app.notify('Schedule saved with every week entered so far.')
  }

  const saveEmployees = async () => {
    setBusy(true)
    try {
      const ids = active.filter((item) => members.includes(label(item))).map((item) => Number(item.id))
      await api(`/schedules/${savedId}/employees`, { method: 'PUT', body: { employee_ids: ids } })
      app.notify(`${ids.length} employee(s) on ${name.trim()}.`)
      onSaved()
    } catch (failure) {
      app.notify(failureText(failure, 'Could not save the employees.'), 'bad')
    } finally {
      setBusy(false)
    }
  }

  /** The shifts of the week on screen repeat on the same weekdays of every later week of the month. */
  const copyWeekOn = async () => {
    const [from, to] = weeks[Math.min(week, weeks.length - 1)] ?? [1, 7]
    const week1 = Array.from({ length: to - from + 1 }, (_, at) => from + at).filter((day) => days[String(day)])
    if (!week1.length) return
    if (!await app.confirm({ title: 'Copy week', message: `Repeat the shifts of ${MONTHS[when.month - 1]} ${from} - ${to} on the same weekdays of the rest of the month?`, confirmLabel: 'Copy' })) return
    setDays((current) => {
      const next = { ...current }
      const last = daysInMonth(when.year, when.month)
      for (const day of week1) for (let other = day + 7; other <= last; other += 7) next[String(other)] = current[String(day)]
      return next
    })
  }

  const [first, last] = weeks[Math.min(week, weeks.length - 1)] ?? [1, 7]
  return (
    <Panel title="Schedule" extra={<button type="button" className="link-btn" onClick={onClose}>&laquo; Back</button>}>
      <div className="schedule-bar">
        <input className="input name" aria-label="Schedule Name" placeholder="Enter Schedule Name" value={name} onChange={(event) => setName(event.target.value)} />
        <select className="input" aria-label="Year" value={when.year} disabled={Boolean(savedId)} onChange={(event) => setWhen({ ...when, year: Number(event.target.value) })}>{YEARS.map((item) => <option key={item}>{item}</option>)}</select>
        <select className="input" aria-label="Month" value={when.month} disabled={Boolean(savedId)} onChange={(event) => { setWhen({ ...when, month: Number(event.target.value) }); setWeek(0) }}>{MONTHS.map((item, at) => <option key={item} value={at + 1}>{item}</option>)}</select>
        {step === 'days' ? weeks.map(([from, to], at) => (
          <button key={from} type="button" className={week === at ? 'btn' : 'btn ghost'} onClick={() => setWeek(at)}>{MONTHS[when.month - 1].slice(0, 3)}{from} - {to}</button>
        )) : null}
        {step === 'days' ? <button type="button" className="btn ghost" disabled={!Object.keys(days).length} title="Repeat this week on the rest of the month" onClick={() => void copyWeekOn()}><Icon name="copy" /> Copy</button> : null}
      </div>
      {step === 'days' ? (
        <>
          <div className="week-grid">
            {Array.from({ length: last - first + 1 }, (_, at) => first + at).map((day) => {
              const shift = days[String(day)] ?? ''
              const info = shifts.find((item) => item.name === shift)
              const date = new Date(when.year, when.month - 1, day)
              const ends = new Date(when.year, when.month - 1, day + (info?.overnight ? 1 : 0))
              return (
                <div key={day} className="day-col">
                  <h5>{date.toLocaleDateString('en-GB', { weekday: 'short' })} - {day}{MONTHS[when.month - 1]}</h5>
                  <div className={shift === OFF ? 'day-card off' : 'day-card'}>
                    <div className="card-icons">
                      <button type="button" className="icon-link" aria-label="Copy to the whole week" title="Give this shift to every day of this week" disabled={!shift} onClick={() => copyToWeek(shift)}><Icon name="copy" /></button>
                      <button type="button" className="icon-link bad" aria-label="Remove shift" title="Remove this day's shift" disabled={!shift} onClick={() => pick(day, null, false)}><Icon name="x" /></button>
                    </div>
                    {shift ? <span className="shift-name">{info ? `${info.name} (${info.code})` : shift}</span> : null}
                    {info ? (
                      <>
                        <span className="muted">{slashDate(date)} - {slashDate(ends)}</span>
                        <span className="muted">{clock(info.start)} - {clock(info.end)}</span>
                        <span><b className="bad">Grace Time:</b> {NO_TIME}</span>
                        <span><b className="bad">Break:</b> {clock(info.breakFrom) || MIDNIGHT} - {clock(info.breakTo) || MIDNIGHT}</span>
                      </>
                    ) : null}
                  </div>
                  <button type="button" className="day-add" onClick={() => setPicking(day)}><Icon name="plus" /> Add New Shift</button>
                </div>
              )
            })}
          </div>
          <div className="filter-actions">
            {week < weeks.length - 1 ? <Button onClick={() => setWeek(week + 1)}>Next &rarr;</Button> : <Button disabled={busy} onClick={() => void saveDays()}>{busy ? 'Saving…' : 'Next →'}</Button>}
            {week > 0 ? <Button variant="ghost" onClick={() => setWeek(week - 1)}>&larr; Previous</Button> : null}
            <Button variant="ghost" disabled={busy} title="Save the schedule now with the weeks entered so far" onClick={() => void saveWeek()}>Save Week</Button>
          </div>
        </>
      ) : (
        <>
          <p className="muted">Employees on this schedule for {MONTHS[when.month - 1]} {when.year}. An employee chosen here leaves any other schedule of that month.</p>
          <div className="field"><span>Employees</span><MultiSelect label="Employees" value={members} options={active.map(label).sort((a, b) => a.localeCompare(b))} onChange={setMembers} placeholder="Select employees" /></div>
          <div className="filter-actions">
            <Button variant="ghost" onClick={() => setStep('days')}>&larr; Back to days</Button>
            <Button disabled={busy} onClick={() => void saveEmployees()}>{busy ? 'Saving…' : 'Save'}</Button>
          </div>
        </>
      )}
      {picking !== null ? <ShiftPicker shifts={shifts} current={days[String(picking)] ?? ''} onClose={() => setPicking(null)} onPick={(shift, same) => pick(picking, shift, same)} /> : null}
    </Panel>
  )
}

/** "Change Schedule <Month Year>": move chosen employees onto one schedule of the month. */
function ChangeSchedule({ schedules, year, month, onClose, onDone }: { schedules: Schedule[]; year: number; month: number; onClose: () => void; onDone: () => void }) {
  const app = useApp()
  const usable = schedules.filter((item) => item.id !== null)
  const [target, setTarget] = useState(usable[0]?.id ?? 0)
  const [people, setPeople] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const active = app.employees.filter((item) => item.accountStatus === 'Active')
  const label = (employee: Employee) => `${employee.name} (${employee.code})`
  const save = async () => {
    if (!target || !people.length) { app.notify('Choose a schedule and at least one employee.', 'bad'); return }
    setBusy(true)
    try {
      const current = await api<number[]>(`/schedules/${target}/employees`)
      const added = active.filter((item) => people.includes(label(item))).map((item) => Number(item.id))
      await api(`/schedules/${target}/employees`, { method: 'PUT', body: { employee_ids: [...new Set([...current, ...added])] } })
      app.notify(`${added.length} employee(s) moved.`)
      onDone()
    } catch (failure) {
      app.notify(failureText(failure, 'Could not change the schedule.'), 'bad')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title={`Change Schedule ${MONTHS[month - 1]} ${year}`} onClose={onClose}>
      {usable.length ? (
        <>
          <label className="field"><span>Schedule</span><select className="input" value={target} onChange={(event) => setTarget(Number(event.target.value))}>{usable.map((item) => <option key={item.id} value={item.id ?? 0}>{item.name}</option>)}</select></label>
          <div className="field"><span>Employees</span><MultiSelect label="Employees" value={people} options={active.map(label)} onChange={setPeople} placeholder="Select employees" /></div>
          <div className="filter-actions"><Button disabled={busy} onClick={() => void save()}>Save</Button></div>
        </>
      ) : <p className="muted">Add a schedule for this month first.</p>}
    </Modal>
  )
}

type RosterPerson = { id: number; code: string; name: string; designation: string; department: string }

/** The popup under a schedule's Employees count: who is on it, and the unscheduled employees to put on it with Set Shift. */
function Roster({ schedule, onClose, onDone }: { schedule: Schedule; onClose: () => void; onDone: () => void }) {
  const app = useApp()
  const [roster, setRoster] = useState<{ members: RosterPerson[]; unscheduled: RosterPerson[] } | null>(null)
  const [picked, setPicked] = useState<Record<number, boolean>>({})
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [more, setMore] = useState<Record<string, boolean>>({})  // "YYYY-MM" months that get the same shift as well
  const later = Array.from({ length: 11 }, (_, at) => { const index = schedule.year * 12 + schedule.month + at; return { key: `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, '0')}`, label: `${MONTHS[index % 12].slice(0, 3)} ${Math.floor(index / 12)}` } })
  const alsoCount = later.filter((item) => more[item.key]).length
  const when = `year=${schedule.year}&month=${schedule.month}&name=${encodeURIComponent(schedule.name)}`
  const load = useCallback(() => {
    api<{ members: RosterPerson[]; unscheduled: RosterPerson[] }>(`/schedules/roster?${when}`)
      .then(setRoster).catch((failure) => { setRoster({ members: [], unscheduled: [] }); app.notify(failureText(failure, 'Could not load the employees.'), 'bad') })
  }, [when, app.notify])
  useEffect(() => { load() }, [load])

  const needle = text.trim().toLowerCase()
  const shown = (roster?.unscheduled ?? []).filter((item) => !needle || `${item.name} ${item.code}`.toLowerCase().includes(needle))
  const chosen = (roster?.unscheduled ?? []).filter((item) => picked[item.id])
  const setShift = async () => {
    if (!chosen.length) { app.notify('Select at least one unscheduled employee.', 'bad'); return }
    setBusy(true)
    try {
      const also = later.filter((item) => more[item.key])
      const result = await api<{ saved: number; also: { month: string; saved: number }[]; missing: string[] }>('/schedules/roster', { method: 'POST', body: { year: schedule.year, month: schedule.month, name: schedule.name, employee_ids: chosen.map((item) => item.id), also_months: also.map((item) => item.key) } })
      const labelOf = (key: string) => later.find((item) => item.key === key)?.label ?? key
      const parts = [`${result.saved} employee(s) set on ${schedule.name}`, ...result.also.map((item) => `${labelOf(item.month)}: ${item.saved}`)]
      app.notify(`${parts.join('; ')}.`)
      if (result.missing.length) app.notify(`${schedule.name} is not created for ${result.missing.map(labelOf).join(', ')}, so nobody was set there.`, 'bad')
      setPicked({})
      setMore({})
      load()
      onDone()
    } catch (failure) {
      app.notify(failureText(failure, 'Could not set the shift.'), 'bad')
    } finally {
      setBusy(false)
    }
  }
  const leaving = (roster?.members ?? []).filter((item) => picked[item.id])
  const unschedule = async () => {
    if (!leaving.length) { app.notify('Select at least one employee to unschedule.', 'bad'); return }
    if (!await app.confirm({ title: 'Unschedule employees', message: `Take ${leaving.length} employee(s) off ${schedule.name} for ${MONTHS[schedule.month - 1]} ${schedule.year}? They will have no shift until they are scheduled again.`, confirmLabel: 'Unschedule' })) return
    setBusy(true)
    try {
      const result = await api<{ removed: number }>('/schedules/roster/unschedule', { method: 'POST', body: { year: schedule.year, month: schedule.month, name: schedule.name, employee_ids: leaving.map((item) => item.id) } })
      app.notify(`${result.removed} employee(s) unscheduled.`)
      setPicked({})
      load()
      onDone()
    } catch (failure) {
      app.notify(failureText(failure, 'Could not unschedule.'), 'bad')
    } finally {
      setBusy(false)
    }
  }
  const table = (people: RosterPerson[]) => (
    <div className="roster-list">
      <table className="wide">
        <thead><tr><th><input type="checkbox" aria-label="Select all" disabled={!people.length} checked={people.length > 0 && people.every((item) => picked[item.id])} onChange={(event) => setPicked((current) => ({ ...current, ...Object.fromEntries(people.map((item) => [item.id, event.target.checked])) }))} /></th><th>S#</th><th>Code</th><th>Name</th><th>Designation</th><th>Department</th></tr></thead>
        <tbody>
          {people.map((item, index) => (
            <tr key={item.id}>
              <td><input type="checkbox" aria-label={`Select ${item.name}`} checked={Boolean(picked[item.id])} onChange={(event) => setPicked({ ...picked, [item.id]: event.target.checked })} /></td>
              <td>{index + 1}</td><td className="roster-code">{item.code}</td><td>{item.name}</td><td>{item.designation || '--'}</td><td>{item.department || '--'}</td>
            </tr>
          ))}
          {people.length ? null : <tr><td colSpan={6} className="empty">{roster ? 'No Record Found' : <Loading />}</td></tr>}
        </tbody>
      </table>
    </div>
  )
  return (
    <Modal title={`${schedule.name} - ${MONTHS[schedule.month - 1]} ${schedule.year}`} wide locked={busy} onClose={onClose}>
      <div className="roster">
        <h3>Employees on this shift ({roster?.members.length ?? 0})</h3>
        {table(roster?.members ?? [])}
        <div className="roster-head">
          <h3>Unscheduled Employees ({roster?.unscheduled.length ?? 0})</h3>
          <input className="input" aria-label="Search unscheduled employees" placeholder="Search name or code" value={text} onChange={(event) => setText(event.target.value)} />
        </div>
        {table(shown)}
        <div className="roster-months">
          <div className="roster-months-head">
            <div>
              <b>Also set this shift for more months</b>
              <p>The people you tick above go on <i>{schedule.name}</i> in every month you choose here, where that shift exists. Anyone already scheduled in a month is left as they are.</p>
            </div>
            <div className="roster-months-tools">
              <button type="button" className="link-btn" onClick={() => setMore(Object.fromEntries(later.slice(0, 3).map((item) => [item.key, true])))}>Next 3 months</button>
              <button type="button" className="link-btn" onClick={() => setMore(Object.fromEntries(later.map((item) => [item.key, true])))}>All</button>
              <button type="button" className="link-btn" disabled={!alsoCount} onClick={() => setMore({})}>Clear</button>
            </div>
          </div>
          <div className="roster-month-grid">
            {later.map((item) => (
              <button key={item.key} type="button" className={`roster-month${more[item.key] ? ' on' : ''}`} aria-pressed={Boolean(more[item.key])} onClick={() => setMore({ ...more, [item.key]: !more[item.key] })}>
                <span className="roster-month-box" aria-hidden="true">{more[item.key] ? '✓' : ''}</span>{item.label}
              </button>
            ))}
          </div>
          <p className="roster-months-note">{alsoCount ? `${alsoCount} more month${alsoCount === 1 ? '' : 's'} selected besides ${MONTHS[schedule.month - 1]} ${schedule.year}.` : `Only ${MONTHS[schedule.month - 1]} ${schedule.year} is set unless you choose more months.`}</p>
        </div>
        <div className="filter-actions">
          <Button disabled={busy || !chosen.length} onClick={() => void setShift()}>{busy ? 'Saving…' : `Set Shift${chosen.length ? ` (${chosen.length}${alsoCount ? ` · ${alsoCount + 1} months` : ''})` : ''}`}</Button>
          <Button variant="ghost" disabled={busy || !leaving.length} onClick={() => void unschedule()}>{`Unschedule${leaving.length ? ` (${leaving.length})` : ''}`}</Button>
        </div>
      </div>
    </Modal>
  )
}

const filterExtras: Extra[] = [
  { key: 'name', label: 'Schedule Name', type: 'text', placeholder: 'Type something' },
  { key: 'year', label: 'Year', type: 'select', options: Array.from({ length: 5 }, (_, at) => String(new Date().getFullYear() - 2 + at)), initial: String(new Date().getFullYear()) },
  { key: 'month', label: 'Month', type: 'select', options: MONTHS, initial: MONTHS[new Date().getMonth()] },
  { key: 'flag', label: 'Flag', type: 'select', options: ['Mark', 'UnMark'], all: '--ALL--' },
]

export function SchedulePage() {
  const app = useApp()
  const now = new Date()
  const [open, setOpen] = useState(true)
  const [applied, setApplied] = useState<{ name: string; year: number; month: number; flag: string; org: Values }>({ name: '', year: now.getFullYear(), month: now.getMonth() + 1, flag: '--ALL--', org: {} })
  const [rows, setRows] = useState<Schedule[] | null>(null)
  const [marks, setMarks] = useState<Record<string, boolean>>({})
  const [ticked, setTicked] = useState<Record<string, boolean>>({})
  const [size, setSize] = useState(10)
  const [page, setPage] = useState(1)
  const [editing, setEditing] = useState<{ schedule: Schedule | null } | null>(null)
  const [modal, setModal] = useState<'upload' | 'change' | null>(null)
  const [roster, setRoster] = useState<Schedule | null>(null)

  const reload = useCallback(() => {
    api<Schedule[]>(`/schedules?${query({ year: applied.year, month: applied.month, name: applied.name })}&${orgQuery(applied.org)}`)
      .then(setRows).catch((failure) => { setRows([]); app.notify(failureText(failure, 'Could not load schedules.'), 'bad') })
  }, [applied, app.notify])
  useEffect(() => { reload() }, [reload])

  const monthLabel = `${MONTHS[applied.month - 1]} ${applied.year}`
  const next = applied.month === 12 ? { year: applied.year + 1, month: 1 } : { year: applied.year, month: applied.month + 1 }
  const visible = (rows ?? []).filter((row) => applied.flag === '--ALL--' || (applied.flag === 'Mark') === Boolean(marks[row.name]))
  const at = Math.min(page, Math.max(1, Math.ceil(visible.length / size)))
  const shownRows = visible.slice((at - 1) * size, at * size)

  const copy = async () => {
    if (!await app.confirm({ title: 'Copy schedules', message: `Copy the ${monthLabel} schedules (and their employees) to ${MONTHS[next.month - 1]} ${next.year}?`, confirmLabel: 'Copy' })) return
    try {
      const result = await api<{ schedules: number; employees: number }>('/schedules/copy', { method: 'POST', body: { from_year: applied.year, from_month: applied.month, to_year: next.year, to_month: next.month } })
      app.notify(`${result.schedules} schedule(s) and ${result.employees} assignment(s) copied to ${MONTHS[next.month - 1]} ${next.year}.`)
    } catch (failure) {
      app.notify(failureText(failure, 'Could not copy the schedules.'), 'bad')
    }
  }
  const remove = async (row: Schedule) => {
    app.patch({ rowMenu: null })
    if (!row.id || !await app.confirm({ title: 'Delete schedule', message: `Delete schedule ${row.name}? Its employees become unscheduled for ${monthLabel}.`, confirmLabel: 'Delete' })) return
    try { await api(`/schedules/${row.id}`, { method: 'DELETE' }); app.notify('Schedule deleted.'); reload() } catch (failure) { app.notify(failureText(failure, 'Could not delete.'), 'bad') }
  }
  const downloadUnscheduled = async () => {
    try {
      await downloadFile(`/schedules/unscheduled/file?year=${applied.year}&month=${applied.month}`, `UnScheduleEmployee-${monthLabel.replace(' ', '-')}.xlsx`)
    } catch (failure) {
      app.notify(failureText(failure, 'Could not list unscheduled employees.'), 'bad')
    }
  }
  const upload = async (table: string[][]) => {
    const header = (table[0] ?? []).map((cell) => cell.replace(/\s+/g, '').toLowerCase())
    const at = (name: string) => header.indexOf(name.toLowerCase())
    if (at('EmployeeCode') < 0 || at('ScheduleName') < 0) throw new Error('The header row must include EmployeeCode and ScheduleName.')
    const body = { year: applied.year, month: applied.month, rows: table.slice(1).map((line) => ({ EmployeeCode: line[at('EmployeeCode')] ?? '', ScheduleName: line[at('ScheduleName')] ?? '' })) }
    const result = await api<{ saved: number; skipped: string[] }>('/schedules/upload', { method: 'POST', body })
    reload()
    return `${result.saved} employee(s) scheduled${result.skipped.length ? `, ${result.skipped.length} skipped (${result.skipped[0]})` : ''}.`
  }

  if (editing) return <ScheduleEditor editing={editing.schedule} year={applied.year} month={applied.month} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); reload() }} />

  return (
    <Panel title="Schedule" extra={<FilterToggle onClick={() => setOpen(!open)} />}>
      {open ? (
        <OrgFilters extras={filterExtras} onApply={(values) => { setPage(1); setApplied({ name: values.name ?? '', year: Number(values.year), month: MONTHS.indexOf(values.month) + 1 || now.getMonth() + 1, flag: values.flag || '--ALL--', org: values }) }} />
      ) : null}
      <div className="table-tools">
        <label className="show-rec">Show<select className="input mini" value={size} onChange={(event) => { setSize(Number(event.target.value)); setPage(1) }}>{[10, 25, 50, 100].map((option) => <option key={option}>{option}</option>)}</select>Records</label>
        <SelectedCount count={countOn(ticked)} />
        <div className="toolbar-btns">
          <Button variant="ghost" onClick={() => setModal('upload')}><Icon name="upload" /> Upload Excel</Button>
          <Button variant="ghost" onClick={() => setModal('change')}>Change Schedule {monthLabel}</Button>
          <Button variant="ghost" onClick={() => void copy()}>Copy {monthLabel}</Button>
          <Button onClick={() => setEditing({ schedule: null })}>+Add New Schedule</Button>
        </div>
      </div>
      <div className="table-wrap">
        <table className="wide">
          <thead><tr><th /><th><input type="checkbox" aria-label="Select all" checked={shownRows.length > 0 && shownRows.every((row) => ticked[row.name])} onChange={(event) => setTicked((current) => ({ ...current, ...Object.fromEntries(shownRows.map((row) => [row.name, event.target.checked])) }))} /></th><th>S#</th><th>Schedule Name</th><th>Year</th><th>Month</th><th>Employees</th><th>Added On</th><th>Modified On</th><th>Action</th></tr></thead>
          <tbody>
            {shownRows.map((row, index) => (
              <tr key={row.id ?? `imported-${row.name}`} className={marks[row.name] ? 'marked' : undefined}>
                <td><Bookmark on={Boolean(marks[row.name])} onClick={() => setMarks({ ...marks, [row.name]: !marks[row.name] })} /></td>
                <td><input type="checkbox" aria-label="Select row" checked={Boolean(ticked[row.name])} onChange={(event) => setTicked({ ...ticked, [row.name]: event.target.checked })} /></td>
                <td>{(at - 1) * size + index + 1}</td>
                <td>{row.name}{row.id === null ? <div className="muted">Imported, no day plan yet</div> : null}</td>
                <td>{row.year}</td><td>{MONTHS[row.month - 1]}</td><td>{row.employees}<div><button type="button" className="link-btn" onClick={() => setRoster(row)}>View / Set Shift</button></div></td>
                <td>{row.created_at ? <>{formatStamp(row.created_at)}<div className="muted">By {row.created_by || '--'}</div></> : '--'}</td>
                <td>{row.modified_by && row.updated_at ? <>{formatStamp(row.updated_at)}<div className="muted">By {row.modified_by}</div></> : '--'}</td>
                <td>
                  <RecordMenu token={`schedule:${row.id ?? row.name}`}>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); setEditing({ schedule: row.id === null ? { ...row, id: null } : row }) }}>{row.id === null ? 'Create Day Plan' : 'Edit'}</MenuButton>
                    {row.id !== null ? <MenuButton onClick={() => void remove(row)}>Delete</MenuButton> : null}
                  </RecordMenu>
                </td>
              </tr>
            ))}
            {visible.length ? null : <tr><td colSpan={10} className="empty">{rows ? 'No Record Found' : <Loading />}</td></tr>}
          </tbody>
        </table>
      </div>
      <Pager page={at} size={size} total={visible.length} onPage={setPage} />
      {modal === 'upload' ? (
        <GridUpload title="Upload UnSchedule Excel" templateKey="unschedule-employee" templateFile="UnScheduleEmployee" onSave={upload} onClose={() => setModal(null)}
          extra={<button type="button" className="link-btn" onClick={() => void downloadUnscheduled()}>Download {MONTHS[applied.month - 1]} UnSchedule Employees</button>} />
      ) : null}
      {roster ? <Roster schedule={roster} onClose={() => setRoster(null)} onDone={reload} /> : null}
      {modal === 'change' && rows ? <ChangeSchedule schedules={rows} year={applied.year} month={applied.month} onClose={() => setModal(null)} onDone={() => { setModal(null); reload() }} /> : null}
    </Panel>
  )
}
