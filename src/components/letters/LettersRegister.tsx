import { useCallback, useEffect, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { displayDate } from '../../lib/dates'
import { useApp } from '../../state/AppProvider'
import { Pager } from '../attendance/Shared'
import { MenuButton, RecordMenu } from '../lists/RecordMenu'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { Panel } from '../ui/Panel'
import { LetterView, printLetter, type Letter } from './LetterView'
import type { Kind } from './IssueLetter'
import { Loading } from '../ui/Loading'
import { onlyLetters } from '../../lib/inputRules'

type Page = { items: Letter[]; total: number }
const STATES = ['--ALL--', 'Draft', 'Issued', 'Cancelled']
const blank = { code: '', name: '', kind: '--ALL--', state: '--ALL--', from_date: '', to_date: '' }
const query = (params: Record<string, string | number>) => Object.entries(params).filter(([, value]) => value !== '' && value !== '--ALL--').map(([key, value]) => `${key}=${encodeURIComponent(String(value))}`).join('&')

/** Letters > Letters Register (HR: every letter) and Letters > My Letters (an employee: the letters issued to them). */
export function LettersRegister({ mine = false }: { mine?: boolean }) {
  const app = useApp()
  const [kinds, setKinds] = useState<Kind[]>([])
  const [draft, setDraft] = useState(blank)
  const [applied, setApplied] = useState(blank)
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(10)
  const [data, setData] = useState<Page | null>(null)
  const [error, setError] = useState('')
  const [open, setOpen] = useState<Letter | null>(null)
  const [asking, setAsking] = useState<{ letter: Letter; action: 'issue' | 'cancel' } | null>(null)

  useEffect(() => { api<Kind[]>('/letters/kinds').then(setKinds).catch(() => setKinds([])) }, [])
  const load = useCallback(() => {
    setError('')
    api<Page>(`/letters?${query({ ...applied, page, size })}`).then(setData).catch((failure) => { setData({ items: [], total: 0 }); setError(failure instanceof ApiError ? failure.message : 'Could not load the letters.') })
  }, [applied, page, size])
  useEffect(() => { load() }, [load])

  const confirm = async () => {
    if (!asking) return
    try {
      await api(`/letters/${asking.letter.id}/${asking.action}`, { method: 'POST' })
      app.notify(asking.action === 'issue' ? 'Letter issued.' : 'Letter cancelled.')
      setAsking(null)
      load()
    } catch (failure) {
      return failure instanceof ApiError ? failure.message : 'Could not complete that.'
    }
  }

  return (
    <Panel title={mine ? 'My Letters' : 'Letters Register'}>
      {mine ? null : (
        <form className="filters" onSubmit={(event) => { event.preventDefault(); setPage(1); setApplied(draft); setDraft(blank) }}>
          <label className="field"><span>Employee Code</span><input className="input" value={draft.code} onChange={(event) => setDraft({ ...draft, code: event.target.value })} /></label>
          <label className="field"><span>Employee Name</span><input className="input" value={draft.name} onChange={(event) => setDraft({ ...draft, name: onlyLetters(event.target.value) })} /></label>
          <label className="field"><span>Letter</span>
            <select className="input" value={draft.kind} onChange={(event) => setDraft({ ...draft, kind: event.target.value })}><option>--ALL--</option>{kinds.map((item) => <option key={item.kind}>{item.kind}</option>)}</select>
          </label>
          <label className="field"><span>Status</span>
            <select className="input" value={draft.state} onChange={(event) => setDraft({ ...draft, state: event.target.value })}>{STATES.map((item) => <option key={item}>{item}</option>)}</select>
          </label>
          <label className="field"><span>From Date</span><input className="input" type="date" value={draft.from_date} onChange={(event) => setDraft({ ...draft, from_date: event.target.value })} /></label>
          <label className="field"><span>To Date</span><input className="input" type="date" value={draft.to_date} onChange={(event) => setDraft({ ...draft, to_date: event.target.value })} /></label>
          <div className="filter-actions">
            <Button type="submit">Apply</Button>
            <Button variant="ghost" onClick={() => { setDraft(blank); setApplied(blank); setPage(1) }}>Clear Filters</Button>
          </div>
        </form>
      )}
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="table-wrap">
        <table className="wide">
          <thead><tr><th>S#</th><th>Reference</th>{mine ? null : <th>Employee</th>}<th>Letter</th><th>Status</th><th>Created</th><th>Issued</th><th>Action</th></tr></thead>
          <tbody>
            {(data?.items ?? []).map((letter, index) => (
              <tr key={letter.id}>
                <td>{(page - 1) * size + index + 1}</td>
                <td><button type="button" className="linkish" onClick={() => setOpen(letter)}>{letter.ref_no}</button>{letter.source === 'auto' ? <div className="muted">Automatic</div> : letter.source === 'request' ? <div className="muted">Requested</div> : null}</td>
                {mine ? null : <td>{letter.employee_name} ({letter.employee_code})</td>}
                <td>{letter.kind}</td>
                <td><span className={letter.status === 'Cancelled' ? 'bad' : letter.status === 'Draft' ? 'warn' : ''}>{letter.status}</span></td>
                <td>{displayDate(letter.created_at.slice(0, 10))}<div className="muted">{letter.created_by}</div></td>
                <td>{letter.issued_at ? <>{displayDate(letter.issued_at.slice(0, 10))}<div className="muted">{letter.issued_by}</div></> : '--'}</td>
                <td>
                  <RecordMenu token={`letter:${letter.id}`}>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); setOpen(letter) }}>View</MenuButton>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); printLetter(letter) }}>Print</MenuButton>
                    {!mine && letter.status === 'Draft' ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); setAsking({ letter, action: 'issue' }) }}>Issue</MenuButton> : null}
                    {!mine && letter.status !== 'Cancelled' ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); setAsking({ letter, action: 'cancel' }) }}>Cancel</MenuButton> : null}
                  </RecordMenu>
                </td>
              </tr>
            ))}
            {data && !data.items.length ? <tr><td colSpan={8} className="empty">{mine ? 'No letters have been issued to you yet.' : 'No Record Found'}</td></tr> : null}
            {!data ? <tr><td colSpan={8} className="empty"><Loading /></td></tr> : null}
          </tbody>
        </table>
      </div>
      <div className="table-tools">
        <label className="show-rec">Show<select className="input mini" value={size} onChange={(event) => { setSize(Number(event.target.value)); setPage(1) }}>{[10, 25, 50, 100].map((option) => <option key={option}>{option}</option>)}</select>Records</label>
      </div>
      <Pager page={page} size={size} total={data?.total ?? 0} onPage={setPage} />
      {open ? <LetterView letter={open} onClose={() => setOpen(null)} /> : null}
      {asking ? (
        <ConfirmDialog title={asking.action === 'issue' ? 'Issue letter?' : 'Cancel letter?'} confirmLabel={asking.action === 'issue' ? 'Issue' : 'Cancel Letter'} cancelLabel="Back" onConfirm={confirm} onCancel={() => setAsking(null)}>
          <p>{asking.action === 'issue' ? `Issue ${asking.letter.ref_no} to ${asking.letter.employee_name}? They will see it under My Letters.` : `Cancel ${asking.letter.ref_no}? It disappears from ${asking.letter.employee_name}'s letters and cannot be issued again.`}</p>
        </ConfirmDialog>
      ) : null}
    </Panel>
  )
}
