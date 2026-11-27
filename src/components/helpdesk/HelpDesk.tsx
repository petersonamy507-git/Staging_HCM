import { useCallback, useEffect, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { formatStamp } from '../../lib/dates'
import { useApp } from '../../state/AppProvider'
import { Pager } from '../attendance/Shared'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'
import { Loading } from '../ui/Loading'

type Comment = { id: number; author: string; body: string; internal: boolean; created_at: string; mine: boolean }
export type Ticket = {
  id: number; ref_no: string; employee_name: string; employee_code: string; category: string; subject: string; description: string; priority: string; status: string; confidential: boolean
  assigned_to: string; assigned_to_id: number | null; resolution: string; created_at: string; resolved_at: string | null; age_days: number; overdue: boolean; comments: Comment[]; mine: boolean
}
type Options = { categories: string[]; priorities: string[]; states: string[] }
type Summary = { counts: Record<string, number>; overdue: number; average_days_to_resolve: number; total: number }

const useOptions = () => {
  const [options, setOptions] = useState<Options>({ categories: [], priorities: [], states: [] })
  useEffect(() => { api<Options>('/helpdesk/options').then(setOptions).catch(() => undefined) }, [])
  return options
}
const message = (failure: unknown, fallback: string) => (failure instanceof ApiError ? failure.message : fallback)

/** Help Desk > Raise an Issue: a concern, question or complaint for HR. Grievances are only ever visible to HR. */
export function RaiseIssue({ onRaised }: { onRaised?: () => void }) {
  const app = useApp()
  const options = useOptions()
  const [form, setForm] = useState({ category: 'HR Query', subject: '', description: '', priority: 'Normal', confidential: false })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState<Ticket | null>(null)
  const set = (patch: Partial<typeof form>) => setForm((current) => ({ ...current, ...patch }))
  const grievance = form.category === 'Grievance / Complaint'

  const submit = async () => {
    if (form.subject.trim().length < 3 || form.description.trim().length < 3) { setError('Give the issue a subject and describe it.'); return }
    setBusy(true)
    setError('')
    try {
      const ticket = await api<Ticket>('/helpdesk/tickets', { method: 'POST', body: form })
      setDone(ticket)
      setForm({ category: 'HR Query', subject: '', description: '', priority: 'Normal', confidential: false })
      app.notify(`Issue ${ticket.ref_no} raised. HR has been notified.`)
      onRaised?.()
    } catch (failure) {
      setError(message(failure, 'Could not raise the issue.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel title="Raise an Issue" padded>
      <form className="req-form" onSubmit={(event) => { event.preventDefault(); void submit() }}>
        {done ? <p className="notice-ok" role="status">Issue <b>{done.ref_no}</b> was raised. You can follow it under My Issues.</p> : null}
        <label className="field"><span>Category<b className="req"> *</b></span>
          <select className="input" value={form.category} onChange={(event) => set({ category: event.target.value })}>{options.categories.map((item) => <option key={item}>{item}</option>)}</select>
        </label>
        <label className="field"><span>Priority</span>
          <select className="input" value={form.priority} onChange={(event) => set({ priority: event.target.value })}>{options.priorities.map((item) => <option key={item}>{item}</option>)}</select>
        </label>
        <label className="field wide"><span>Subject<b className="req"> *</b></span><input className="input" maxLength={200} value={form.subject} onChange={(event) => set({ subject: event.target.value })} /></label>
        <label className="field wide"><span>Describe the issue<b className="req"> *</b></span><textarea className="input" rows={6} maxLength={5000} value={form.description} onChange={(event) => set({ description: event.target.value })} /></label>
        <label className="chk"><input type="checkbox" checked={grievance || form.confidential} disabled={grievance} onChange={(event) => set({ confidential: event.target.checked })} /> Keep this confidential (only HR can read it){grievance ? ' — always for grievances' : ''}</label>
        {error ? <p className="form-error" role="alert">{error}</p> : null}
        <div className="filter-actions" style={{ paddingLeft: 0 }}><Button type="submit" disabled={busy}>{busy ? 'Sending…' : 'Submit Issue'}</Button></div>
      </form>
    </Panel>
  )
}

function TicketDetail({ id, hr, onClose, onChanged }: { id: number; hr: boolean; onClose: () => void; onChanged: () => void }) {
  const app = useApp()
  const options = useOptions()
  const [ticket, setTicket] = useState<Ticket | null>(null)
  const [reply, setReply] = useState('')
  const [internal, setInternal] = useState(false)
  const [resolution, setResolution] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const load = useCallback(() => api<Ticket>(`/helpdesk/tickets/${id}`).then((found) => { setTicket(found); setResolution(found.resolution) }).catch((failure) => setError(message(failure, 'Could not load the issue.'))), [id])
  useEffect(() => { void load() }, [load])

  const act = async (run: () => Promise<Ticket>, done?: string) => {
    setBusy(true)
    setError('')
    try {
      const updated = await run()
      setTicket(updated)
      setResolution(updated.resolution)
      onChanged()
      if (done) app.notify(done)
    } catch (failure) {
      setError(message(failure, 'Could not save that.'))
    } finally {
      setBusy(false)
    }
  }
  const patch = (body: Record<string, unknown>, done?: string) => act(() => api<Ticket>(`/helpdesk/tickets/${id}`, { method: 'PATCH', body }), done)
  const send = () => { if (reply.trim()) void act(() => api<Ticket>(`/helpdesk/tickets/${id}/comments`, { method: 'POST', body: { body: reply, internal } }), 'Reply sent.').then(() => setReply('')) }

  if (!ticket) return <Modal title="Issue" wide onClose={onClose}>{error ? <p className="form-error" role="alert">{error}</p> : <p className="muted"><Loading /></p>}</Modal>
  const closed = ticket.status === 'Closed'
  return (
    <Modal title={`${ticket.ref_no} · ${ticket.subject}`} wide onClose={onClose} locked={busy}>
      <div className="ticket-head">
        <span className={`tag ticket-${ticket.status.replace(/\s/g, '').toLowerCase()}`}>{ticket.status}</span>
        <span>{ticket.category}</span><span>{ticket.priority} priority</span>
        {ticket.confidential ? <span className="bad">Confidential</span> : null}
        {ticket.overdue ? <span className="bad">Open for {ticket.age_days} days</span> : null}
        {hr ? <span>From {ticket.employee_name} ({ticket.employee_code})</span> : null}
      </div>
      <p className="ticket-text">{ticket.description}</p>
      <div className="ticket-thread" aria-label="Conversation">
        {ticket.comments.map((comment) => (
          <div key={comment.id} className={`ticket-comment${comment.mine ? ' mine' : ''}${comment.internal ? ' internal' : ''}`}>
            <b>{comment.author}</b>{comment.internal ? <em> · internal note</em> : null}<small>{formatStamp(comment.created_at)}</small>
            <p>{comment.body}</p>
          </div>
        ))}
        {ticket.comments.length ? null : <p className="muted">No replies yet.</p>}
      </div>
      {ticket.resolution ? <p className="notice-ok"><b>Resolution:</b> {ticket.resolution}</p> : null}
      {closed ? null : (
        <>
          <label className="field wide"><span>Reply</span><textarea className="input" rows={3} maxLength={3000} value={reply} onChange={(event) => setReply(event.target.value)} /></label>
          {hr ? <label className="chk"><input type="checkbox" checked={internal} onChange={(event) => setInternal(event.target.checked)} /> Internal note (the employee does not see it)</label> : null}
          <div className="filter-actions" style={{ paddingLeft: 0 }}><Button disabled={busy || !reply.trim()} onClick={send}>Send</Button></div>
        </>
      )}
      {hr ? (
        <div className="filters ticket-controls">
          <label className="field"><span>Status</span>
            <select className="input" value={ticket.status} disabled={busy} onChange={(event) => void patch({ status: event.target.value, resolution }, `Marked ${event.target.value}.`)}>{options.states.map((item) => <option key={item}>{item}</option>)}</select>
          </label>
          <label className="field"><span>Priority</span>
            <select className="input" value={ticket.priority} disabled={busy} onChange={(event) => void patch({ priority: event.target.value })}>{options.priorities.map((item) => <option key={item}>{item}</option>)}</select>
          </label>
          <label className="field wide"><span>Resolution (required to mark Resolved)</span>
            <textarea className="input" rows={2} value={resolution} maxLength={3000} onChange={(event) => setResolution(event.target.value)} onBlur={() => { if (resolution !== ticket.resolution) void patch({ resolution }) }} />
          </label>
        </div>
      ) : null}
      {!hr && ticket.status === 'Resolved' ? <div className="filter-actions" style={{ paddingLeft: 0 }}><Button disabled={busy} onClick={() => void patch({ status: 'Closed' }, 'Issue closed.')}>It is solved - Close</Button><Button variant="ghost" disabled={busy} onClick={() => void patch({ status: 'Open' }, 'Issue reopened.')}>Not solved - Reopen</Button></div> : null}
      {!hr && closed ? <div className="filter-actions" style={{ paddingLeft: 0 }}><Button variant="ghost" disabled={busy} onClick={() => void patch({ status: 'Open' }, 'Issue reopened.')}>Reopen</Button></div> : null}
      {error ? <p className="form-error" role="alert">{error}</p> : null}
    </Modal>
  )
}

/** Help Desk > My Issues (an employee's own) and All Issues (HR: the queue, with counts and overdue flags). */
export function TicketList({ all = false }: { all?: boolean }) {
  const options = useOptions()
  const [draft, setDraft] = useState({ state: '--ALL--', category: '--ALL--', priority: '--ALL--', search: '', overdue: false })
  const [applied, setApplied] = useState(draft)
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(10)
  const [data, setData] = useState<{ items: Ticket[]; total: number } | null>(null)
  const [summary, setSummary] = useState<Summary | null>(null)
  const [open, setOpen] = useState<number | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(() => {
    const params = new URLSearchParams({ page: String(page), size: String(size) })
    if (applied.state !== '--ALL--') params.set('state', applied.state)
    if (applied.category !== '--ALL--') params.set('category', applied.category)
    if (applied.priority !== '--ALL--') params.set('priority', applied.priority)
    if (applied.search.trim()) params.set('search', applied.search.trim())
    if (applied.overdue) params.set('overdue', 'true')
    if (!all) params.set('mine', 'true')
    setError('')
    api<{ items: Ticket[]; total: number }>(`/helpdesk/tickets?${params}`).then(setData).catch((failure) => { setData({ items: [], total: 0 }); setError(message(failure, 'Could not load the issues.')) })
    if (all) api<Summary>('/helpdesk/summary').then(setSummary).catch(() => setSummary(null))
  }, [applied, page, size, all])
  useEffect(() => { load() }, [load])

  return (
    <Panel title={all ? 'All Issues' : 'My Issues'}>
      {all && summary ? (
        <div className="kpis ticket-kpis">
          {['Open', 'In Progress', 'Resolved', 'Closed'].map((state) => <button key={state} type="button" className="kpi" onClick={() => { const next = { ...draft, state }; setDraft(next); setApplied(next); setPage(1) }}><b>{summary.counts[state] ?? 0}</b><span>{state}</span></button>)}
          <button type="button" className="kpi bad" onClick={() => { const next = { ...draft, overdue: true }; setDraft(next); setApplied(next); setPage(1) }}><b>{summary.overdue}</b><span>Overdue (5+ days)</span></button>
          <div className="kpi"><b>{summary.average_days_to_resolve}</b><span>Avg days to resolve</span></div>
        </div>
      ) : null}
      <form className="filters" onSubmit={(event) => { event.preventDefault(); setPage(1); setApplied(draft); setDraft({ state: '--ALL--', category: '--ALL--', priority: '--ALL--', search: '', overdue: false }) }}>
        <label className="field"><span>Search</span><input className="input" value={draft.search} placeholder="Subject or reference" onChange={(event) => setDraft({ ...draft, search: event.target.value })} /></label>
        <label className="field"><span>Status</span><select className="input" value={draft.state} onChange={(event) => setDraft({ ...draft, state: event.target.value })}><option>--ALL--</option>{options.states.map((item) => <option key={item}>{item}</option>)}</select></label>
        <label className="field"><span>Category</span><select className="input" value={draft.category} onChange={(event) => setDraft({ ...draft, category: event.target.value })}><option>--ALL--</option>{options.categories.map((item) => <option key={item}>{item}</option>)}</select></label>
        <label className="field"><span>Priority</span><select className="input" value={draft.priority} onChange={(event) => setDraft({ ...draft, priority: event.target.value })}><option>--ALL--</option>{options.priorities.map((item) => <option key={item}>{item}</option>)}</select></label>
        <div className="filter-actions">
          <Button type="submit">Apply</Button>
          <Button variant="ghost" onClick={() => { const cleared = { state: '--ALL--', category: '--ALL--', priority: '--ALL--', search: '', overdue: false }; setDraft(cleared); setApplied(cleared); setPage(1) }}>Clear Filters</Button>
        </div>
      </form>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="table-wrap">
        <table className="wide">
          <thead><tr><th>S#</th><th>Reference</th>{all ? <th>Employee</th> : null}<th>Subject</th><th>Category</th><th>Priority</th><th>Status</th><th>Raised</th><th>Assigned</th></tr></thead>
          <tbody>
            {(data?.items ?? []).map((ticket, index) => (
              <tr key={ticket.id} className={ticket.overdue ? 'marked' : undefined}>
                <td>{(page - 1) * size + index + 1}</td>
                <td><button type="button" className="linkish" onClick={() => setOpen(ticket.id)}>{ticket.ref_no}</button></td>
                {all ? <td>{ticket.employee_name} ({ticket.employee_code})</td> : null}
                <td>{ticket.subject}{ticket.confidential ? <div className="bad">Confidential</div> : null}</td>
                <td>{ticket.category}</td><td>{ticket.priority}</td>
                <td>{ticket.status}{ticket.overdue ? <div className="bad">{ticket.age_days} days</div> : null}</td>
                <td>{formatStamp(ticket.created_at)}</td><td>{ticket.assigned_to || '--'}</td>
              </tr>
            ))}
            {data && !data.items.length ? <tr><td colSpan={9} className="empty">{all ? 'No Record Found' : 'You have not raised any issues.'}</td></tr> : null}
            {!data ? <tr><td colSpan={9} className="empty"><Loading /></td></tr> : null}
          </tbody>
        </table>
      </div>
      <div className="table-tools">
        <label className="show-rec">Show<select className="input mini" value={size} onChange={(event) => { setSize(Number(event.target.value)); setPage(1) }}>{[10, 25, 50, 100].map((option) => <option key={option}>{option}</option>)}</select>Records</label>
      </div>
      <Pager page={page} size={size} total={data?.total ?? 0} onPage={setPage} />
      {open !== null ? <TicketDetail id={open} hr={all} onClose={() => setOpen(null)} onChanged={load} /> : null}
    </Panel>
  )
}
