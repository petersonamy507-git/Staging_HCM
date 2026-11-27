import { MultiFilter } from '../ui/MultiSelect'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { distinct } from '../../data/catalog'
import { approvalLabel, SPECS } from '../../data/requests'
import { ApiError } from '../../lib/api'
import { decideRequest, listRequests, type RequestRow } from '../../lib/requests'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { DataTable } from '../ui/DataTable'
import { FilterToggle, KeyValue, PageSize, StatusText } from '../ui/Feedback'
import { Panel } from '../ui/Panel'
import { MenuButton, MenuNote, RecordMenu } from '../lists/RecordMenu'
import { canDecide, RequestView, useRowActions } from './RequestPage'
import { Loading } from '../ui/Loading'
import { onlyLetters } from '../../lib/inputRules'

const SCOPE = ['country', 'province', 'city', 'area', 'vendor', 'station', 'department', 'sub', 'group'] as const
const LABELS: Record<string, string> = { country: 'Country', province: 'Province', city: 'City', area: 'Area', vendor: 'Vendor', station: 'Station', department: 'Department', sub: 'Sub Department', group: 'Employee Group' }
const KINDS = SPECS.map((spec) => ({ screen: spec.screen, title: spec.title.replace(' Request', ''), id: spec.id }))

const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const SHORT_MONTHS = MONTH_NAMES.map((name) => name.slice(0, 3))

type Row = RequestRow & { kind: string }

/** The day a request was added, from its "04-Nov-2026 12:21 PM" stamp, as yyyy-mm-dd ('' when it cannot be read). */
function addedDay(stamp?: string) {
  const found = /^(\d{1,2})-([A-Za-z]{3})-(\d{4})/.exec(stamp ?? '')
  const month = found ? SHORT_MONTHS.indexOf(found[2][0].toUpperCase() + found[2].slice(1).toLowerCase()) : -1
  return found && month >= 0 ? `${found[3]}-${String(month + 1).padStart(2, '0')}-${found[1].padStart(2, '0')}` : ''
}

export function EmployeeApprovals() {
  const app = useApp()
  const blank: Record<string, string> = { ...Object.fromEntries(SCOPE.map((key) => [key, '--ALL--'])), code: '', name: '', type: 'ALL', action: 'Pending', flag: '--ALL--', month: 'ALL', year: 'ALL', from: '', to: '' }
  const [rows, setRows] = useState<Row[] | null>(null)
  const [error, setError] = useState('')
  const [draft, setDraft] = useState(blank)
  const [applied, setApplied] = useState(blank)
  const [open, setOpen] = useState(true)
  const [size, setSize] = useState(10)
  const [page, setPage] = useState(1)
  const [view, setView] = useState<Row | null>(null)
  const [busy, setBusy] = useState(false)
  const [checked, setChecked] = useState<Record<string, boolean>>({})

  const reload = useCallback(() => {
    Promise.all(KINDS.map(async (kind) => (await listRequests(kind.screen)).map((row) => ({ ...row, kind: kind.title }))))
      .then((lists) => setRows(lists.flat().sort((a, b) => b.id - a.id)))
      .catch((failure) => setError(failure instanceof ApiError ? failure.message : 'Could not load the approvals.'))
  }, [])
  useEffect(() => { reload() }, [reload])

  const filtered = useMemo(() => (rows ?? []).filter((row) => {
    const snap = row.data.snap ?? {}
    for (const key of SCOPE) if (applied[key] !== '--ALL--' && !applied[key].split('|').includes(snap[key] ?? '')) return false
    if (applied.code && !(row.data.code ?? '').toLowerCase().includes(applied.code.toLowerCase())) return false
    if (applied.name && !(row.data.employee ?? '').toLowerCase().includes(applied.name.toLowerCase())) return false
    if (applied.type !== 'ALL' && row.kind !== applied.type) return false
    if (applied.action !== 'ALL' && row.status !== applied.action) return false
    if (applied.flag !== '--ALL--' && (row.data.flag ?? 'No') !== applied.flag) return false
    const day = addedDay(row.data.addedOn)
    if (applied.year !== 'ALL' && !day.startsWith(`${applied.year}-`)) return false
    if (applied.month !== 'ALL' && day.slice(5, 7) !== String(MONTH_NAMES.indexOf(applied.month) + 1).padStart(2, '0')) return false
    if (applied.from && (!day || day < applied.from)) return false
    if (applied.to && (!day || day > applied.to)) return false
    return true
  }), [rows, applied])
  const years = useMemo(() => [...new Set((rows ?? []).map((row) => addedDay(row.data.addedOn).slice(0, 4)).filter(Boolean))].sort().reverse(), [rows])
  const pages = Math.max(1, Math.ceil(filtered.length / size))
  const current = Math.min(page, pages)
  const visible = filtered.slice((current - 1) * size, current * size)
  useEffect(() => { setPage(1) }, [applied, size])

  const { act, remove, dialog } = useRowActions(reload)
  const set = (key: string, value: string) => setDraft((state) => ({ ...state, [key]: value }))

  /** Every pending request the list shows (all pages, with the filters applied) that this login may decide. */
  const waiting = useMemo(() => filtered.filter((row) => row.status === 'Pending' && canDecide(row)), [filtered])
  const keyOf = (row: Row) => `${row.screen}:${row.id}`
  const picked = waiting.filter((row) => checked[keyOf(row)])
  const allChecked = visible.length > 0 && visible.every((row) => checked[keyOf(row)])
  const approve = async (list: Row[], what: string) => {
    if (!list.length || busy) return
    if (!await app.confirm({ title: `Approve ${what}`, message: `Approve ${list.length} pending request${list.length === 1 ? '' : 's'}? Each one moves on exactly as if you approved it by itself.`, confirmLabel: 'Approve' })) return
    setBusy(true)
    let done = 0
    let failed = 0
    let first = ''
    for (const row of list) {
      try { await decideRequest(row.screen, row.id, 'Approved'); done += 1 } catch (failure) { failed += 1; if (!first && failure instanceof ApiError) first = failure.message }
    }
    setBusy(false)
    setChecked({})
    app.notify(failed ? `${done} approved, ${failed} could not be approved.${first ? ` ${first}` : ''}` : `${done} request${done === 1 ? '' : 's'} approved.`, failed ? 'bad' : undefined)
    reload()
    if (done) void app.reloadEmployees()
  }

  return (
    <Panel title="Employee Approvals" extra={<FilterToggle onClick={() => setOpen(!open)} />}>
      {open ? (
        <form onSubmit={(event) => { event.preventDefault(); setApplied(draft); setDraft(blank) }}>
          <div className="filters">
            {SCOPE.map((key) => (
              <div key={key} className="field"><span>{LABELS[key]}</span>
                <MultiFilter label={LABELS[key]} value={draft[key]} options={distinct(app.employees, key)} onChange={(next) => set(key, next)} />
              </div>
            ))}
            <label className="field"><span>Employee Code</span><input className="input" value={draft.code} placeholder="Employee Code" onChange={(event) => set('code', event.target.value)} /></label>
            <label className="field"><span>Employee Name</span><input className="input" value={draft.name} placeholder="Employee Name" onChange={(event) => set('name', onlyLetters(event.target.value))} /></label>
            <label className="field"><span>Request Type</span>
              <select className="input" value={draft.type} onChange={(event) => set('type', event.target.value)}><option>ALL</option>{KINDS.map((kind) => <option key={kind.id}>{kind.title}</option>)}</select>
            </label>
            <label className="field"><span>Action</span>
              <select className="input" value={draft.action} onChange={(event) => set('action', event.target.value)}>{['ALL', 'Pending', 'Approved', 'Rejected', 'Cancelled'].map((item) => <option key={item}>{item}</option>)}</select>
            </label>
            <label className="field"><span>Flag</span>
              <select className="input" value={draft.flag} onChange={(event) => set('flag', event.target.value)}>{['--ALL--', 'Yes', 'No'].map((item) => <option key={item}>{item}</option>)}</select>
            </label>
            <label className="field"><span>Month</span>
              <select className="input" value={draft.month} onChange={(event) => set('month', event.target.value)}><option>ALL</option>{MONTH_NAMES.map((item) => <option key={item}>{item}</option>)}</select>
            </label>
            <label className="field"><span>Year</span>
              <select className="input" value={draft.year} onChange={(event) => set('year', event.target.value)}><option>ALL</option>{years.map((item) => <option key={item}>{item}</option>)}</select>
            </label>
            <label className="field"><span>From Date</span><input className="input" type="date" value={draft.from} max={draft.to || undefined} onChange={(event) => set('from', event.target.value)} /></label>
            <label className="field"><span>To Date</span><input className="input" type="date" value={draft.to} min={draft.from || undefined} onChange={(event) => set('to', event.target.value)} /></label>
          </div>
          <div className="filter-actions">
            <Button type="submit">Apply</Button>
            <Button variant="ghost" onClick={() => { setDraft(blank); setApplied(blank) }}>Clear Filters</Button>
          </div>
        </form>
      ) : null}
      <div className="table-tools">
        <PageSize value={size} onChange={setSize} />
        <div className="toolbar-btns">
          {picked.length ? <Button onClick={() => approve(picked, 'selected requests')} disabled={busy}>{`Approve Selected (${picked.length})`}</Button> : null}
          {waiting.length ? <Button onClick={() => approve(waiting, 'all requests')} disabled={busy}>{busy ? 'Approving...' : `Approve All (${waiting.length})`}</Button> : null}
        </div>
      </div>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <DataTable
        wide
        empty={rows === null && !error ? <Loading /> : 'No Record Found'}
        columns={[<input key="all" type="checkbox" aria-label="Select all" checked={allChecked} onChange={(event) => setChecked((state) => ({ ...state, ...Object.fromEntries(visible.map((row) => [keyOf(row), event.target.checked])) }))} />, 'S#', 'Request From', 'Requester Details', 'Request Type', 'Status', 'Details', 'Approvals', 'Forwarded On', 'Action']}
        rows={visible.map((row, index) => [
          <input key="c" type="checkbox" aria-label="Select request" checked={Boolean(checked[keyOf(row)])} onChange={(event) => setChecked((state) => ({ ...state, [keyOf(row)]: event.target.checked }))} />,
          (current - 1) * size + index + 1,
          `${row.data.employee ?? '--'}${row.data.code ? ` (${row.data.code})` : ''}`,
          <KeyValue key="r" rows={[['Added By', row.data.addedBy], ['Department', row.data.snap?.department ?? '--'], ['Station', row.data.snap?.station ?? '--']]} />,
          row.kind,
          <StatusText key="s" status={row.status} />,
          <button key="d" type="button" className="linkish" onClick={() => setView(row)}>View</button>,
          approvalLabel(row.data),
          row.data.addedOn,
          <RecordMenu key="m" token={`approval:${row.screen}:${row.id}`}>
            <MenuButton onClick={() => { app.patch({ rowMenu: null }); setView(row) }}>View</MenuButton>
            {canDecide(row) ? <MenuButton onClick={() => act(row, 'Approved')}>Approve</MenuButton> : null}
            {canDecide(row) ? <MenuButton onClick={() => act(row, 'Rejected')}>Reject</MenuButton> : null}
            {row.can_cancel ?? (row.mine && row.status === 'Pending') ? <MenuButton onClick={() => act(row, 'Cancelled')}>Cancel Request</MenuButton> : null}
            {row.can_delete ? <MenuButton onClick={() => remove(row)}>Delete</MenuButton> : null}
            {row.held_by ? <MenuNote>Cannot delete or cancel: the payroll of {row.held_by} is saved. Unsave it on Process Payroll first.</MenuNote> : null}
          </RecordMenu>,
        ])}
      />
      {filtered.length ? (
        <div className="log-pager">
          <span>Records {(current - 1) * size + 1} - {Math.min(current * size, filtered.length)} of {filtered.length}</span>
          <div>
            <button type="button" disabled={current === 1} onClick={() => setPage(current - 1)}>Previous</button>
            <button type="button" className="on">{current}</button>
            <button type="button" disabled={current === pages} onClick={() => setPage(current + 1)}>Next</button>
          </div>
        </div>
      ) : null}
      {view ? <RequestView row={view} title={view.kind} onClose={() => setView(null)} /> : null}
      {dialog}
    </Panel>
  )
}
