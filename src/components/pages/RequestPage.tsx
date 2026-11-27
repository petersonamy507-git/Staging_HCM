import { MultiFilter } from '../ui/MultiSelect'
import { useLocation } from 'react-router-dom'
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { Employee } from '../../types'
import { distinct } from '../../data/catalog'
import { approvalLabel, specFor, type Field, type Filter, type Source, type Spec } from '../../data/requests'
import { ApiError, api, downloadFile } from '../../lib/api'
import { displayDate, endDateOf, todayIso, toIso } from '../../lib/dates'
import { useRemoteSources } from '../../lib/options'
import { decideRequest, deleteRequest, EFFECTS, flagRequest, listRequests, snapshot, submitRequest, updateRequest, type RequestData, type RequestRow } from '../../lib/requests'
import { canOpen, isHr } from '../../lib/access'
import { useApp } from '../../state/AppProvider'
import { Bookmark } from '../lists/CatalogTable'
import { downloadTemplate, headerKey, readTable, UPLOAD_ACCEPT } from '../../lib/uploads'
import { uploadInfo } from '../../data/uploads'
import { Button, ButtonLink } from '../ui/Button'
import { DataTable } from '../ui/DataTable'
import { countOn, FilterToggle, KeyValue, PageSize, SelectedCount, StatusText } from '../ui/Feedback'
import { Icon } from '../ui/Icon'
import { Modal } from '../ui/Modal'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { Panel } from '../ui/Panel'
import { MenuButton, MenuNote, RecordMenu } from '../lists/RecordMenu'
import { EmployeeForm, type RequestInfo } from './EmployeeForm'
import { dayTimes, listDays, query, type DayRow } from '../../lib/attendance'
import { MultipleShift } from '../attendance/MultipleShift'
import { MultipleOvertime } from '../payroll/MultipleOvertime'
import { Loading } from '../ui/Loading'
import { cleanInput } from '../../lib/inputRules'

/** Options for a select: employee based sources are computed from the loaded employees, the rest come from the API. */
export function useOptionsFor(sources: (Source | undefined)[], employees: Employee[]) {
  const remote = useRemoteSources(sources)
  return useCallback((source: Source | undefined): string[] => {
    if (!source) return []
    if (Array.isArray(source)) return source
    if ('employees' in source) {
      if (source.employees === 'name') return [...new Set(employees.filter((employee) => employee.accountStatus === 'Active').map((employee) => employee.name))].sort((a, b) => a.localeCompare(b))
      // "Name (code)": two people can share a name, and approvals follow the reporting line by code.
      if (source.employees === 'label') return employees.filter((employee) => employee.accountStatus === 'Active').map((employee) => `${employee.name} (${employee.code})`).sort((a, b) => a.localeCompare(b))
      return distinct(employees, source.employees as keyof Employee)
    }
    return remote[JSON.stringify(source)] ?? []
  }, [remote, employees])
}

function addedParts(data: RequestData) {
  const [date = ''] = data.addedOn.split(' ')
  const [, month = '', year = ''] = date.split('-')
  return { month, year }
}

/** The organisation filters of the request lists: several values can be picked ("Karachi|Lahore" is either). */
const MULTI_KEYS = ['country', 'province', 'city', 'area', 'vendor', 'station', 'department', 'sub', 'group', 'employee', 'designation']
const isMulti = (filter: Filter) => filter.type === 'select' && !filter.match && MULTI_KEYS.includes(filter.key)
const oneOf = (chosen: string, actual: string | undefined) => chosen.split('|').includes(actual ?? '')

function matches(row: RequestRow, filters: Record<string, string>, list: Filter[]): boolean {
  const d = row.data
  const snap = d.snap ?? {}
  for (const filter of list) {
    const value = (filters[filter.key] ?? '').trim()
    if (!value || value === filter.all) continue
    if (filter.match) { if (!filter.match(row, value)) return false; continue }
    const lower = value.toLowerCase()
    const has = (text: string | undefined) => (text ?? '').toLowerCase().includes(lower)
    switch (filter.key) {
      case '_type': if (value === 'My Requests' && !row.mine) return false; break
      case '_approval': if (value === 'My Approval' && !row.awaiting_me && !row.can_decide) return false; break
      case '_status': if (row.status !== value) return false; break
      case '_flag': if ((d.flag ?? 'UnMark') !== value) return false; break
      case '_year': if (addedParts(d).year !== value) return false; break
      case '_month': if (addedParts(d).month !== value) return false; break
      case 'employee': if (!oneOf(value, d.employee)) return false; break
      case 'type': if (d.values?.Type !== value) return false; break
      case 'reason': if (d.values?.ResignReason !== value) return false; break
      case 'inactive': if (value === 'Yes' && snap.accountStatus !== 'Inactive') return false; break
      case 'title': if (!has(d.values?.Title)) return false; break
      case 'from': { const at = toIso(d.values?.ResignationDate); if (!at || at < value) return false; break }
      case 'to': { const at = toIso(d.values?.ResignationDate); if (!at || at > value) return false; break }
      case 'code': case 'name': case 'username': case 'cnic': case 'emirates': if (!has(snap[filter.key])) return false; break
      default: if (isMulti(filter) ? !oneOf(value, snap[filter.key]) : snap[filter.key] !== value) return false
    }
  }
  return true
}

const stamp = (date?: string, time?: string) => {
  const day = toIso(date)
  const [hours, minutes] = (time ?? '').split(':').map((part) => Number(part))
  if (!day || Number.isNaN(hours) || Number.isNaN(minutes)) return { date: '', time: '' }
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  const label = `${day.slice(8, 10)}/${months[Number(day.slice(5, 7)) - 1]}/${day.slice(0, 4)}`
  const twelve = hours % 12 === 0 ? 12 : hours % 12
  return { date: label, time: `${String(twelve).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:00 ${hours >= 12 ? 'PM' : 'AM'}` }
}

/** "Attendance Request Comparison": the sign in and out the day had before (red) beside what the request asks for (green). */
function AttendanceComparison({ row, onClose }: { row: RequestRow; onClose: () => void }) {
  const stored = row.data.values ?? {}
  // A request filed before the server kept the previous times: while it is still waiting the day is untouched, so the day itself is the previous data.
  const [found, setFound] = useState<Record<string, string>>({})
  const missing = !stored.PreviousInTime && !stored.PreviousOutTime && row.status === 'Pending' && Boolean(row.data.employeeId && stored.AttendanceDate)
  useEffect(() => {
    if (!missing) return
    let stale = false
    dayTimes(String(row.data.employeeId), stored.AttendanceDate).then((day) => {
      if (stale) return
      const next: Record<string, string> = {}
      if (day.time_in) Object.assign(next, { PreviousInDate: day.date_in || stored.AttendanceDate, PreviousInTime: day.time_in })
      if (day.time_out) Object.assign(next, { PreviousOutDate: day.date_out || endDateOf(day.date_in || stored.AttendanceDate, day.time_in, day.time_out), PreviousOutTime: day.time_out })
      setFound(next)
    }).catch(() => undefined)
    return () => { stale = true }
  }, [missing, row.data.employeeId, stored.AttendanceDate])
  const v = { ...stored, ...found }
  const before = { in: stamp(v.PreviousInDate, v.PreviousInTime), out: stamp(v.PreviousOutDate, v.PreviousOutTime) }
  const now = { in: stamp(v.InDate, v.InTime), out: stamp(v.OutDate, v.OutTime) }
  return (
    <Modal title="Attendance Request Comparison" wide onClose={onClose}>
      <div className="compare">
        <div>
          <h4>Previous Data</h4>
          <table className="mini-table"><thead><tr><th>Status</th><th>Date</th><th>Time</th></tr></thead>
            <tbody>
              <tr className={before.in.date ? 'new' : 'none'}><td>Sign In</td><td>{before.in.date}</td><td>{before.in.time}</td></tr>
              <tr className={before.out.date ? 'new' : 'none'}><td>Sign Out</td><td>{before.out.date}</td><td>{before.out.time}</td></tr>
            </tbody>
          </table>
        </div>
        <div>
          <h4>Current Data</h4>
          <table className="mini-table"><thead><tr><th>Status</th><th>Date</th><th>Time</th></tr></thead>
            <tbody>
              <tr className="new"><td>Sign In</td><td>{now.in.date}</td><td>{now.in.time}</td></tr>
              <tr className="new"><td>Sign Out</td><td>{now.out.date}</td><td>{now.out.time}</td></tr>
            </tbody>
          </table>
        </div>
      </div>
      <h4>Reason</h4>
      <div className="compare-reason">{v.Reason || '--'}</div>
    </Modal>
  )
}

type WorkLine = { project: string; start: string; end: string; from: string; to: string; remarks: string; file: string }
const parseLines = (text?: string): WorkLine[] => { try { const found = JSON.parse(text ?? '[]'); return Array.isArray(found) ? found : [] } catch { return [] } }

export function RequestView({ row, title, onClose }: { row: RequestRow; title: string; onClose: () => void }) {
  const d = row.data
  if (row.screen === 'attendance-request') return <AttendanceComparison row={row} onClose={onClose} />
  const values = Object.entries(d.values ?? {}).filter(([key, value]) => value && key !== 'Lines')
  const lines = row.screen === 'worksheet' ? parseLines(d.values?.Lines) : []
  const generic = row.screen === 'worksheet' ? [] : parseGeneric(d.values?.Lines)
  return (
    <Modal title={title} onClose={onClose}>
      <KeyValue rows={[['Employee', d.employee ?? '--'], ['Code', d.code ?? '--'], ['Status', d.status], ['Added By', d.addedBy], ['Added On', d.addedOn]]} />
      {values.length ? <KeyValue rows={values.map(([key, value]) => [key.replace(/([a-z])([A-Z])/g, '$1 $2'), key.toLowerCase().includes('date') ? displayDate(value) : value])} /> : null}
      {generic.length ? (
        <table className="wide slim">
          <thead><tr><th>S#</th>{Object.keys(generic[0]).map((key) => <th key={key}>{key.charAt(0).toUpperCase() + key.slice(1)}</th>)}</tr></thead>
          <tbody>{generic.map((line, index) => <tr key={index}><td>{index + 1}</td>{Object.keys(generic[0]).map((key) => <td key={key}>{key === 'date' ? displayDate(line[key]) || '--' : line[key] || '--'}</td>)}</tr>)}</tbody>
        </table>
      ) : null}
      {lines.length ? (
        <table className="wide slim">
          <thead><tr><th>S#</th><th>Project</th><th>Start Date</th><th>End Date</th><th>Start Time</th><th>End Time</th><th>Remarks</th><th>File</th></tr></thead>
          <tbody>{lines.map((line, index) => <tr key={index}><td>{index + 1}</td><td>{line.project || '--'}</td><td>{displayDate(line.from) || '--'}</td><td>{displayDate(line.to) || '--'}</td><td>{line.start || '--'}</td><td>{line.end || '--'}</td><td>{line.remarks || '--'}</td><td>{line.file || '--'}</td></tr>)}</tbody>
        </table>
      ) : null}
    </Modal>
  )
}

/** "Approval Routing": who asked, for whom, and each level of the chain with its outcome. */
export function RoutingView({ row, title, onClose }: { row: RequestRow; title: string; onClose: () => void }) {
  const d = row.data
  const route = d.route ?? []
  const steps = d.approvals ?? []
  const lines: [string, string, string, string][] = [[d.addedBy, 'Requested', '-', '-']]
  if (route.length) {
    route.forEach((level, index) => {
      const done = steps.find((step) => step.level === level.level)
      const pending = d.status === 'Pending' && (d.level ?? 0) === index
      lines.push([done?.by ?? level.name, `L${level.level}Approval (${level.title})`, done?.status ?? (pending ? 'Pending' : '-'), done?.remark || '-'])
    })
    steps.filter((step) => step.level === undefined).forEach((step) => lines.push([step.by, step.status, step.status, step.remark || '-']))
  } else {
    steps.forEach((step) => lines.push([step.by, step.by === 'Auto Approved' ? 'Auto Approved' : 'Approval', step.status, step.remark || '-']))
    if (d.status === 'Pending') lines.push(['HR', 'Approval', 'Pending', '-'])
  }
  return (
    <Modal title={`${title} Approval Routing`} onClose={onClose}>
      <KeyValue rows={[['Requested By', d.addedBy], ['Requested For', d.employee ?? d.addedBy]]} />
      <table className="wide">
        <thead><tr><th>Employee Name</th><th>Status</th><th>Action</th><th>Remarks</th></tr></thead>
        <tbody>{lines.map((line, index) => <tr key={index}>{line.map((cell, at) => <td key={at}>{cell}</td>)}</tr>)}</tbody>
      </table>
    </Modal>
  )
}

/** Approve (applying its effect first when this approval closes it), reject or cancel one request. Returns an error message or ''. */
export async function decide(row: RequestRow, decision: 'Approved' | 'Rejected' | 'Cancelled', remark = ''): Promise<string> {
  try {
    if (decision === 'Approved' && row.final_on_approve) await EFFECTS[row.screen]?.(row.data)
    await decideRequest(row.screen, row.id, decision, remark)
    return ''
  } catch (failure) {
    return failure instanceof ApiError || failure instanceof Error ? failure.message : 'Could not complete the action.'
  }
}

export const canDecide = (row: RequestRow) => row.can_decide

/** The list body shared by request screens and approval inboxes. */
function RequestTable({ rows, title, error, size, page, setPage, onAct, onFlag, onDelete, onEdit, extraColumns, showStatus = true, hideAdded = false, emptyText, tail, selection }: {
  emptyText?: string
  /** The ticked rows, kept by the page when it acts on them (Approve Selected); otherwise the table keeps its own. */
  selection?: [Record<string, boolean>, React.Dispatch<React.SetStateAction<Record<string, boolean>>>]
  rows: RequestRow[] | null; title: string; error: string; size: number; page: number; setPage: (page: number) => void
  onAct: (row: RequestRow, decision: 'Approved' | 'Rejected' | 'Cancelled') => void; onFlag: (row: RequestRow) => void; onDelete: (row: RequestRow) => void
  onEdit?: (row: RequestRow) => void
  extraColumns: { label: string; cell: (row: RequestRow) => React.ReactNode; late?: boolean }[]; showStatus?: boolean; hideAdded?: boolean
  /** A column that takes the place of Added On (Payroll Approvals ends with Forwarded On). */
  tail?: { label: string; cell: (row: RequestRow) => React.ReactNode }
}) {
  const app = useApp()
  const [view, setView] = useState<RequestRow | null>(null)
  const [routing, setRouting] = useState<RequestRow | null>(null)
  const own = useState<Record<string, boolean>>({})
  const [checked, setChecked] = selection ?? own
  const list = rows ?? []
  const pages = Math.max(1, Math.ceil(list.length / size))
  const current = Math.min(page, pages)
  const visible = list.slice((current - 1) * size, current * size)
  const keyOf = (row: RequestRow) => `${row.screen}:${row.id}`
  const allChecked = visible.length > 0 && visible.every((row) => checked[keyOf(row)])
  const early = extraColumns.filter((column) => !column.late)
  const late = extraColumns.filter((column) => column.late)  // columns FlowHCM puts after Approvals (the Amount of an advance salary)
  const columns = ['', <input key="all" type="checkbox" aria-label="Select all" checked={allChecked} onChange={(event) => setChecked((current) => ({ ...current, ...Object.fromEntries(visible.map((row) => [keyOf(row), event.target.checked])) }))} />, 'S#', ...early.map((column) => column.label),
    ...(showStatus ? ['Status'] : []), 'Details', 'Approvals', ...late.map((column) => column.label), ...(tail ? [tail.label] : hideAdded ? [] : ['Added On']), 'Action']
  return (
    <>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      {countOn(checked) && !selection ? <div className="table-tools"><SelectedCount count={countOn(checked)} /></div> : null}
      <DataTable
        wide
        columns={columns}
        empty={rows === null && !error ? <Loading /> : (emptyText ?? 'No Record Found')}
        rows={visible.map((row, index) => [
          <Bookmark key="f" on={row.data.flag === 'Mark'} onClick={() => onFlag(row)} />,
          <input key="c" type="checkbox" aria-label="Select row" checked={Boolean(checked[keyOf(row)])} onChange={(event) => setChecked({ ...checked, [keyOf(row)]: event.target.checked })} />,
          (current - 1) * size + index + 1,
          ...early.map((column) => <div key={column.label}>{column.cell(row)}</div>),
          ...(showStatus ? [<StatusText key="s" status={row.status} />] : []),
          <button key="d" type="button" className="icon-link" aria-label="Details" title="Details" onClick={() => setView(row)}><Icon name="file" /></button>,
          <button key="r" type="button" className="icon-link" aria-label="Approval routing" title={approvalLabel(row.data)} onClick={() => setRouting(row)}><Icon name="users" /></button>,
          ...late.map((column) => <div key={column.label}>{column.cell(row)}</div>),
          ...(tail ? [<div key="t">{tail.cell(row)}</div>] : hideAdded ? [] : [<div key="a">{row.data.addedOn}<div className="muted">By {row.data.addedBy}</div></div>]),
          <RecordMenu key="m" token={`req:${row.screen}:${row.id}`}>
            <MenuButton onClick={() => { app.patch({ rowMenu: null }); setView(row) }}>View</MenuButton>
            {row.can_edit && onEdit ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); onEdit(row) }}>Edit</MenuButton> : null}
            {row.can_decide ? <MenuButton onClick={() => onAct(row, 'Approved')}>Approve</MenuButton> : null}
            {row.can_decide ? <MenuButton onClick={() => onAct(row, 'Rejected')}>Reject</MenuButton> : null}
            {row.can_cancel ?? (row.mine && row.status === 'Pending') ? <MenuButton onClick={() => onAct(row, 'Cancelled')}>Cancel Request</MenuButton> : null}
            {row.can_delete ? <MenuButton onClick={() => onDelete(row)}>Delete</MenuButton> : null}
            {row.held_by ? <MenuNote>Cannot delete or cancel: the payroll of {row.held_by} is saved. Unsave it on Process Payroll (Payslip Month {row.held_by}) first.</MenuNote> : null}
          </RecordMenu>,
        ])}
      />
      {list.length ? (
        <div className="log-pager">
          <span>Records {(current - 1) * size + 1} - {Math.min(current * size, list.length)} of {list.length}</span>
          <div>
            <button type="button" disabled={current === 1} onClick={() => setPage(1)}>First</button>
            <button type="button" disabled={current === 1} onClick={() => setPage(current - 1)}>Previous</button>
            <button type="button" className="on">{current}</button>
            <button type="button" disabled={current === pages} onClick={() => setPage(current + 1)}>Next</button>
            <button type="button" disabled={current === pages} onClick={() => setPage(pages)}>Last</button>
          </div>
        </div>
      ) : null}
      {view ? <RequestView row={view} title={title} onClose={() => setView(null)} /> : null}
      {routing ? <RoutingView row={routing} title={title} onClose={() => setRouting(null)} /> : null}
    </>
  )
}

function useFilters(list: Filter[], employees: Employee[], hr = false, hidden: string[] = []) {
  // HR looks at everybody's requests; an employee starts with their own.
  const initial = useMemo(() => Object.fromEntries(list.map((filter) => [filter.key, hr && filter.key === '_type' ? filter.all ?? '' : filter.initial ?? filter.all ?? ''])), [list, hr])
  const [draft, setDraft] = useState<Record<string, string>>(initial)
  const [applied, setApplied] = useState<Record<string, string>>(initial)
  const [submitted, setSubmitted] = useState(false)  // Apply has been pressed
  const options = useOptionsFor(list.map((filter) => filter.options), employees)
  const control = (filter: Filter) => {
    const value = draft[filter.key] ?? ''
    const set = (next: string) => setDraft((state) => ({ ...state, [filter.key]: next }))
    if (filter.type === 'text') return <input className="input" value={value} placeholder={filter.placeholder ?? ''} onChange={(event) => set(cleanInput(filter.key, filter.label, event.target.value))} />
    if (filter.type === 'date') return <input className="input" type="date" value={value} onChange={(event) => set(event.target.value)} />
    if (isMulti(filter)) return <MultiFilter label={filter.label} all={filter.all ?? '--ALL--'} value={value} options={options(filter.options).filter((item) => item !== filter.all)} onChange={set} />
    return (
      <select className="input" value={value} onChange={(event) => set(event.target.value)}>
        {filter.all !== undefined ? <option value={filter.all}>{filter.all || 'Select One'}</option> : null}
        {options(filter.options).map((item) => <option key={item} value={item}>{item}</option>)}
      </select>
    )
  }
  const form = (
    <form onSubmit={(event) => { event.preventDefault(); setApplied(draft); setSubmitted(true); setDraft(initial) }}>
      <div className="filters">
        {list.filter((filter) => !hidden.includes(filter.key)).map((filter) => (isMulti(filter)  // a <label> around the check boxes of a multi-select would pass clicks on to its button
          ? <div key={filter.key} className="field"><span>{filter.label}</span>{control(filter)}</div>
          : <label key={filter.key} className="field"><span>{filter.label}</span>{control(filter)}</label>))}
      </div>
      <div className="filter-actions">
        <Button type="submit">Apply</Button>
        <Button variant="ghost" onClick={() => { setDraft(initial); setApplied(initial); setSubmitted(false) }}>Clear Filters</Button>
      </div>
    </form>
  )
  return { applied, form, submitted }
}

/** Shared row actions: decide (with the approval's effect), cancel and flag. */
type Decision = 'Approved' | 'Rejected' | 'Cancelled'

/** An approved salary change has already changed the salary: cancelling or deleting it puts the salary back. */
const undoesSalary = (row: RequestRow) => row.screen === 'salary-changes' && !row.data.legacy && (row.status === 'Approved' || row.status === 'Forcefully Approved')

/** Approve, reject and cancel ask first (rejecting needs a reason); `dialog` must be rendered by the page. */
export function useRowActions(reload: () => void) {
  const app = useApp()
  const [asking, setAsking] = useState<{ row: RequestRow; decision: Decision } | null>(null)
  const act = (row: RequestRow, decision: Decision) => { app.patch({ rowMenu: null }); setAsking({ row, decision }) }
  const flag = async (row: RequestRow) => {
    try { await flagRequest(row.screen, row.id, row.data.flag !== 'Mark'); reload() } catch (failure) { app.notify(failure instanceof ApiError ? failure.message : 'Could not update the flag.', 'bad') }
  }
  /** Delete a request that has not taken effect (HR); asks first. */
  const remove = async (row: RequestRow) => {
    app.patch({ rowMenu: null })
    const name = `${row.data.employee ?? 'this employee'}${row.data.code ? ` (${row.data.code})` : ''}`
    const extra = row.screen === 'employee-exit' ? ' Its clearance and exit interview requests are deleted with it.' : ''
    if (!await app.confirm({ title: 'Delete request', message: `Delete the request of ${name}?${extra}${undoesSalary(row) ? ' The salary goes back to what it was before this change.' : ''} This cannot be undone.`, confirmLabel: 'Delete' })) return
    try { await deleteRequest(row.screen, row.id); app.notify('Request deleted.'); reload() } catch (failure) { app.notify(failure instanceof ApiError ? failure.message : 'Could not delete the request.', 'bad') }
  }
  const confirm = async (reason: string) => {
    if (!asking) return
    const { row, decision } = asking
    const problem = await decide(row, decision, reason)
    if (problem) return problem
    setAsking(null)
    app.notify(`Request ${decision === 'Approved' && !row.final_on_approve ? 'approved and forwarded to the next level' : decision.toLowerCase()}.`)
    reload()
    if (decision === 'Approved' && row.final_on_approve && EFFECTS[row.screen]) void app.reloadEmployees()
  }
  const who = asking ? `${asking.row.data.employee ?? 'this employee'}${asking.row.data.code ? ` (${asking.row.data.code})` : ''}` : ''
  const copy = {
    Approved: { title: 'Approve request?', label: 'Approve', text: (name: string, final: boolean) => `Approve the request of ${name}?${final ? '' : ' It will move on to the next approver.'}`, reason: 'Remarks (optional)', required: false },
    Rejected: { title: 'Reject request', label: 'Reject', text: (name: string) => `Reject the request of ${name}. The employee is told the reason.`, reason: 'Reason for rejecting', required: true },
    Cancelled: { title: 'Cancel request?', label: 'Cancel Request', text: (name: string) => (asking?.row.mine && asking.row.status === 'Pending' ? 'Cancel your pending request? This cannot be undone.' : `Cancel the request of ${name}? It stays on the list as Cancelled and no payroll will use it.${asking && undoesSalary(asking.row) ? ' The salary goes back to what it was before this change.' : ''} This cannot be undone.`), reason: undefined, required: false },
  }
  const dialog = asking ? (
    <ConfirmDialog
      title={copy[asking.decision].title} confirmLabel={copy[asking.decision].label} cancelLabel={asking.decision === 'Cancelled' ? 'Keep Request' : 'Cancel'}
      reasonLabel={copy[asking.decision].reason} reasonRequired={copy[asking.decision].required} onConfirm={confirm} onCancel={() => setAsking(null)}
    >
      <p>{copy[asking.decision].text(who, asking.row.final_on_approve)}</p>
    </ConfirmDialog>
  ) : null
  return { act, flag: (row: RequestRow) => void flag(row), remove: (row: RequestRow) => void remove(row), dialog }
}

const specColumns = (spec: Spec) => spec.columns.map((column) => ({
  label: column.label,
  late: column.late,
  cell: (row: RequestRow) => (column.kv ? <KeyValue rows={column.kv(row.data)} /> : (column.text?.(row.data) ?? '')),
}))

/** `addView` replaces the add form (e.g. Attendance Close opens its summary grid); call `done(true)` to reload the list. */
/** Approve a list of requests one by one, each exactly as if it were approved by itself, after one confirmation. */
function useApproveAll(reload: () => void, setChecked: (next: Record<string, boolean>) => void, busy: boolean, setBusy: (on: boolean) => void) {
  const app = useApp()
  const approveAll = async (list: RequestRow[], what: string) => {
    if (!list.length || busy) return
    if (!await app.confirm({ title: `Approve ${what}`, message: `Approve ${list.length} pending request${list.length === 1 ? '' : 's'}? Each one moves on exactly as if you approved it by itself.`, confirmLabel: 'Approve' })) return
    setBusy(true)
    let done = 0
    let failed = 0
    let first = ''
    for (const row of list) {
      const problem = await decide(row, 'Approved')
      if (problem) { failed += 1; if (!first) first = problem } else done += 1
    }
    setBusy(false)
    setChecked({})
    app.notify(failed ? `${done} approved, ${failed} could not be approved.${first ? ` ${first}` : ''}` : `${done} request${done === 1 ? '' : 's'} approved.`, failed ? 'bad' : undefined)
    reload()
    if (done) void app.reloadEmployees()
  }
  return { approveAll }
}

export function RequestPage({ spec, addView }: { spec: Spec; addView?: (done: (reload?: boolean) => void) => ReactNode }) {
  const app = useApp()
  const [rows, setRows] = useState<RequestRow[] | null>(null)
  const [error, setError] = useState('')
  const [adding, setAdding] = useState<{ title: string; values: Record<string, string>; form?: Field[]; editId?: number; employeeId?: string } | null>(null)
  const [overtime, setOvertime] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [multiple, setMultiple] = useState(false)
  const [open, setOpen] = useState(true)
  const [size, setSize] = useState(10)
  const [page, setPage] = useState(1)
  // Somebody who is not HR sees their own requests, so choosing an Employee Group or an Employee would only ever offer themselves: those two boxes are left off (they stay --ALL--).
  const { applied, form, submitted } = useFilters(spec.filters, app.employees, isHr(app.account), isHr(app.account) ? [] : ['group', 'employee'])

  const reload = useCallback(() => {
    listRequests(spec.screen).then(setRows).catch((failure) => setError(failure instanceof ApiError ? failure.message : 'Could not load the requests.'))
  }, [spec.screen])
  useEffect(() => { reload() }, [reload])
  useEffect(() => { setPage(1) }, [applied, size])
  // A link such as /attendance/request?add=1&AttendanceDate=2026-09-04 opens the add form with those values filled in.
  const location = useLocation()
  useEffect(() => {
    const query = new URLSearchParams(location.search)
    if (!query.has('add') || !spec.form) return
    const values = Object.fromEntries([...query.entries()].filter(([key]) => key !== 'add' && spec.form?.some((field) => field.key === key)))
    setAdding({ title: spec.addTitle, values })
    window.history.replaceState(null, '', location.pathname)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.search])
  const { act, flag, remove, dialog } = useRowActions(reload)
  const filtered = useMemo(() => (rows === null ? null : rows.filter((row) => matches(row, applied, spec.filters))), [rows, applied, spec])
  const selection = useState<Record<string, boolean>>({})
  const [checked, setChecked] = selection
  const [busy, setBusy] = useState(false)
  const ticked = (filtered ?? []).filter((row) => checked[`${row.screen}:${row.id}`])
  /** The ticked rows this login may delete: the server says so in `can_delete` (HR or the system administrator; an Approved row only while the payroll of its month is not saved). */
  const deletable = ticked.filter((row) => row.can_delete)
  const { approveAll } = useApproveAll(reload, setChecked, busy, setBusy)
  /** Every pending request the list shows (all pages, filters applied) that this login may decide; the ticked ones of them. */
  const waiting = (spec.applyFirst && !submitted ? [] : filtered ?? []).filter((row) => row.status === 'Pending' && canDecide(row))
  const picked = waiting.filter((row) => checked[`${row.screen}:${row.id}`])
  const deleteTicked = async () => {
    if (!deletable.length || busy) return
    const stay = ticked.length - deletable.length
    const note = stay ? ` ${stay} ticked row${stay === 1 ? ' cannot' : 's cannot'} be deleted (its payroll is saved, or it is not yours to delete) and ${stay === 1 ? 'stays' : 'stay'}.` : ''
    if (!await app.confirm({ title: 'Delete selected requests', message: `Delete ${deletable.length} request${deletable.length === 1 ? '' : 's'}?${note} This cannot be undone.`, confirmLabel: 'Delete' })) return
    setBusy(true)
    let done = 0
    let failed = 0
    let first = ''
    for (const row of deletable) {
      try { await deleteRequest(row.screen, row.id); done += 1 } catch (failure) { failed += 1; if (!first) first = failure instanceof ApiError ? failure.message : 'Could not delete the request.' }
    }
    setBusy(false)
    setChecked({})
    app.notify(failed ? `${done} deleted, ${failed} could not be deleted.${first ? ` ${first}` : ''}` : `${done} request${done === 1 ? '' : 's'} deleted.`, failed ? 'bad' : undefined)
    reload()
  }

  if (overtime) return <MultipleOvertime spec={spec} onBack={(again) => { setOvertime(false); if (again) reload() }} />
  if (multiple) return <MultipleShift spec={spec} onBack={(again) => { setMultiple(false); if (again) reload() }} />
  const editRow = (row: RequestRow) => {
    if (!spec.form) return
    const values = Object.fromEntries(Object.entries(row.data.values ?? {}).map(([key, value]) => [key, String(value ?? '')]))
    setAdding({ title: `Edit ${spec.title}`, values, editId: row.id, employeeId: row.data.employeeId ? String(row.data.employeeId) : undefined })
  }
  if (adding && addView) return <>{addView((again) => { setAdding(null); if (again) reload() })}</>
  if (adding) {
    return <RequestForm spec={spec} title={adding.title} preset={adding.values} fields={adding.form} editId={adding.editId} employeeId={adding.employeeId} onClose={() => setAdding(null)} onDone={() => { setAdding(null); reload() }} />
  }

  return (
    <Panel title={spec.title} extra={<FilterToggle onClick={() => setOpen(!open)} />}>
      {open ? form : null}
      <div className="table-tools">
        <div className="tools-left"><PageSize value={size} onChange={setSize} />{ticked.length ? <SelectedCount count={ticked.length} /> : null}</div>
        <div className="toolbar-btns">
          {picked.length ? <Button onClick={() => void approveAll(picked, 'selected requests')} disabled={busy}>{`Approve Selected (${picked.length})`}</Button> : null}
          {waiting.length ? <Button onClick={() => void approveAll(waiting, 'all requests')} disabled={busy}>{busy ? 'Working...' : `Approve All (${waiting.length})`}</Button> : null}
          {deletable.length ? <Button variant="ghost" onClick={() => void deleteTicked()} disabled={busy}>{busy ? 'Deleting...' : `Delete Selected (${deletable.length})`}</Button> : null}
          {(spec.exports ?? []).map((item) => <Button key={item.label} variant="ghost" onClick={() => void downloadFile(item.path, item.file).catch((failure) => app.notify(failure instanceof Error ? failure.message : 'Could not download.', 'bad'))}><Icon name="upload" /> {item.label}</Button>)}
          {spec.upload ? <Button variant="ghost" onClick={() => setUploading(true)}><Icon name="upload" /> Upload Excel</Button> : null}
          {spec.reportHref && canOpen(app.account, 'reports', 'report') ? <ButtonLink to={spec.reportHref}>View Report</ButtonLink> : null}
          <Button onClick={() => setAdding({ title: spec.addTitle, values: {} })}>+ {spec.addLabel}</Button>
          {(spec.variants ?? []).map((variant) => <Button key={variant.label} onClick={() => setAdding({ title: variant.title, values: variant.values, form: variant.form })}>+ {variant.label}</Button>)}
          {spec.multiple ? <Button onClick={() => setMultiple(true)}>+ Add Multiple Shift Request</Button> : null}
          {spec.multipleOvertime ? <Button onClick={() => setOvertime(true)}>+ Apply Multiple Overtime</Button> : null}
        </div>
      </div>
      <RequestTable selection={selection} rows={spec.applyFirst && !submitted ? [] : filtered} emptyText={spec.applyFirst && !submitted ? 'Select Criteria and Press Apply Button' : undefined} title={spec.title} error={error} size={size} page={page} setPage={setPage} onAct={act} onFlag={flag} onDelete={remove} onEdit={editRow} extraColumns={specColumns(spec)} showStatus={!spec.noStatus} />
      {dialog}
      {uploading && spec.upload ? <UploadRequests spec={spec} onClose={() => setUploading(false)} onDone={() => { setUploading(false); reload() }} onSaved={reload} /> : null}
    </Panel>
  )
}

/** Row numbers as a short label: [2, 3, 4, 5, 6] -> "Rows 2-6", [2, 4, 5] -> "Rows 2, 4-5". */
function rowsLabel(rows: number[]): string {
  const parts: string[] = []
  for (let at = 0; at < rows.length; at += 1) {
    let last = at
    while (last + 1 < rows.length && rows[last + 1] === rows[last] + 1) last += 1
    parts.push(last > at ? `${rows[at]}–${rows[last]}` : String(rows[at]))
    at = last
  }
  return `${rows.length > 1 ? 'Rows' : 'Row'} ${parts.join(', ')}`
}

/** The skipped rows of an upload, one line per reason (five rows with the same problem are one line, not five). */
function groupSkipped(skipped: { row: number; reason: string }[]): { reason: string; rows: number[] }[] {
  const groups = new Map<string, number[]>()
  for (const { row, reason } of skipped) groups.set(reason, [...(groups.get(reason) ?? []), row])
  return [...groups].map(([reason, rows]) => ({ reason, rows }))
}

type UploadOutcome = { added: number; skipped: number; groups: { reason: string; rows: number[] }[]; notes: string[] }

/** "Upload ... Excel": a workbook (or CSV) made from the sample template becomes one request per row. */
function UploadRequests({ spec, onClose, onDone, onSaved }: { spec: Spec; onClose: () => void; onDone: () => void; onSaved: () => void }) {
  const app = useApp()
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [outcome, setOutcome] = useState<UploadOutcome | null>(null)
  const upload = spec.upload!
  const info = uploadInfo(upload.key)
  const save = async () => {
    if (!file) { app.notify('No file chosen', 'bad'); return }
    setBusy(true)
    setOutcome(null)
    try {
      const table = await readTable(file)
      const names = new Map(info.columns.map((column) => [headerKey(column), column]))
      const header = (table[0] ?? []).map((cell) => names.get(headerKey(cell)) ?? '')
      if (!header.includes('EmployeeCode')) throw new Error('The header row must include EmployeeCode. Download the sample template.')
      const unknown = (table[0] ?? []).filter((cell, index) => cell.trim() && !header[index])
      let added = 0
      let approved = 0  // the server approves an uploaded row at once when this login may approve requests
      const skipped: { row: number; reason: string }[] = []
      for (const [line, cells] of table.slice(1).entries()) {
        if (!cells.some((cell) => cell.trim())) continue
        const row = Object.fromEntries(info.columns.map((column) => [column, (cells[header.indexOf(column)] ?? '').trim()]))
        const employee = app.employees.find((item) => item.code === row.EmployeeCode)
        if (!employee) { skipped.push({ row: line + 2, reason: `Employee ${row.EmployeeCode || '(blank)'} not found` }); continue }
        try {
          const made = await submitRequest(spec.screen, { employeeId: employee.id, employee: employee.name, code: employee.code, snap: snapshot(employee), values: upload.values(row) }, { uploaded: true })
          added += 1
          if (made.status === 'Approved') approved += 1
        } catch (failure) {
          skipped.push({ row: line + 2, reason: failure instanceof ApiError ? failure.message : 'Not saved' })
        }
      }
      const notes = unknown.length ? [`Ignored columns: ${unknown.join(', ')}`] : []
      app.notify(`${added} request(s) added${approved ? (approved === added ? ' and approved' : `, ${approved} approved`) : ''}${skipped.length ? `, ${skipped.length} skipped` : ''}.`, added || !skipped.length ? 'ok' : 'bad')
      if (!notes.length && !skipped.length) { onDone(); return }
      // Some rows were skipped: stay on the dialog so the reasons can be read (the saved rows are already in the list behind it).
      setOutcome({ added, skipped: skipped.length, groups: groupSkipped(skipped), notes })
      if (added) onSaved()
    } catch (failure) {
      app.notify(failure instanceof Error ? failure.message : 'Could not read the file.', 'bad')
    } finally {
      setBusy(false)
    }
  }
  const finished = Boolean(outcome?.added) // rows were saved: saving the same file again would file them twice
  return (
    <Modal title={upload.title} onClose={onClose} locked={busy}>
      <div className="upload-box">
        <label className="upload-pick">
          <Icon name="upload" />
          <span><b>Select Excel File</b><br /><small>.xlsx or .csv, made from the sample template</small></span>
          <input type="file" accept={UPLOAD_ACCEPT} onChange={(event) => { setFile(event.target.files?.[0] ?? null); setOutcome(null) }} />
        </label>
        <p className={`upload-name${file ? ' chosen' : ''}`}>{file?.name ?? 'No file chosen'}</p>
        <p className="muted">Every row needs the <code>EmployeeCode</code>. Rows with a problem are skipped and listed below; the others are saved.</p>
      </div>
      {outcome ? (
        <div className={`upload-result ${outcome.added ? 'partial' : 'failed'}`} role="status">
          <p className="upload-summary"><b>{outcome.added}</b> saved<span aria-hidden="true"> · </span><b>{outcome.skipped}</b> skipped</p>
          <ul className="upload-report">
            {outcome.groups.slice(0, 30).map((group) => <li key={group.reason}><b>{rowsLabel(group.rows)}:</b> {group.reason}</li>)}
            {outcome.notes.map((note) => <li key={note}>{note}</li>)}
          </ul>
        </div>
      ) : null}
      <div className="upload-actions">
        <Button variant="ghost" onClick={() => void downloadTemplate(upload.key, info.file).catch((failure) => app.notify(failure instanceof Error ? failure.message : 'Could not download the template.', 'bad'))}>Download Sample Template</Button>
        {finished ? <Button onClick={onClose}>Done</Button> : <Button disabled={busy || !file} onClick={() => void save()}>{busy ? 'Saving…' : 'Save'}</Button>}
      </div>
    </Modal>
  )
}

const blankDash = (value: string | undefined) => (value && value !== '--' ? value : '')
const today = todayIso
const initialValues = (spec: Spec, preset: Record<string, string>) => ({
  ...Object.fromEntries((spec.form ?? []).flatMap((field) => {
    if (field.initial === 'today' || (field.type === 'date' && field.required && !field.initial)) return [[field.key, today()]]
    return field.initial !== undefined ? [[field.key, field.initial]] : []
  })),
  ...preset,
})

type SummaryLine = { leave_type: string; entitled: string; taken: string; pending: string; club_sandwich: string; carried_over: string; compensatory: string; balance: string; available: string }

/** "Employee Leave Summary (Current Leave Quota Year)" beside the leave form. */
function LeaveSummary({ employeeId, on }: { employeeId: string; on: string }) {
  const [lines, setLines] = useState<SummaryLine[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!employeeId) { setLines(null); return }
    setError('')
    api<SummaryLine[]>(`/leave/summary?employee_id=${employeeId}&on=${on}`).then(setLines).catch((failure) => { setLines([]); setError(failure instanceof ApiError ? failure.message : 'Could not load the summary.') })
  }, [employeeId, on])
  const n = (value: string) => Number(value).toFixed(2)
  return (
    <div className="req-history">
      <h4>Employee Leave Summary (Current Leave Quota Year)</h4>
      <table className="wide">
        <thead><tr><th>Name</th><th>Entitled</th><th>Taken</th><th>Pending</th><th>Club/Sandwich Pending</th><th>Carried Over</th><th>Compensatory</th><th>Balance</th></tr></thead>
        <tbody>
          {(lines ?? []).map((line) => (
            <tr key={line.leave_type}><td>{line.leave_type}</td><td>{n(line.entitled)}</td><td>{n(line.taken)}</td><td>{n(line.pending)}</td><td>{n(line.club_sandwich)}</td><td>{n(line.carried_over)}</td><td>{n(line.compensatory)}</td><td>{n(line.balance)}</td></tr>
          ))}
          {lines?.length ? null : <tr><td colSpan={8} className="empty">{error || (employeeId ? 'No leave quota for this employee' : 'Select an employee')}</td></tr>}
        </tbody>
      </table>
    </div>
  )
}

type Balances = { pf_balance: string; gratuity_balance: string; monthly_gross: string; loans: { id: number; title: string; date: string; amount: string; repaid: string; pending: string }[] }

/** Payroll request side panel: balances (HR only) and the employee's last 10 requests of this kind. */
function PayrollSide({ employeeId, spec, change }: { employeeId: string; spec: Spec; change?: { amount: number; kind?: string } }) {
  const [balances, setBalances] = useState<Balances | null>(null)
  const [history, setHistory] = useState<RequestRow[]>([])
  useEffect(() => {
    if (!employeeId) { setBalances(null); setHistory([]); return }
    api<Balances>(`/payroll/balances/${employeeId}`).then(setBalances).catch(() => setBalances(null))
    // Requests keep the employee id as the client or an import wrote it (text or number), so compare as text; newest first.
    const dateOf = (row: RequestRow) => toIso(String(row.data.values?.Date ?? row.data.values?.LoanDate ?? row.data.values?.FromDate ?? '')) || row.data.addedOn || ''
    listRequests(spec.screen).then((rows) => setHistory(rows.filter((row) => String(row.data.employeeId) === String(employeeId)).sort((a, b) => dateOf(b).localeCompare(dateOf(a))).slice(0, 10))).catch(() => setHistory([]))
  }, [employeeId, spec.screen])
  const money = (value: string | undefined) => (Number(value ?? 0)).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  const loans = spec.screen === 'loan-request' || spec.screen === 'loan-adjustment'
  return (
    <div className="req-history">
      {balances ? (
        <KeyValue rows={[...(change ? [] : [['Monthly Gross Salary', money(balances.monthly_gross)] as [string, string]]), ...(change ? [['Current Salary', money(balances.monthly_gross)] as [string, string], ['Updated Salary', money(String(Number(balances.monthly_gross) + (change.kind === 'Decremented' ? -change.amount : change.amount)))] as [string, string]] : []), ...(spec.screen === 'gratuity-withdrawal' ? [['Gratuity Balance Amount', money(balances.gratuity_balance)] as [string, string]] : []),
          ...(spec.screen === 'pf-withdrawal' || spec.screen === 'profit-fund' ? [['PF Balance', money(balances.pf_balance)] as [string, string]] : [])]} />
      ) : null}
      {loans ? (
        <>
          <h4>Employee General Loan History (Last 10)</h4>
          <table className="wide">
            <thead><tr><th>S#</th><th>Date</th><th>Amount</th><th>Repaid</th><th>Pending</th></tr></thead>
            <tbody>
              {(balances?.loans ?? []).map((loan, index) => <tr key={loan.id}><td>{index + 1}</td><td>{displayDate(loan.date)}</td><td>{money(loan.amount)}</td><td>{money(loan.repaid)}</td><td>{money(loan.pending)}</td></tr>)}
              {balances?.loans.length ? null : <tr><td colSpan={5} className="empty">No Record Found</td></tr>}
            </tbody>
          </table>
        </>
      ) : null}
      <h4>Employee {spec.title} History (Last 10)</h4>
      <table className="wide">
        <thead><tr><th>S#</th><th>Date</th><th>Amount</th><th>Status</th></tr></thead>
        <tbody>
          {history.map((row, index) => <tr key={row.id}><td>{index + 1}</td><td>{displayDate(row.data.values?.Date ?? row.data.values?.LoanDate ?? row.data.values?.FromDate) || row.data.addedOn}</td><td>{row.data.values?.AmountType === 'Decremented' ? '-' : ''}{money(row.data.values?.Amount ?? row.data.values?.LoanAmount)}</td><td>{row.status}</td></tr>)}
          {history.length ? null : <tr><td colSpan={4} className="empty">{employeeId ? 'No Record Found' : 'Select an employee'}</td></tr>}
        </tbody>
      </table>
    </div>
  )
}

type Policy = { category: string; reason: string; definition: string; comments: string; rehire: string; cooling: string; permanent: boolean; rehireAfter: string; noticeStatus: string; noticeDeduction: boolean; needsApproval: boolean; blacklist: boolean }

/** What the chosen separation reason means (from the company's Separation Reasons Glossary), worked out by the server. */
function SeparationPolicy({ values }: { values: Record<string, string> }) {
  const [policy, setPolicy] = useState<Policy | null>(null)
  const type = values.ExitType ?? ''
  const reason = type === 'Termination' ? values.TerminationReason : values.ResignReason
  const query = new URLSearchParams({ exit_type: type, reason: reason ?? '', notice_status: values.NoticeStatus ?? '', leaving_date: values.LeavingDate ?? '', resignation_date: values.ResignationDate ?? '' }).toString()
  useEffect(() => {
    if (!reason || (type !== 'Resignation' && type !== 'Termination')) { setPolicy(null); return }
    let stale = false
    api<Policy | null>(`/separation/policy?${query}`).then((found) => { if (!stale) setPolicy(found) }).catch(() => { if (!stale) setPolicy(null) })
    return () => { stale = true }
  }, [query, reason, type])
  if (!policy) return null
  return (
    <div className="policy-note" role="status">
      <h4>{policy.reason} <small>({policy.category})</small></h4>
      <p>{policy.definition}</p>
      <KeyValue rows={[
        ['Eligible for Rehire', policy.rehire],
        ['Cooling Off Period', policy.cooling],
        ['Can Rejoin From', policy.rehireAfter ? displayDate(policy.rehireAfter) : policy.rehire === 'No' ? 'Never' : '--'],
        ...(policy.category === 'Voluntary' ? [['Notice Period', policy.noticeStatus] as [string, string]] : []),
        ['One Salary Deducted for Notice', policy.noticeDeduction ? 'Yes' : 'No'],
      ]} />
      {policy.comments ? <p className="muted">{policy.comments}</p> : null}
      {policy.needsApproval ? <p className="form-error">Management approval is required for this reason.</p> : null}
      {policy.blacklist ? <p className="form-error">The employee will be blacklisted.</p> : null}
    </div>
  )
}

/** The "Add ..." page of a request screen. */
function RequestForm({ spec: base, title, preset, fields, editId, employeeId: lockedEmployee, onClose, onDone }: { spec: Spec; title: string; preset: Record<string, string>; fields?: Field[]; editId?: number; employeeId?: string; onClose: () => void; onDone: () => void }) {
  const app = useApp()
  const spec = useMemo(() => (fields ? { ...base, form: fields } : base), [base, fields])
  // Always default to the login's linked employee. Account / employee list may arrive after the form opens.
  const ownId = app.account?.employeeId ? String(app.account.employeeId) : ''
  const selfOnly = Boolean(ownId) && !isHr(app.account)
  const [employeeId, setEmployeeId] = useState(() => String(lockedEmployee || ownId || ''))
  const [values, setValues] = useState<Record<string, string>>(() => initialValues(spec, preset))
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [fileName, setFileName] = useState('')
  const fixedRef = useRef({ in: false, out: false })
  const [, setFixed] = useState({ in: false, out: false })  // Attendance Request: which sides the system already holds for the chosen day (they are only pre-filled, not locked)
  const selectedId = String(employeeId || (selfOnly ? ownId : '') || '')
  const employee = app.employees.find((item) => String(item.id) === selectedId)
  const options = useOptionsFor((spec.form ?? []).map((field) => field.options), app.employees)
  const leave = spec.side === 'leave-summary'
  const shown = (spec.form ?? []).filter((field) => !field.showWhen || field.showWhen.values.includes(values[field.showWhen.key] ?? ''))

  useEffect(() => {
    if (editId || lockedEmployee) return
    if (!ownId) return
    if (selfOnly || !employeeId) setEmployeeId(ownId)
  }, [ownId, selfOnly, editId, lockedEmployee, employeeId])

  // Leave Days follows the dates and duration, counted by the server (weekends and gazetted holidays excluded).
  useEffect(() => {
    if (!leave) return
    const { FromDate: from, ToDate: to, Duration: duration = 'Full Day' } = values
    if (!from || !to) return
    let stale = false
    api<{ days: string }>(`/leave/days?from_date=${from}&to_date=${to}&duration=${encodeURIComponent(duration)}`)
      .then((result) => { if (!stale) setValues((state) => ({ ...state, Days: `${Number(result.days).toFixed(2)} Working Day` })) })
      .catch(() => { if (!stale) setValues((state) => ({ ...state, Days: '' })) })
    return () => { stale = true }
  }, [leave, values.FromDate, values.ToDate, values.Duration])

  // Attendance Request: when the chosen day already has a sign-in or a sign-out, that side is filled in from the system as a starting point; the employee may change it, and an approved request replaces what the system holds.
  const attendanceRequest = spec.id === 'request' && !editId
  const dayEmployee = employee?.id
  useEffect(() => {
    if (!attendanceRequest || !dayEmployee || !values.AttendanceDate) return
    let stale = false
    dayTimes(dayEmployee, values.AttendanceDate)
      .then((day) => {
        if (stale) return
        const hasIn = Boolean(day?.time_in)
        const hasOut = Boolean(day?.time_out)
        const before = fixedRef.current
        setValues((state) => {
          const next = { ...state }
          if (hasIn) { next.InDate = day.date_in || state.AttendanceDate || ''; next.InTime = day.time_in }
          else if (before.in) { next.InDate = state.AttendanceDate ?? ''; next.InTime = '' }
          if (hasOut) { next.OutDate = day.date_out || endDateOf(day.date_in || state.AttendanceDate || '', day.time_in, day.time_out); next.OutTime = day.time_out }
          else if (before.out) { next.OutDate = state.AttendanceDate ?? ''; next.OutTime = '' }
          return next
        })
        fixedRef.current = { in: hasIn, out: hasOut }
        setFixed(fixedRef.current)
      })
      .catch(() => { if (!stale) { fixedRef.current = { in: false, out: false }; setFixed(fixedRef.current) } })
    return () => { stale = true }
  }, [attendanceRequest, dayEmployee, values.AttendanceDate])

  // Current Shift follows the employee and the day: what the schedule says for them then.
  const shiftRequest = spec.id === 'ShiftRequest'
  useEffect(() => {
    if (!shiftRequest || !employeeId || !values.ShiftDate) return
    let stale = false
    api<{ shift: string }>(`/attendance/shift-of?employee_id=${employeeId}&day=${values.ShiftDate}`)
      .then((result) => { if (!stale) setValues((state) => ({ ...state, CurrentShift: result.shift || 'Off / not scheduled' })) })
      .catch(() => { if (!stale) setValues((state) => ({ ...state, CurrentShift: '' })) })
    return () => { stale = true }
  }, [shiftRequest, employeeId, values.ShiftDate])

  if (spec.id === 'EmployeeProfileRequest' || spec.id === 'EmployeeInfoRequest') return <EmployeeRequestForm spec={spec} onClose={onClose} onDone={onDone} />

  const set = (key: string, value: string) => setValues((state) => {
    const next = { ...state, [key]: value }
    if (leave && key === 'Duration' && (value === 'Half Day' || value === 'Quarter Day')) next.ToDate = next.FromDate
    if (leave && key === 'FromDate' && (next.Duration === 'Half Day' || next.Duration === 'Quarter Day' || (next.ToDate ?? '') < value)) next.ToDate = value
    return next
  })
  const pickEmployee = (id: string) => {
    setEmployeeId(id)
    const found = app.employees.find((item) => String(item.id) === String(id))
    if (!found || !spec.prefill) return
    const snap = snapshot(found)
    setValues((state) => ({ ...state, ...Object.fromEntries(Object.entries(spec.prefill ?? {}).map(([key, from]) => [key, blankDash(snap[from])])) }))
  }

  const submit = async () => {
    if (spec.withEmployee && !selectedId) { setError(`Select ${(spec.employeeLabel ?? 'an employee').toLowerCase()}.`); return }
    if (spec.withEmployee && !employee && !(selfOnly && ownId)) { setError(`Select ${(spec.employeeLabel ?? 'an employee').toLowerCase()}.`); return }
    const missing = shown.filter((field) => field.required && field.type !== 'lines' && !(values[field.key] ?? '').trim()).map((field) => field.label)
    if (missing.length) { setError(`Required: ${missing.join(', ')}.`); return }
    if (spec.id === 'ShiftTransferRequest' && values.ToEmployee === employee?.name) { setError('From Employee and To Employee must be different.'); return }
    if (values.Type === 'Transition') {  // the new codes are numbers and belong to nobody else
      for (const [key, label, own, others] of [['EmployeeCode', 'Employee Code', employee?.code, app.employees.map((item) => item.code)], ['PunchCode', 'Punch Code', employee?.punch, app.employees.map((item) => item.punch)]] as const) {
        const code = (values[key] ?? '').trim()
        if (!code) continue
        if (!/^\d[\d-]*$/.test(code)) { setError(`${label} must be a number (digits and dashes only).`); return }
        if (code !== own && others.some((other) => other === code)) { setError(`${label} ${code} is already used by another employee.`); return }
      }
    }
    setBusy(true)
    setError('')
    try {
      const visibleKeys = new Set(shown.map((field) => field.key))
      const clean = Object.fromEntries(Object.entries(values).filter(([key]) => visibleKeys.has(key) || !spec.form?.some((field) => field.key === key)).map(([key, value]) => [key, value.trim()]))
      if (leave) clean.Days = String(parseFloat(clean.Days ?? '') || 0)
      if (fileName) clean.Attachment = fileName
      for (const field of shown.filter((item) => item.type === 'lines')) {
        const lines = parseGeneric(clean[field.key]).filter((line) => Object.values(line).some((value) => String(value ?? '').trim()))
        const numberKey = field.lineColumns?.find((column) => column.type === 'number')?.key ?? 'amount'
        const total = lines.reduce((sum, line) => sum + (Number(line[numberKey]) || 0), 0)
        if (field.required && !(total > 0)) throw new ApiError(422, `Add at least one line with an amount (${field.label}).`)
        clean[field.key] = lines.length ? JSON.stringify(lines) : ''
        if (field.sumKey) clean[field.sumKey] = String(Math.round(total * 100) / 100)
        for (const [target, source] of Object.entries(field.copyFirst ?? {})) if (lines[0]?.[source]) clean[target] = String(lines[0][source])
      }
      if (spec.id === 'worksheet') {
        const lines = parseLines(clean.Lines).filter((line) => line.project || line.start || line.end || line.remarks)
        clean.Lines = lines.length ? JSON.stringify(lines) : ''
        if (lines[0]) Object.assign(clean, { Project: lines[0].project, StartDate: lines[0].from, EndDate: lines[0].to, StartTime: lines[0].start, EndTime: lines[0].end })
        const bad = lines.find((line) => line.start && line.end && line.end <= line.start && line.from === line.to)
        if (bad) throw new ApiError(422, 'End Time must be after Start Time.')
      }
      const body = {
        employeeId: employee?.id ?? (selfOnly ? ownId : undefined),
        employee: employee?.name ?? (selfOnly ? app.account?.name : undefined),
        code: employee?.code,
        snap: employee ? snapshot(employee) : undefined,
        values: clean,
      }
      const saved = editId ? await updateRequest(spec.screen, editId, body) : await submitRequest(spec.screen, body)
      app.notify(editId ? 'Request updated.' : saved.status === 'Pending' ? 'Request submitted for approval.' : `Request ${saved.status.toLowerCase()}.`)
      onDone()
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : editId ? 'Could not update the request.' : 'Could not submit the request.')
    } finally {
      setBusy(false)
    }
  }

  const input = (field: Field) => {
    const value = values[field.key] ?? ''
    if (field.key === 'ShiftRequestType') return null  // set by the button that opened the form (Swap or Transfer)
    const label = <span>{field.label}{field.required ? <b className="req"> *</b> : null}</span>
    if (field.type === 'textarea') return <label className="field wide" key={field.key}>{label}<textarea className="input" rows={6} value={value} onChange={(event) => set(field.key, event.target.value)} /></label>
    if (field.type === 'policy') return <SeparationPolicy key={field.key} values={values} />
    if (field.type === 'lines') return <GenericLines key={field.key} field={field} value={values[field.key]} onChange={(next) => set(field.key, next)} />
    if (field.type === 'worklines') return <WorkLines key={field.key} value={values.Lines} onChange={(next) => set('Lines', next)} projects={options({ records: 'project' })} />
    if (field.type === 'file') {
      return (
        <label className="field" key={field.key}>{label}
          <input className="input" type="file" onChange={(event) => setFileName(event.target.files?.[0]?.name ?? '')} />
          <em>{fileName || 'No File Selected'}</em>
        </label>
      )
    }
    if (field.type === 'select') {
      const list = options(field.options)
      const choices = value && !list.includes(value) ? [value, ...list] : list
      return <label className="field" key={field.key}>{label}<select className="input" value={value} onChange={(event) => set(field.key, event.target.value)}><option value="">Select One</option>{choices.map((item) => <option key={item}>{item}</option>)}</select></label>
    }
    const type = field.type === 'date' ? 'date' : field.type === 'time' ? 'time' : field.type === 'number' ? 'number' : 'text'
    const locked = field.type === 'readonly' || (leave && field.key === 'ToDate' && (values.Duration === 'Half Day' || values.Duration === 'Quarter Day'))
    return <label className="field" key={field.key}>{label}<input className="input" type={type} readOnly={locked} placeholder={field.placeholder ?? field.label} value={value} onChange={(event) => set(field.key, type === 'text' ? cleanInput(field.key, field.label, event.target.value) : event.target.value)} /></label>
  }

  const history = spec.history
  const snap = employee ? snapshot(employee) : {}
  const own = ownId ? app.employees.find((item) => String(item.id) === ownId) : undefined
  const people = (() => {
    const list = app.employees.filter((item) => item.accountStatus === 'Active' && (!selfOnly || String(item.id) === ownId))
    // Keep the signed-in person in the list even if Active filter would drop them, so the select can show their name.
    if (own && !list.some((item) => String(item.id) === ownId)) return [own, ...list]
    return list
  })()
  const employeeOptions = (() => {
    if (own || !selfOnly || !ownId) return people
    // Employees list still loading: show the login name so the field is never stuck on Select One.
    return [{ id: ownId, name: app.account?.name || 'Me', code: '', cnic: '', punch: '' } as typeof people[number], ...people]
  })()
  return (
    <Panel title={title} extra={<button type="button" className="link-btn" onClick={onClose}>&laquo; Back</button>}>
      <div className="req-layout">
        <div className="req-form">
          {spec.withEmployee ? (
            <label className="field"><span>{spec.employeeLabel ?? 'Employee'}<b className="req"> *</b></span>
              <select className="input" value={selectedId} disabled={Boolean(selfOnly || editId)} onChange={(event) => pickEmployee(event.target.value)}>
                {selfOnly ? null : <option value="">Select One</option>}
                {employeeOptions.map((item) => <option key={String(item.id)} value={String(item.id)} data-search={`${item.cnic} ${String(item.cnic || '').replace(/\D/g, '')} ${item.punch}`}>{item.name}{item.code ? ` (${item.code})` : ''}</option>)}
              </select>
            </label>
          ) : null}
          <div className="emp-grid filters">{shown.filter((field) => field.type !== 'textarea' && field.type !== 'file' && field.type !== 'policy' && field.type !== 'lines').map(input)}
          {shown.filter((field) => field.type === 'lines').map(input)}</div>
          {shown.filter((field) => field.type === 'policy').map(input)}
          {shown.filter((field) => field.type === 'textarea' || field.type === 'file').map(input)}
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <div className="filter-actions"><Button onClick={() => void submit()} disabled={busy}>{editId ? (busy ? 'Saving…' : 'Update') : 'Submit'}</Button></div>
        </div>
        {leave ? <LeaveSummary employeeId={employeeId} on={values.FromDate || today()} /> : null}
        {spec.side === 'payroll' || spec.side === 'salary-change' ? <PayrollSide employeeId={employeeId} spec={spec} change={spec.side === 'salary-change' ? { amount: Number(values.Amount) || 0, kind: values.AmountType } : undefined} /> : null}
        {spec.side === 'shift-details' ? <ShiftDetails people={[employee, app.employees.find((item) => item.accountStatus === 'Active' && item.name === values.ToEmployee)]} from={values.FromDate} to={values.ToDate} /> : null}
        {history ? (
          <div className="req-history">
            <h4>{spec.id === 'AdditionalInfoRequest' ? 'Information History' : 'Employee Transfer History'}</h4>
            <table className="wide">
              <thead><tr><th>S#</th><th>Field Name</th><th>Old Data</th><th>New Data</th></tr></thead>
              <tbody>
                {history.map(([label, from, key], index) => {
                  const before = blankDash(snap[from])
                  const after = values[key] ?? ''
                  const changed = Boolean(employee) && after !== before
                  return <tr key={label}><td>{index + 1}</td><td>{label}</td><td>{before || '--'}</td><td>{changed ? after || '--' : '--'}</td></tr>
                })}
              </tbody>
            </table>
          </div>
        ) : null}
      </div>
    </Panel>
  )
}

/** Approver inbox over several request screens: defaults to Action = Pending and Approval Type = My Approval. */
export function ApprovalsPage({ title, screens, filters, columns, dateKeys, dashboard, flagFirst, requester }: {
  title: string
  /** [spec id, label shown in the Request Type filter and column]. */
  screens: [string, string][]
  filters: Filter[]
  columns?: { label: string; cell: (row: RequestRow) => React.ReactNode }[]
  /** From Date / To Date filters read these request values (default: the day the request was made). */
  dateKeys?: [string, string]
  /** Adds the "Is Mark From Dashboard" filter and column (attendance requests). */
  dashboard?: boolean
  /** Flag comes right after Action, before Approval Type and the dates (Shift Transfer Approval). */
  flagFirst?: boolean
  /** Payroll Approvals as FlowHCM draws it: Request From, Requester Details, Request Type, Status, Details, Approvals, Forwarded On; the Request Type filter is called Payroll Type. */
  requester?: boolean
}) {
  const app = useApp()
  // The caller writes the screens list inline, so it is a new array on every render: key on its content or every render would reload every screen.
  const screensKey = screens.map(([id, label]) => `${id}:${label}`).join('|')
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const specs = useMemo(() => screens.map(([id, label]) => ({ spec: specFor(id) as Spec, label })).filter((item) => item.spec), [screensKey])
  const [rows, setRows] = useState<RequestRow[] | null>(null)
  const [error, setError] = useState('')
  const [open, setOpen] = useState(true)
  const [size, setSize] = useState(10)
  const [page, setPage] = useState(1)
  const [editing, setEditing] = useState<{ spec: Spec; title: string; values: Record<string, string>; editId: number; employeeId?: string } | null>(null)
  const labelOf = (screen: string) => specs.find((item) => item.spec.screen === screen)?.label ?? screen
  const all: Filter[] = useMemo(() => [
    ...filters,
    ...(specs.length > 1 ? [{
      key: 'requestType', label: requester ? 'Payroll Type' : 'Request Type', type: 'select' as const, options: specs.map((item) => item.label), all: '--ALL--',
      match: (row: RequestRow, value: string) => specs.find((item) => item.spec.screen === row.screen)?.label === value,
    }] : []),
    { key: '_status', label: 'Action', type: 'select', options: ['Pending', 'Approved', 'Rejected', 'Forcefully Approved', 'Cancelled'], all: '--ALL--', initial: 'Pending' },
    ...(flagFirst ? [{ key: '_flag', label: 'Flag', type: 'select' as const, options: ['Mark', 'UnMark'], all: '--ALL--' }] : []),
    { key: '_approval', label: 'Approval Type', type: 'select', options: ['My Approval'], all: 'ALL', initial: 'My Approval' },
    { key: 'from', label: 'From Date', type: 'date', match: (row: RequestRow, value: string) => { const at = toIso(dateKeys ? row.data.values?.[dateKeys[0]] : row.data.addedOn.split(' ')[0]); return !at || at >= value } },
    { key: 'to', label: 'To Date', type: 'date', match: (row: RequestRow, value: string) => { const at = toIso(dateKeys ? row.data.values?.[dateKeys[1]] : row.data.addedOn.split(' ')[0]); return !at || at <= value } },
    ...(flagFirst ? [] : [{ key: '_flag', label: 'Flag', type: 'select' as const, options: ['Mark', 'UnMark'], all: '--ALL--' }]),
    ...(dashboard ? [{ key: 'dashboard', label: 'Is Mark From Dashboard', type: 'select' as const, options: ['Yes', 'No'], all: '--ALL--', match: (row: RequestRow, value: string) => (row.data.values?.FromDashboard ?? 'No') === value }] : []),
  ], [filters, specs, dateKeys, dashboard, flagFirst, requester])
  const { applied, form } = useFilters(all, app.employees)

  // The Action filter is asked of the server, so the default Pending view loads the pending requests only, not every request ever made.
  const state = ['Pending', 'Approved', 'Rejected', 'Forcefully Approved', 'Cancelled'].includes(applied._status) ? applied._status : ''
  const reload = useCallback(() => {
    Promise.all(specs.map((item) => listRequests(item.spec.screen, state)))
      .then((lists) => setRows(lists.flat().sort((a, b) => b.id - a.id)))
      .catch((failure) => setError(failure instanceof ApiError ? failure.message : 'Could not load the approvals.'))
  }, [specs, state])
  useEffect(() => { reload() }, [reload])
  useEffect(() => { setPage(1) }, [applied, size])
  const { act, flag, remove, dialog } = useRowActions(reload)
  const filtered = useMemo(() => (rows === null ? null : rows.filter((row) => matches(row, applied, all))), [rows, applied, all])
  const selection = useState<Record<string, boolean>>({})
  const [checked, setChecked] = selection
  const [busy, setBusy] = useState(false)
  /** Every pending request the list shows (all pages, filters applied) that this login may decide. */
  const waiting = useMemo(() => (filtered ?? []).filter((row) => row.status === 'Pending' && canDecide(row)), [filtered])
  const picked = waiting.filter((row) => checked[`${row.screen}:${row.id}`])
  const { approveAll } = useApproveAll(reload, setChecked, busy, setBusy)
  const editRow = (row: RequestRow) => {
    const found = specs.find((item) => item.spec.screen === row.screen)?.spec
    if (!found?.form) return
    const values = Object.fromEntries(Object.entries(row.data.values ?? {}).map(([key, value]) => [key, String(value ?? '')]))
    setEditing({ spec: found, title: `Edit ${found.title}`, values, editId: row.id, employeeId: row.data.employeeId ? String(row.data.employeeId) : undefined })
  }
  const base = [
    { label: requester ? 'Request From' : 'Employee', cell: (row: RequestRow) => `${row.data.employee ?? '--'}${row.data.code ? ` (${row.data.code})` : ''}` },
    { label: requester ? 'Requester Details' : 'Employee Details', cell: (row: RequestRow) => <KeyValue rows={specs[0]?.spec.columns.find((column) => column.kv && column.label === 'Employee Details')?.kv?.(row.data) ?? []} /> },
    ...(requester ? [] : columns ?? []),
    ...(specs.length > 1 ? [{ label: 'Request Type', cell: (row: RequestRow) => (requester ? <>{labelOf(row.screen)}{(columns ?? []).map((column) => <div key={column.label} className="muted">{column.label}: {column.cell(row)}</div>)}</> : labelOf(row.screen)) }] : []),
    ...(requester ? [] : [{ label: 'Status', cell: (row: RequestRow) => <StatusText status={row.status} /> }, { label: 'Forwarded On', cell: (row: RequestRow) => row.data.approvals.at(-1)?.at ?? row.data.addedOn }]),
    ...(dashboard ? [{ label: 'Is Mark From Dashboard', cell: (row: RequestRow) => (row.data.values?.FromDashboard === 'Yes' ? <span className="ok">&#10003;</span> : <span className="bad">&#10007;</span>) }] : []),
  ]
  if (editing) {
    return <RequestForm spec={editing.spec} title={editing.title} preset={editing.values} editId={editing.editId} employeeId={editing.employeeId} onClose={() => setEditing(null)} onDone={() => { setEditing(null); reload() }} />
  }
  return (
    <Panel title={title} extra={<FilterToggle onClick={() => setOpen(!open)} />}>
      {open ? form : null}
      <div className="table-tools">
        <div className="tools-left"><PageSize value={size} onChange={setSize} />{countOn(checked) ? <SelectedCount count={countOn(checked)} /> : null}</div>
        <div className="toolbar-btns">
          {picked.length ? <Button onClick={() => void approveAll(picked, 'selected requests')} disabled={busy}>{`Approve Selected (${picked.length})`}</Button> : null}
          {waiting.length ? <Button onClick={() => void approveAll(waiting, 'all requests')} disabled={busy}>{busy ? 'Approving...' : `Approve All (${waiting.length})`}</Button> : null}
        </div>
      </div>
      <RequestTable selection={selection} rows={filtered} title={title} error={error} size={size} page={page} setPage={setPage} onAct={act} onFlag={flag} onDelete={remove} onEdit={editRow} extraColumns={base} showStatus={Boolean(requester)} hideAdded
        tail={requester ? { label: 'Forwarded On', cell: (row: RequestRow) => row.data.approvals.at(-1)?.at ?? row.data.addedOn } : undefined} />
      {dialog}
    </Panel>
  )
}

/** Profile and info requests reuse the employee form; submitting it files a request instead of saving. */
function EmployeeRequestForm({ spec, onClose, onDone }: { spec: Spec; onClose: () => void; onDone: () => void }) {
  const app = useApp()
  const [employeeId, setEmployeeId] = useState('')
  const info = spec.id === 'EmployeeInfoRequest'
  const send = async (body: Record<string, unknown>, extra: RequestInfo) => {
    const target = info ? app.employees.find((item) => item.id === employeeId) : undefined
    const snap = target ? snapshot(target) : {
      code: String(body.code ?? ''), punch: String(body.punch ?? ''), name: String(body.name ?? ''), country: String(body.country ?? ''), province: String(body.province ?? ''),
      city: String(body.city ?? ''), area: String(body.area ?? ''), vendor: String(body.vendor ?? ''), station: String(body.station ?? ''), sub: String(body.sub_department ?? ''),
      group: String(body.employee_group ?? ''), designation: String(body.designation ?? ''), role: String(body.role_name ?? ''), cnic: String(body.cnic ?? ''), emirates: String(body.emirates_id ?? ''), username: String(body.username ?? ''),
      department: extra.department, mAtt: body.manual_attendance ? 'Yes' : 'No', wAtt: body.web_attendance ? 'Yes' : 'No', accountStatus: String(body.account_status ?? ''),
    }
    const profile = body.profile as Record<string, unknown> | undefined
    const light = profile && JSON.stringify(profile).length > 120_000 ? { ...body, profile: { ...profile, _photo: '' } } : body
    await submitRequest(spec.screen, {
      employeeId: target?.id, employee: String(body.name ?? target?.name ?? ''), code: String(body.code ?? target?.code ?? ''), snap,
      payload: info ? { changes: extra.changes, profile: extra.profile } : light, values: info ? extra.summary : undefined,
    })
    onDone()
  }
  if (!info) return <EmployeeForm id={null} onClose={onClose} request={{ kind: 'profile', onSubmit: send }} />
  const picker = (
    <label className="field emp-pick"><span>Employee<b className="req"> *</b></span>
      <select className="input" value={employeeId} onChange={(event) => setEmployeeId(event.target.value)}>
        <option value="">Select-One</option>
        {app.employees.filter((item) => item.accountStatus === 'Active').map((item) => <option key={item.id} value={item.id} data-search={`${item.cnic} ${item.cnic.replace(/\D/g, '')} ${item.punch}`}>{item.name} ({item.code})</option>)}
      </select>
    </label>
  )
  return <EmployeeForm key={employeeId || 'none'} id={employeeId || null} onClose={onClose} request={{ kind: 'info', onSubmit: send, picker, blank: !employeeId }} />
}


const blankLine = (): WorkLine => ({ project: '', start: '', end: '', from: todayIso(), to: todayIso(), remarks: '', file: '' })

/** Work Sheet lines: one row per project worked on, with its dates, times, remarks and an attachment. */
function WorkLines({ value, onChange, projects }: { value?: string; onChange: (next: string) => void; projects: string[] }) {
  const found = parseLines(value)
  const lines = found.length ? found : [blankLine()]
  const write = (next: WorkLine[]) => onChange(JSON.stringify(next))
  const edit = (index: number, patch: Partial<WorkLine>) => write(lines.map((line, at) => (at === index ? { ...line, ...patch } : line)))
  return (
    <div className="worklines">
      <table className="wide slim">
        <thead><tr><th>S#</th><th>Project</th><th>Start Date</th><th>End Date</th><th>Start Time</th><th>End Time</th><th>Remarks</th><th>Attachment</th><th>Delete</th></tr></thead>
        <tbody>
          {lines.map((line, index) => (
            <tr key={index}>
              <td>{index + 1}</td>
              <td><select className="input" aria-label="Project" value={line.project} onChange={(event) => edit(index, { project: event.target.value })}><option value="">Select One</option>{projects.map((item) => <option key={item}>{item}</option>)}</select></td>
              <td><input className="input" type="date" aria-label="Start date" value={line.from} onChange={(event) => edit(index, { from: event.target.value })} /></td>
              <td><input className="input" type="date" aria-label="End date" value={line.to} min={line.from} onChange={(event) => edit(index, { to: event.target.value })} /></td>
              <td><input className="input" type="time" aria-label="Start time" value={line.start} onChange={(event) => edit(index, { start: event.target.value })} /></td>
              <td><input className="input" type="time" aria-label="End time" value={line.end} onChange={(event) => edit(index, { end: event.target.value })} /></td>
              <td><input className="input" aria-label="Remarks" value={line.remarks} placeholder="Remarks" onChange={(event) => edit(index, { remarks: event.target.value })} /></td>
              <td><label className="file-mini"><input type="file" hidden onChange={(event) => edit(index, { file: event.target.files?.[0]?.name ?? '' })} />{line.file || 'No File'}</label></td>
              <td><button type="button" className="link-btn" disabled={lines.length === 1} onClick={() => write(lines.filter((_item, at) => at !== index))}>Delete</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <button type="button" className="link-btn" onClick={() => write([...lines, blankLine()])}>&#10010; Add New Line</button>
    </div>
  )
}


/** "Employee Attendance Details For Shift": the planned and actual times of the two employees over the days asked for. */
function ShiftDetails({ people, from, to }: { people: (Employee | undefined)[]; from?: string; to?: string }) {
  const [rows, setRows] = useState<DayRow[] | null>(null)
  const key = `${people.map((item) => item?.code ?? '').join('|')}|${from}|${to}`
  useEffect(() => {
    const picked = people.filter((item): item is Employee => Boolean(item))
    const start = toIso(from), end = toIso(to)
    if (!picked.length || !start || !end || end < start) { setRows([]); return }
    const last = new Date(Date.parse(start) + 30 * 86400000).toISOString().slice(0, 10)
    let stale = false
    setRows(null)
    Promise.all(picked.map((item) => listDays(query({ code: item.code, from_date: start, to_date: end < last ? end : last, size: 62 })).then((page) => page.items).catch(() => [] as DayRow[])))
      .then((lists) => { if (!stale) setRows(lists.flat()) })
    return () => { stale = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return (
    <div className="req-history">
      <h4>Employee Attendance Details For Shift</h4>
      <table className="wide slim">
        <thead><tr><th>Employee</th><th>Shift Name</th><th>Schedule In</th><th>Schedule Out</th><th>Actual In</th><th>Actual Out</th></tr></thead>
        <tbody>
          {(rows ?? []).map((row) => <tr key={`${row.employee_id}|${row.day}`}><td>{row.name}<div className="muted">{displayDate(row.day)}</div></td><td>{row.shift || '--'}</td><td>{row.schedule_in || '--'}</td><td>{row.schedule_out || '--'}</td><td>{row.time_in || '--'}</td><td>{row.time_out || '--'}</td></tr>)}
          {rows === null ? <tr><td colSpan={6} className="empty"><Loading /></td></tr> : rows.length ? null : <tr><td colSpan={6} className="empty">No Record Found</td></tr>}
        </tbody>
      </table>
    </div>
  )
}


type GenericLine = Record<string, string>
const parseGeneric = (text?: string): GenericLine[] => { try { const found = JSON.parse(text ?? '[]'); return Array.isArray(found) ? found : [] } catch { return [] } }

/** Lines of a request form (tax adjustment, reimbursement ...): a small table with Add New Line and Delete. */
function GenericLines({ field, value, onChange }: { field: Field; value?: string; onChange: (next: string) => void }) {
  const columns = field.lineColumns ?? []
  const blankLine = (): GenericLine => Object.fromEntries(columns.map((column) => [column.key, column.initial === 'today' ? todayIso() : column.initial ?? '']))
  const found = parseGeneric(value)
  const lines = found.length ? found : [blankLine()]
  const write = (next: GenericLine[]) => onChange(JSON.stringify(next))
  const edit = (index: number, key: string, text: string) => write(lines.map((line, at) => (at === index ? { ...line, [key]: text } : line)))
  const total = lines.reduce((sum, line) => sum + (Number(line[columns.find((column) => column.type === 'number')?.key ?? 'amount']) || 0), 0)
  return (
    <div className="worklines">
      <table className="wide slim">
        <thead><tr><th>S#</th>{columns.map((column) => <th key={column.key}>{column.label}</th>)}<th>Delete</th></tr></thead>
        <tbody>
          {lines.map((line, index) => (
            <tr key={index}>
              <td>{index + 1}</td>
              {columns.map((column) => (
                <td key={column.key}>
                  {column.type === 'select'
                    ? <select className="input" aria-label={column.label} value={line[column.key] ?? ''} onChange={(event) => edit(index, column.key, event.target.value)}><option value="">Select One</option>{(column.options ?? []).map((option) => <option key={option}>{option}</option>)}</select>
                    : <input className="input" type={column.type ?? 'text'} aria-label={column.label} placeholder={column.placeholder ?? column.label} min={column.type === 'number' ? 0 : undefined} value={line[column.key] ?? ''} onChange={(event) => edit(index, column.key, event.target.value)} />}
                </td>
              ))}
              <td><button type="button" className="link-btn" disabled={lines.length === 1} onClick={() => write(lines.filter((_item, at) => at !== index))}>Delete</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="lines-foot"><button type="button" className="link-btn" onClick={() => write([...lines, blankLine()])}>&#10010; Add New Line</button>{field.sumKey ? <b>Total: {total.toLocaleString('en-US', { minimumFractionDigits: 2 })}</b> : null}</div>
    </div>
  )
}
