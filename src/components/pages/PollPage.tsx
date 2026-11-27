import { useCallback, useEffect, useMemo, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { displayDate, formatStamp, todayIso } from '../../lib/dates'
import { useApp } from '../../state/AppProvider'
import { Bookmark } from '../lists/CatalogTable'
import { MenuButton, RecordMenu } from '../lists/RecordMenu'
import { Button } from '../ui/Button'
import { KeyValue } from '../ui/Feedback'
import { Loading } from '../ui/Loading'
import { Modal } from '../ui/Modal'
import { MultiSelect } from '../ui/MultiSelect'
import { Panel } from '../ui/Panel'

type Audience = Record<string, string[] | string> & { gender: string; exempted: string[]; send_email: string }
type Poll = {
  id: number; title: string; start_date: string; ends_on: string; status: string; added_by: string; question: string; options: string[] | null
  votes: Record<string, number>; can_vote: boolean; audience: Audience | null; created_at: string | null; updated_at: string | null
}
type Draft = { title: string; start_date: string; ends_on: string; question: string; options: string[]; audience: Audience }

const LIST_AUDIENCE: [string, string, string][] = [
  ['employee_status', 'Employee Status', 'employee_status'], ['country', 'Country', 'country'], ['province', 'Province', 'province'], ['city', 'City', 'city'], ['area', 'Area', 'area'],
  ['station', 'Station', 'station'], ['department', 'Department', 'department'], ['employee_group', 'Employee Group', 'employee_group'], ['designation', 'Designation', 'designation'],
]
const blankAudience = (): Audience => ({ employee_status: [], country: [], province: [], city: [], area: [], station: [], department: [], employee_group: [], designation: [], gender: 'ALL', exempted: [], send_email: 'No' })
const blank = (): Draft => ({ title: '', start_date: todayIso(), ends_on: todayIso(), question: '', options: ['', ''], audience: blankAudience() })
const SIZES = [10, 25, 50, 100]

const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
type PollFilters = { title: string; year: string; month: string; status: string; flag: string }
const blankFilters = (): PollFilters => ({ title: '', year: 'ALL', month: 'ALL', status: '--ALL--', flag: '--ALL--' })

/** What the audience is, in a few words ("All" when nothing narrows it). */
function audienceText(audience: Audience | null) {
  if (!audience) return 'All'
  const parts = LIST_AUDIENCE.filter(([key]) => (audience[key] as string[] | undefined)?.length).map(([key, label]) => `${label}: ${(audience[key] as string[]).join(', ')}`)
  if (audience.gender && audience.gender !== 'ALL') parts.push(`Gender: ${audience.gender}`)
  return parts.length ? parts.join('; ') : 'All'
}

/** Organization > Poll: the polls HR runs (who they are for, the question and its options), with results. */
export function PollPage() {
  const app = useApp()
  const [polls, setPolls] = useState<Poll[] | null>(null)
  const [draft, setDraft] = useState<PollFilters>(blankFilters)
  const [filters, setFilters] = useState<PollFilters>(blankFilters)
  const [showFilters, setShowFilters] = useState(true)
  const [marks, setMarks] = useState<Record<number, boolean>>({})
  const [size, setSize] = useState(10)
  const [page, setPage] = useState(1)
  const [editing, setEditing] = useState<{ id: number | null; draft: Draft } | null>(null)
  const [viewing, setViewing] = useState<Poll | null>(null)
  const [reposting, setReposting] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(() => api<Poll[]>('/polls').then(setPolls).catch((failure) => { setPolls([]); setError(failure instanceof ApiError ? failure.message : 'Could not load the polls.') }), [])
  useEffect(() => { void load() }, [load])
  useEffect(() => { setPage(1) }, [filters, size])

  const years = useMemo(() => [...new Set((polls ?? []).map((poll) => poll.start_date.slice(0, 4)).filter(Boolean))].sort().reverse(), [polls])
  const shown = useMemo(() => (polls ?? []).filter((poll) => {
    if (filters.title.trim() && !poll.title.toLowerCase().includes(filters.title.trim().toLowerCase())) return false
    if (filters.year !== 'ALL' && poll.start_date.slice(0, 4) !== filters.year) return false
    if (filters.month !== 'ALL' && MONTH_NAMES[Number(poll.start_date.slice(5, 7)) - 1] !== filters.month) return false
    if (filters.status === 'Open' && !poll.can_vote && poll.status !== 'Open') return false
    if (filters.status === 'Closed' && poll.status === 'Open') return false
    if (filters.flag === 'Mark' && !marks[poll.id]) return false
    if (filters.flag === 'UnMark' && marks[poll.id]) return false
    return true
  }), [polls, filters, marks])
  const pages = Math.max(1, Math.ceil(shown.length / size))
  const rows = shown.slice((page - 1) * size, page * size)

  const edit = (poll: Poll) => setEditing({
    id: poll.id,
    draft: { title: poll.title, start_date: poll.start_date, ends_on: poll.ends_on, question: poll.question, options: poll.options?.length ? poll.options : ['', ''], audience: { ...blankAudience(), ...(poll.audience ?? {}) } },
  })
  const remove = async (poll: Poll) => {
    if (!await app.confirm({ title: 'Delete poll', message: `Delete "${poll.title}" and its votes?`, confirmLabel: 'Delete' })) return
    try { await api(`/polls/${poll.id}`, { method: 'DELETE' }); app.notify('Poll deleted.'); void load() } catch (failure) { app.notify(failure instanceof ApiError ? failure.message : 'Could not delete the poll.', 'bad') }
  }
  const toggle = async (poll: Poll) => {
    try { await api(`/polls/${poll.id}/status`, { method: 'PATCH', body: { status: poll.status === 'Open' ? 'Closed' : 'Open' } }); void load() } catch (failure) { app.notify(failure instanceof ApiError ? failure.message : 'Could not change the poll.', 'bad') }
  }
  /** Run an earlier poll again: the same question, options and audience, from today for as many days as it ran before (a week at least), with no votes. */
  const repost = async (poll: Poll) => {
    const start = todayIso()
    const length = Math.max(7, poll.start_date && poll.ends_on ? Math.round((Date.parse(poll.ends_on) - Date.parse(poll.start_date)) / 86400000) : 7)
    const end = new Date(Date.parse(start) + length * 86400000).toISOString().slice(0, 10)
    try {
      await api('/polls', { method: 'POST', body: { title: poll.title, start_date: start, ends_on: end, question: poll.question, options: poll.options ?? [], audience: poll.audience ?? blankAudience() } })
      app.notify('Poll reposted.')
      setReposting(false)
      void load()
    } catch (failure) { app.notify(failure instanceof ApiError ? failure.message : 'Could not repost the poll.', 'bad') }
  }

  if (editing) return <PollForm id={editing.id} initial={editing.draft} onBack={() => setEditing(null)} onSaved={() => { setEditing(null); void load() }} />

  return (
    <Panel title="Poll" extra={<button type="button" className="log-filter" onClick={() => setShowFilters(!showFilters)}><span className="log-angles" aria-hidden="true"><i /><i /></span>Filters</button>}>
      {showFilters ? (
        <form className="filters poll-filters" onSubmit={(event) => { event.preventDefault(); setFilters(draft) }}>
          <label className="field"><span>Poll Title</span><input className="input" value={draft.title} placeholder="Type something" onChange={(event) => setDraft({ ...draft, title: event.target.value })} /></label>
          <label className="field"><span>Year</span>
            <select className="input" value={draft.year} onChange={(event) => setDraft({ ...draft, year: event.target.value })}><option>ALL</option>{years.map((year) => <option key={year}>{year}</option>)}</select>
          </label>
          <label className="field"><span>Month</span>
            <select className="input" value={draft.month} onChange={(event) => setDraft({ ...draft, month: event.target.value })}><option>ALL</option>{MONTH_NAMES.map((name) => <option key={name}>{name}</option>)}</select>
          </label>
          <label className="field"><span>Status</span>
            <select className="input" value={draft.status} onChange={(event) => setDraft({ ...draft, status: event.target.value })}><option>--ALL--</option><option>Open</option><option>Closed</option></select>
          </label>
          <label className="field"><span>Flag</span>
            <select className="input" value={draft.flag} onChange={(event) => setDraft({ ...draft, flag: event.target.value })}><option>--ALL--</option><option>Mark</option><option>UnMark</option></select>
          </label>
          <div className="filter-actions"><Button type="submit">Apply</Button><Button variant="ghost" onClick={() => { setDraft(blankFilters()); setFilters(blankFilters()) }}>Clear Filters</Button></div>
        </form>
      ) : null}
      <div className="table-tools">
        <label className="page-size">Show <select className="input mini" value={size} onChange={(event) => setSize(Number(event.target.value))}>{SIZES.map((item) => <option key={item}>{item}</option>)}</select> Records</label>
        <div className="toolbar-btns"><Button onClick={() => setReposting(true)}>+ Repost</Button><Button onClick={() => setEditing({ id: null, draft: blank() })}>+ Add New Poll</Button></div>
      </div>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="table-wrap">
        <table className="wide slim">
          <thead><tr><th /><th>S#</th><th>Poll Title</th><th>Display Start Date</th><th>Display End Date</th><th>Open Poll</th><th>Added On</th><th>Modified On</th><th>Audience</th><th>Details</th><th>Action</th></tr></thead>
          <tbody>
            {rows.map((poll, index) => (
              <tr key={poll.id} className={marks[poll.id] ? 'marked' : undefined}>
                <td><Bookmark on={Boolean(marks[poll.id])} onClick={() => setMarks((current) => ({ ...current, [poll.id]: !current[poll.id] }))} /></td>
                <td>{(page - 1) * size + index + 1}</td>
                <td>{poll.title}</td><td>{displayDate(poll.start_date || (poll.created_at ?? '').slice(0, 10)) || '--'}</td><td>{displayDate(poll.ends_on) || '--'}</td>
                <td>{poll.can_vote || poll.status === 'Open' ? <span className="ok" title="Open">&#10003;</span> : '--'}</td>
                <td>{poll.created_at ? <>{formatStamp(poll.created_at)}<br /><span>By </span><b className="log-name">{poll.added_by || '--'}</b></> : '--'}</td>
                <td>{poll.updated_at && poll.created_at && Date.parse(poll.updated_at) - Date.parse(poll.created_at) > 2000 ? formatStamp(poll.updated_at) : '--'}</td>
                <td className="poll-audience">{audienceText(poll.audience)}</td>
                <td><button type="button" className="icon-hit" aria-label="Details" onClick={() => setViewing(poll)}><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M7 3h7l5 5v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z" /><path d="M14 3v6h6" /></svg></button></td>
                <td>
                  <RecordMenu token={`poll-${poll.id}`}>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); edit(poll) }}>Edit</MenuButton>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); setViewing(poll) }}>View</MenuButton>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); void toggle(poll) }}>{poll.status === 'Open' ? 'Close' : 'Open'}</MenuButton>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); void remove(poll) }}>Delete</MenuButton>
                  </RecordMenu>
                </td>
              </tr>
            ))}
            {polls === null ? <tr><td colSpan={11} className="empty"><Loading /></td></tr> : rows.length ? null : <tr><td colSpan={11} className="empty">No Record Found</td></tr>}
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
      {viewing ? <PollView poll={viewing} onClose={() => setViewing(null)} /> : null}
      {reposting ? <RepostDialog polls={polls ?? []} onRepost={(poll) => void repost(poll)} onClose={() => setReposting(false)} /> : null}
    </Panel>
  )
}

/** "Repost Poll": pick an earlier poll by title and run it again. */
function RepostDialog({ polls, onRepost, onClose }: { polls: Poll[]; onRepost: (poll: Poll) => void; onClose: () => void }) {
  const [chosen, setChosen] = useState('')
  const poll = polls.find((item) => String(item.id) === chosen)
  return (
    <Modal title="Repost Poll" onClose={onClose}>
      <label className="field"><span>Poll Title<b className="req"> *</b></span>
        <select className="input" value={chosen} onChange={(event) => setChosen(event.target.value)}><option value="">Select One</option>{polls.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}</select>
      </label>
      <div className="filter-actions"><Button disabled={!poll} onClick={() => poll && onRepost(poll)}>Repost</Button></div>
    </Modal>
  )
}

function PollView({ poll, onClose }: { poll: Poll; onClose: () => void }) {
  const total = Object.values(poll.votes).reduce((sum, count) => sum + count, 0)
  const audience = poll.audience
  const lists = audience ? LIST_AUDIENCE.filter(([key]) => (audience[key] as string[] | undefined)?.length).map(([key, label]) => [label, (audience[key] as string[]).join(', ')] as [string, string]) : []
  return (
    <Modal title={poll.title} wide onClose={onClose}>
      <KeyValue rows={[['Question', poll.question || '--'], ['Start', displayDate(poll.start_date) || '--'], ['End', displayDate(poll.ends_on) || '--'], ['Added By', poll.added_by || '--'],
        ['Gender', audience?.gender && audience.gender !== 'ALL' ? String(audience.gender) : 'Everybody'], ...lists, ...(audience?.exempted.length ? [['Exempted', audience.exempted.join(', ')] as [string, string]] : [])]} />
      <h4>Votes ({total})</h4>
      {(poll.options ?? []).map((option) => {
        const count = poll.votes[option] ?? 0
        const share = total ? Math.round((count / total) * 100) : 0
        return <div className="poll-option static" key={option}><span className="poll-bar" style={{ width: `${share}%` }} aria-hidden="true" /><span className="poll-text">{option}</span><span className="poll-count">{count} · {share}%</span></div>
      })}
      {poll.options?.length ? null : <p className="muted">This poll has no options.</p>}
    </Modal>
  )
}

/** Add or edit a poll: title and dates, who it is for, and the question with its options. */
function PollForm({ id, initial, onBack, onSaved }: { id: number | null; initial: Draft; onBack: () => void; onSaved: () => void }) {
  const app = useApp()
  const [draft, setDraft] = useState<Draft>(initial)
  const [choices, setChoices] = useState<Record<string, string[]>>({})
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { api<Record<string, string[]>>('/dashboard/options').then(setChoices).catch(() => setChoices({})) }, [])
  const people = useMemo(() => app.employees.filter((employee) => employee.accountStatus === 'Active').map((employee) => `${employee.name} (${employee.code})`), [app.employees])
  const codeOf = (label: string) => /\(([^()]+)\)\s*$/.exec(label)?.[1] ?? label
  const exempted = draft.audience.exempted.map((code) => people.find((label) => codeOf(label) === code) ?? code)
  const setAudience = (patch: Record<string, string | string[]>) => setDraft((current) => ({ ...current, audience: { ...current.audience, ...patch } as Audience }))
  const setOption = (index: number, value: string) => setDraft((current) => ({ ...current, options: current.options.map((item, at) => (at === index ? value : item)) }))

  const submit = async () => {
    const options = draft.options.map((item) => item.trim()).filter(Boolean)
    if (!draft.title.trim()) { setError('Enter the poll title.'); return }
    if (draft.ends_on && draft.start_date && draft.ends_on < draft.start_date) { setError('The end date cannot be before the start date.'); return }
    if (options.length < 2) { setError('A poll needs at least two options.'); return }
    if (new Set(options).size !== options.length) { setError('The options must be different from each other.'); return }
    setBusy(true)
    setError('')
    try {
      await api(id ? `/polls/${id}` : '/polls', { method: id ? 'PUT' : 'POST', body: { title: draft.title.trim(), start_date: draft.start_date, ends_on: draft.ends_on, question: draft.question.trim(), options, audience: draft.audience } })
      app.notify(id ? 'Poll updated.' : 'Poll added.')
      onSaved()
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not save the poll.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel padded title={id ? 'Edit Poll' : 'Add Poll'} extra={<button type="button" className="link-btn" onClick={onBack}>&laquo; Back</button>}>
      <div className="poll-form">
        <label className="field"><span>Poll Title<b className="req"> *</b></span><input className="input" value={draft.title} placeholder="Title" onChange={(event) => setDraft({ ...draft, title: event.target.value })} /></label>
        <div className="form-grid">
          <label className="field"><span>Start Date</span><input className="input" type="date" value={draft.start_date} onChange={(event) => setDraft({ ...draft, start_date: event.target.value })} /></label>
          <label className="field"><span>End Date</span><input className="input" type="date" value={draft.ends_on} min={draft.start_date} onChange={(event) => setDraft({ ...draft, ends_on: event.target.value })} /></label>
        </div>
        <div className="log-section">Poll Audience</div>
        <p className="muted">Leave a field empty to include everybody. Only the people it matches see the poll and get the message.</p>
        <div className="form-grid">
          {LIST_AUDIENCE.slice(0, 1).map(([key, label, from]) => <label className="field" key={key}><span>{label}</span><MultiSelect label={label} value={draft.audience[key] as string[]} options={choices[from] ?? []} onChange={(next) => setAudience({ [key]: next })} /></label>)}
          <label className="field"><span>Gender</span>
            <select className="input" value={draft.audience.gender} onChange={(event) => setAudience({ gender: event.target.value })}><option value="ALL">ALL</option><option>Male</option><option>Female</option></select>
          </label>
          {LIST_AUDIENCE.slice(1).map(([key, label, from]) => <label className="field" key={key}><span>{label}</span><MultiSelect label={label} value={draft.audience[key] as string[]} options={choices[from] ?? []} onChange={(next) => setAudience({ [key]: next })} /></label>)}
          <label className="field"><span>Exempted Employees</span><MultiSelect label="Exempted Employees" value={exempted} options={people} onChange={(next) => setAudience({ exempted: next.map(codeOf) })} /></label>
          <label className="field"><span>Send Email</span>
            <select className="input" value={draft.audience.send_email} onChange={(event) => setAudience({ send_email: event.target.value })}><option>No</option><option>Yes</option></select>
          </label>
        </div>
        <div className="log-section">Poll Details</div>
        <label className="field"><span>Question</span><input className="input" value={draft.question} placeholder="Type Your Question Here" onChange={(event) => setDraft({ ...draft, question: event.target.value })} /></label>
        <div className="form-grid">
          {draft.options.map((option, index) => (
            <label className="field" key={index}>
              <span>Option {index + 1}{index < 2 ? <b className="req"> *</b> : null}</span>
              <span className="poll-option-edit">
                <input className="input" value={option} placeholder={`Option ${index + 1}`} onChange={(event) => setOption(index, event.target.value)} />
                {index >= 2 ? <button type="button" className="link-btn" aria-label={`Remove option ${index + 1}`} onClick={() => setDraft({ ...draft, options: draft.options.filter((_, at) => at !== index) })}>&#10006;</button> : null}
              </span>
            </label>
          ))}
        </div>
        <button type="button" className="link-btn" onClick={() => setDraft({ ...draft, options: [...draft.options, ''] })}>&#10010; Add New Option</button>
        {error ? <p className="form-error" role="alert">{error}</p> : null}
        <div className="filter-actions"><Button onClick={() => void submit()} disabled={busy}>{busy ? 'Saving…' : 'Submit'}</Button></div>
      </div>
    </Panel>
  )
}
