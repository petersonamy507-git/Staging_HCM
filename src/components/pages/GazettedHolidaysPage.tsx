import { useCallback, useEffect, useMemo, useState } from 'react'
import { ApiError, api, apiAll } from '../../lib/api'
import { displayDate, formatStamp, toIso, todayIso } from '../../lib/dates'
import { useApp } from '../../state/AppProvider'
import { Bookmark } from '../lists/CatalogTable'
import { MenuButton, RecordMenu } from '../lists/RecordMenu'
import { Button } from '../ui/Button'
import { KeyValue } from '../ui/Feedback'
import { Modal } from '../ui/Modal'
import { Loading } from '../ui/Loading'
import { MultiSelect } from '../ui/MultiSelect'
import { Panel } from '../ui/Panel'

const SCREEN = 'gazettedHolidays'
const ALL = '--ALL--'
const TYPES = ['Public Holiday', 'National Holiday', 'Religious Holiday', 'Optional Holiday', 'Special Holiday']
const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const SIZES = [10, 25, 50, 100]

/** Who a holiday is for: each list left empty means everybody. */
const SCOPES: [string, string][] = [
  ['country', 'Country'], ['province', 'Province'], ['city', 'City'], ['area', 'Area'], ['station', 'Station'], ['department', 'Department'],
  ['employee_group', 'Employee Group'], ['employee_status', 'Employee Status'], ['religion', 'Employee Religion'],
]

type Scope = Record<string, string[]>
type Extra = Record<string, string | string[] | undefined>
type Rec = { id: number; cells: unknown[]; status: string; created_by: string; modified_by: string; created_at: string; updated_at: string }
type Holiday = { id: number; title: string; date: string; stations: string; status: string; extra: Extra; by: string; at: string; modifiedBy: string; modifiedAt: string }
type Draft = { title: string; date: string; holiday_type: string; special: string; send_email: string; description: string; status: string; scope: Scope; exempted: string[] }
type Filters = { title: string; year: string; month: string; flag: string; type: string; scope: Record<string, string> }

const blankScope = (): Scope => Object.fromEntries(SCOPES.map(([key]) => [key, [] as string[]]))
const blankDraft = (): Draft => ({ title: '', date: todayIso(), holiday_type: TYPES[0], special: 'No', send_email: 'No', description: '', status: 'Active', scope: blankScope(), exempted: [] })
const blankFilters = (): Filters => ({ title: '', year: '', month: '', flag: '', type: '', scope: Object.fromEntries(SCOPES.map(([key]) => [key, ''])) })

const textOf = (extra: Extra, key: string) => (typeof extra[key] === 'string' ? (extra[key] as string) : '')

function toHoliday(rec: Rec): Holiday {
  const extra = rec.cells[4] && typeof rec.cells[4] === 'object' ? (rec.cells[4] as Extra) : {}
  return { id: rec.id, title: String(rec.cells[0] ?? ''), date: toIso(String(rec.cells[1] ?? '')), stations: String(rec.cells[2] ?? ''), status: rec.status || String(rec.cells[3] ?? ''), extra, by: rec.created_by, at: rec.created_at, modifiedBy: rec.modified_by, modifiedAt: rec.updated_at }
}

/** The holiday's scope for one field. Station also lives in the third column (the one attendance reads), so it falls back to that. */
function scopeOf(holiday: Holiday, key: string): string[] {
  const listed = holiday.extra[key]
  if (Array.isArray(listed) && listed.length) return listed
  if (key === 'station') return holiday.stations.split(/[,;]/).map((part) => part.trim()).filter((part) => part && part !== ALL && part !== '--')
  return []
}

/** Organization > Gazetted Holidays: the company's public holidays, who each is for, with the filters of the original screen. */
export function GazettedHolidaysPage() {
  const app = useApp()
  const [items, setItems] = useState<Holiday[] | null>(null)
  const [choices, setChoices] = useState<Record<string, string[]>>({})
  const [draftFilters, setDraftFilters] = useState<Filters>(blankFilters)
  const [filters, setFilters] = useState<Filters>(blankFilters)
  const [size, setSize] = useState(10)
  const [page, setPage] = useState(1)
  const [editing, setEditing] = useState<{ id: number | null; draft: Draft } | null>(null)
  const [viewing, setViewing] = useState<Holiday | null>(null)
  const [marks, setMarks] = useState<Record<number, boolean>>({})

  const load = useCallback(() => apiAll<Rec>(`/records/${SCREEN}`).then((rows) => setItems(rows.map(toHoliday))).catch(() => setItems([])), [])
  useEffect(() => { void load() }, [load])
  useEffect(() => { api<Record<string, string[]>>('/dashboard/options').then(setChoices).catch(() => setChoices({})) }, [])
  useEffect(() => { setPage(1) }, [filters, size])

  const years = useMemo(() => [...new Set((items ?? []).map((item) => item.date.slice(0, 4)).filter(Boolean))].sort().reverse(), [items])
  const shown = useMemo(() => (items ?? []).filter((item) => {
    if (filters.title && !item.title.toLowerCase().includes(filters.title.trim().toLowerCase())) return false
    if (filters.year && item.date.slice(0, 4) !== filters.year) return false
    if (filters.month && item.date.slice(5, 7) !== filters.month) return false
    if (filters.flag === 'Mark' && !marks[item.id]) return false
    if (filters.flag === 'UnMark' && marks[item.id]) return false
    if (filters.type && textOf(item.extra, 'holiday_type') !== filters.type) return false
    return SCOPES.every(([key]) => {
      const wanted = filters.scope[key]
      if (!wanted) return true
      const covered = scopeOf(item, key)
      return !covered.length || covered.includes(wanted)
    })
  }).sort((a, b) => b.date.localeCompare(a.date)), [items, filters, marks])
  const pages = Math.max(1, Math.ceil(shown.length / size))
  const rows = shown.slice((page - 1) * size, page * size)

  const fail = (failure: unknown, fallback: string) => app.notify(failure instanceof ApiError ? failure.message : fallback, 'bad')
  const edit = (item: Holiday) => setEditing({
    id: item.id,
    draft: {
      title: item.title, date: item.date, holiday_type: textOf(item.extra, 'holiday_type') || TYPES[0], special: textOf(item.extra, 'special') || 'No', send_email: textOf(item.extra, 'send_email') || 'No', description: textOf(item.extra, 'description'), status: item.status || 'Active', exempted: Array.isArray(item.extra.exempted) ? item.extra.exempted : [],
      scope: Object.fromEntries(SCOPES.map(([key]) => [key, scopeOf(item, key)])),
    },
  })
  const toggle = async (item: Holiday) => {
    const status = item.status === 'Active' ? 'Inactive' : 'Active'
    try {
      await api(`/records/${SCREEN}/${item.id}`, { method: 'PUT', body: { cells: [item.title, displayDate(item.date), item.stations, status, item.extra], status } })
      void load()
    } catch (failure) { fail(failure, 'Could not change the holiday.') }
  }
  const remove = async (item: Holiday) => {
    if (!await app.confirm({ title: 'Delete holiday', message: `Delete "${item.title}"?`, confirmLabel: 'Delete' })) return
    try { await api(`/records/${SCREEN}/${item.id}`, { method: 'DELETE' }); app.notify('Holiday deleted.'); void load() } catch (failure) { fail(failure, 'Could not delete the holiday.') }
  }

  if (editing) return <HolidayForm id={editing.id} initial={editing.draft} choices={choices} onBack={() => setEditing(null)} onSaved={() => { setEditing(null); void load() }} />

  const setScopeFilter = (key: string, value: string) => setDraftFilters((current) => ({ ...current, scope: { ...current.scope, [key]: value } }))
  return (
    <Panel title="Gazetted Holidays">
      <section className="card dash-filters">
        <div className="filters holiday-filters">
          {SCOPES.map(([key, label]) => (
            <label className="field" key={key}><span>{label}</span>
              <select className="input" value={draftFilters.scope[key]} onChange={(event) => setScopeFilter(key, event.target.value)}><option value="">--ALL--</option>{(choices[key] ?? []).map((value) => <option key={value}>{value}</option>)}</select>
            </label>
          ))}
          <label className="field"><span>Title</span><input className="input" value={draftFilters.title} placeholder="Holiday title" onChange={(event) => setDraftFilters({ ...draftFilters, title: event.target.value })} onKeyDown={(event) => { if (event.key === 'Enter') setFilters(draftFilters) }} /></label>
          <label className="field"><span>Year</span>
            <select className="input" value={draftFilters.year} onChange={(event) => setDraftFilters({ ...draftFilters, year: event.target.value })}><option value="">--ALL--</option>{years.map((year) => <option key={year}>{year}</option>)}</select>
          </label>
          <label className="field"><span>Month</span>
            <select className="input" value={draftFilters.month} onChange={(event) => setDraftFilters({ ...draftFilters, month: event.target.value })}>
              <option value="">--ALL--</option>{MONTH_NAMES.map((name, index) => <option key={name} value={String(index + 1).padStart(2, '0')}>{name}</option>)}
            </select>
          </label>
          <label className="field"><span>Flag</span>
            <select className="input" value={draftFilters.flag} onChange={(event) => setDraftFilters({ ...draftFilters, flag: event.target.value })}><option value="">--ALL--</option><option>Mark</option><option>UnMark</option></select>
          </label>
          <label className="field"><span>Holiday Type</span>
            <select className="input" value={draftFilters.type} onChange={(event) => setDraftFilters({ ...draftFilters, type: event.target.value })}><option value="">--ALL--</option>{TYPES.map((type) => <option key={type}>{type}</option>)}</select>
          </label>
        </div>
        <div className="filter-actions"><Button onClick={() => setFilters(draftFilters)}>Apply</Button><Button variant="ghost" onClick={() => { setDraftFilters(blankFilters()); setFilters(blankFilters()) }}>Clear Filters</Button></div>
      </section>
      <div className="table-tools">
        <label className="page-size">Show <select className="input mini" value={size} onChange={(event) => setSize(Number(event.target.value))}>{SIZES.map((item) => <option key={item}>{item}</option>)}</select> Records</label>
        <div className="toolbar-btns"><Button onClick={() => setEditing({ id: null, draft: blankDraft() })}>Add New Gazetted Holiday</Button></div>
      </div>
      <div className="table-wrap">
        <table className="wide slim">
          <thead><tr><th /><th>S#</th><th>Title</th><th>Date</th><th>Added On</th><th>Modified On</th><th>Details</th><th>Special Holiday</th><th>Action</th></tr></thead>
          <tbody>
            {rows.map((item, index) => (
              <tr key={item.id} className={marks[item.id] ? 'marked' : undefined}>
                <td><Bookmark on={Boolean(marks[item.id])} onClick={() => setMarks((current) => ({ ...current, [item.id]: !current[item.id] }))} /></td>
                <td>{(page - 1) * size + index + 1}</td>
                <td>{item.title}</td><td>{displayDate(item.date) || '--'}</td>
                <td>{item.at ? <>{formatStamp(item.at)}{item.by ? <><br /><span>By </span><b className="log-name">{item.by}</b></> : null}</> : '--'}</td>
                <td>{item.modifiedBy ? <>{formatStamp(item.modifiedAt)}<br /><span>By </span><b className="log-name">{item.modifiedBy}</b></> : '--'}</td>
                <td><button type="button" className="icon-hit" aria-label="Details" onClick={() => setViewing(item)}><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M7 3h7l5 5v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z" /><path d="M14 3v6h6" /></svg></button></td>
                <td>{textOf(item.extra, 'special') === 'Yes' ? <span className="ok">&#10003;</span> : ''}</td>
                <td>
                  <RecordMenu token={`holiday-${item.id}`}>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); edit(item) }}>Edit</MenuButton>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); void toggle(item) }}>{item.status === 'Active' ? 'Deactivate' : 'Activate'}</MenuButton>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); void remove(item) }}>Delete</MenuButton>
                  </RecordMenu>
                </td>
              </tr>
            ))}
            {items === null ? <tr><td colSpan={9} className="empty"><Loading /></td></tr> : rows.length ? null : <tr><td colSpan={9} className="empty">No Record Found</td></tr>}
          </tbody>
        </table>
      </div>
      <div className="log-pager">
        <span>Records {shown.length ? (page - 1) * size + 1 : 0} - {Math.min(page * size, shown.length)} of {shown.length}</span>
        <div>
          <button type="button" disabled={page === 1} onClick={() => setPage(1)}>First</button>
          <button type="button" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
          <button type="button" className="on">{page}</button>
          <button type="button" disabled={page === pages} onClick={() => setPage(page + 1)}>Next</button>
          <button type="button" disabled={page === pages} onClick={() => setPage(pages)}>Last</button>
        </div>
      </div>
      {viewing ? (
        <Modal title={viewing.title} wide onClose={() => setViewing(null)}>
          <KeyValue rows={[['Date', displayDate(viewing.date) || '--'], ['Status', viewing.status || '--'], ['Holiday Type', textOf(viewing.extra, 'holiday_type') || '--'], ['Special Holiday', textOf(viewing.extra, 'special') || 'No'], ['Stations', viewing.stations || ALL],
            ...SCOPES.filter(([key]) => key !== 'station' && scopeOf(viewing, key).length).map(([key, label]) => [label, scopeOf(viewing, key).join(', ')] as [string, string]),
            ['Exempted Employees', Array.isArray(viewing.extra.exempted) && viewing.extra.exempted.length ? viewing.extra.exempted.join(', ') : '--'], ['Send Email', textOf(viewing.extra, 'send_email') || 'No'], ['Description', textOf(viewing.extra, 'description') || '--']]} />
        </Modal>
      ) : null}
    </Panel>
  )
}

/** Add or edit a holiday: its title and date, what kind it is and who it is for (empty = everybody). */
function HolidayForm({ id, initial, choices, onBack, onSaved }: { id: number | null; initial: Draft; choices: Record<string, string[]>; onBack: () => void; onSaved: () => void }) {
  const app = useApp()
  const [draft, setDraft] = useState<Draft>(initial)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const people = useMemo(() => app.employees.filter((employee) => employee.accountStatus === 'Active').map((employee) => `${employee.name} (${employee.code})`), [app.employees])
  const codeOf = (label: string) => /\(([^()]+)\)\s*$/.exec(label)?.[1] ?? label

  const submit = async () => {
    if (!draft.title.trim()) { setError('Enter the holiday title.'); return }
    if (!draft.date) { setError('Choose the holiday date.'); return }
    setBusy(true)
    setError('')
    const stations = draft.scope.station.length ? draft.scope.station.join(', ') : ALL
    const extra: Extra = { ...draft.scope, holiday_type: draft.holiday_type, special: draft.special, send_email: draft.send_email, exempted: draft.exempted, description: draft.description.trim() }
    try {
      await api(id ? `/records/${SCREEN}/${id}` : `/records/${SCREEN}`, { method: id ? 'PUT' : 'POST', body: { cells: [draft.title.trim(), displayDate(draft.date), stations, draft.status, extra], status: draft.status } })
      app.notify(id ? 'Holiday updated.' : 'Holiday added.')
      onSaved()
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not save the holiday.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel padded title={id ? 'Edit Gazetted Holiday' : 'Add Gazetted Holiday'} extra={<button type="button" className="link-btn" onClick={onBack}>&laquo; Back</button>}>
      <div className="poll-form narrow-form">
        <div className="form-grid">
          <label className="field"><span>Title<b className="req"> *</b></span><input className="input" value={draft.title} placeholder="Title" onChange={(event) => setDraft({ ...draft, title: event.target.value })} /></label>
          <label className="field"><span>Date<b className="req"> *</b></span><input className="input" type="date" value={draft.date} onChange={(event) => setDraft({ ...draft, date: event.target.value })} /></label>
          {(['country', 'province', 'city', 'area', 'station', 'department', 'employee_group', 'religion', 'employee_status'] as const).map((key) => {
            const label = SCOPES.find(([scopeKey]) => scopeKey === key)?.[1] ?? key
            return <label className="field" key={key}><span>{label}{['station', 'department', 'employee_group', 'employee_status'].includes(key) ? <b className="req"> *</b> : null}</span><MultiSelect label={label} value={draft.scope[key]} options={choices[key] ?? []} onChange={(next) => setDraft({ ...draft, scope: { ...draft.scope, [key]: next } })} /></label>
          })}
          <label className="field"><span>Exempted Employees</span><MultiSelect label="Exempted Employees" value={draft.exempted.map((code) => people.find((label) => codeOf(label) === code) ?? code)} options={people} onChange={(next) => setDraft({ ...draft, exempted: next.map(codeOf) })} /></label>
          <label className="field"><span>Send Email</span>
            <select className="input" value={draft.send_email} onChange={(event) => setDraft({ ...draft, send_email: event.target.value })}><option>No</option><option>Yes</option></select>
          </label>
          <label className="field"><span>Is Special Holiday?</span>
            <select className="input" value={draft.special} onChange={(event) => setDraft({ ...draft, special: event.target.value })}><option>No</option><option>Yes</option></select>
          </label>
          <label className="field"><span>Holiday Type</span>
            <select className="input" value={draft.holiday_type} onChange={(event) => setDraft({ ...draft, holiday_type: event.target.value })}>{TYPES.map((type) => <option key={type}>{type}</option>)}</select>
          </label>
          <label className="field"><span>Status</span>
            <select className="input" value={draft.status} onChange={(event) => setDraft({ ...draft, status: event.target.value })}><option>Active</option><option>Inactive</option></select>
          </label>
        </div>
        <label className="field"><span>Description</span><textarea className="input" rows={6} value={draft.description} onChange={(event) => setDraft({ ...draft, description: event.target.value })} /></label>
        {error ? <p className="form-error" role="alert">{error}</p> : null}
        <div className="filter-actions"><Button onClick={() => void submit()} disabled={busy}>{busy ? 'Saving…' : 'Submit'}</Button></div>
      </div>
    </Panel>
  )
}
