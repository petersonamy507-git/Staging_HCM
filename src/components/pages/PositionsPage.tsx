import { useEffect, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { useConstants } from '../../lib/options'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'

type Position = { id: number; designation: string; department: string; employee_group: string; station: string; headcount: number; filled: number; vacant: number; over: number; notes: string }
type Totals = { headcount: number; filled: number; vacant: number; over: number; employees_without_a_position: number }
type Plan = { items: Position[]; totals: Totals }
type Draft = { id: number | null; designation: string; department: string; employee_group: string; station: string; headcount: string; notes: string }

const blank: Draft = { id: null, designation: '', department: '', employee_group: '', station: '', headcount: '1', notes: '' }

/** Organization > Positions and Headcount: how many people each position is approved for, how many are in it and how many places are open. */
export function PositionsPage() {
  const app = useApp()
  const [plan, setPlan] = useState<Plan | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [departments, setDepartments] = useState<string[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const lists = useConstants(['designation', 'employee-group', 'employee-station'])

  const load = () => api<Plan>('/positions').then(setPlan).catch((failure) => setError(failure instanceof ApiError ? failure.message : 'Could not load the positions.'))
  useEffect(() => {
    void load()
    api<{ name: string }[]>('/departments').then((rows) => setDepartments(rows.map((row) => row.name))).catch(() => undefined)
  }, [])

  const save = async () => {
    if (!draft) return
    if (!draft.designation.trim()) { setError('Choose the designation.'); return }
    const headcount = Number(draft.headcount)
    if (!Number.isInteger(headcount) || headcount < 0) { setError('The headcount must be a whole number, 0 or more.'); return }
    setBusy(true)
    setError('')
    try {
      const body = { designation: draft.designation, department: draft.department, employee_group: draft.employee_group, station: draft.station, headcount, notes: draft.notes }
      setPlan(await api<Plan>(draft.id ? `/positions/${draft.id}` : '/positions', { method: draft.id ? 'PUT' : 'POST', body }))
      app.notify(draft.id ? 'Position updated.' : 'Position added.')
      setDraft(null)
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not save the position.')
    } finally {
      setBusy(false)
    }
  }
  const remove = async (position: Position) => {
    if (!await app.confirm({ title: 'Delete position', message: `Delete the ${position.designation} position${position.department ? ` in ${position.department}` : ''}? The employees in it are not affected.`, confirmLabel: 'Delete' })) return
    try { setPlan(await api<Plan>(`/positions/${position.id}`, { method: 'DELETE' })); app.notify('Position deleted.') } catch (failure) { app.notify(failure instanceof ApiError ? failure.message : 'Could not delete.', 'bad') }
  }
  const choose = (key: keyof Draft, label: string, options: string[], note?: string) => (
    <label className="field"><span>{label}</span>
      <select className="input" value={draft?.[key] as string} onChange={(event) => setDraft((current) => (current ? { ...current, [key]: event.target.value } : current))}>
        <option value="">{note ?? 'Any'}</option>
        {[...new Set([(draft?.[key] as string) ?? '', ...options])].filter(Boolean).map((item) => <option key={item}>{item}</option>)}
      </select>
    </label>
  )
  const totals = plan?.totals

  return (
    <Panel title="Positions and Headcount" padded extra={<Button onClick={() => { setError(''); setDraft({ ...blank }) }}>+ Add Position</Button>}>
      {totals ? (
        <ul className="kv pos-totals">
          <li><b>Approved headcount :</b> {totals.headcount}</li>
          <li><b>Filled :</b> {totals.filled}</li>
          <li><b>Open positions :</b> {totals.vacant}</li>
          <li><b>Above approved :</b> {totals.over}</li>
          <li><b>Employees without a position :</b> {totals.employees_without_a_position}</li>
        </ul>
      ) : null}
      {error && !draft ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="table-wrap">
        <table className="wide">
          <thead><tr><th>S#</th><th>Designation</th><th>Department</th><th>Employee Group</th><th>Station</th><th>Approved</th><th>Filled</th><th>Open</th><th>Notes</th><th>Action</th></tr></thead>
          <tbody>
            {(plan?.items ?? []).map((row, index) => (
              <tr key={row.id}>
                <td>{index + 1}</td><td>{row.designation}</td><td>{row.department || 'Any'}</td><td>{row.employee_group || 'Any'}</td><td>{row.station || 'Any'}</td>
                <td>{row.headcount}</td><td>{row.filled}</td>
                <td className={row.vacant ? 'gold' : row.over ? 'bad' : 'ok'}>{row.over ? `${row.over} over` : row.vacant}</td>
                <td>{row.notes || '--'}</td>
                <td className="row-actions">
                  <Button variant="ghost" size="sm" onClick={() => { setError(''); setDraft({ id: row.id, designation: row.designation, department: row.department, employee_group: row.employee_group, station: row.station, headcount: String(row.headcount), notes: row.notes }) }}>Edit</Button>
                  <Button variant="ghost" size="sm" onClick={() => void remove(row)}>Delete</Button>
                </td>
              </tr>
            ))}
            {plan && !plan.items.length ? <tr><td colSpan={10} className="empty">No positions yet. Add the designations you plan for, with how many people each should have.</td></tr> : null}
          </tbody>
        </table>
      </div>
      <p className="muted">An active employee counts in the most specific position that matches their designation, department, employee group and station.</p>
      {draft ? (
        <Modal title={draft.id ? 'Edit Position' : 'Add Position'} onClose={() => setDraft(null)} locked={busy}>
          <div className="form-grid">
            {choose('designation', 'Designation', lists.designation ?? [], 'Select One')}
            {choose('department', 'Department', departments)}
            {choose('employee_group', 'Employee Group (Entity)', lists['employee-group'] ?? [])}
            {choose('station', 'Station', lists['employee-station'] ?? [])}
            <label className="field"><span>Approved Headcount</span><input className="input" type="number" min="0" value={draft.headcount} onChange={(event) => setDraft({ ...draft, headcount: event.target.value })} /></label>
            <label className="field"><span>Notes</span><input className="input" value={draft.notes} onChange={(event) => setDraft({ ...draft, notes: event.target.value })} /></label>
          </div>
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <div className="filter-actions"><Button variant="ghost" onClick={() => setDraft(null)} disabled={busy}>Cancel</Button><Button onClick={() => void save()} disabled={busy}>{busy ? 'Saving…' : 'Save'}</Button></div>
        </Modal>
      ) : null}
    </Panel>
  )
}
