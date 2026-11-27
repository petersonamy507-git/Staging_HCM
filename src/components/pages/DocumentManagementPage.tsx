import { useEffect, useMemo, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Loading } from '../ui/Loading'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'

const SCREEN = 'org-document-management'
const MODULES = ['Attendance', 'Leave', 'Payroll', 'Employee', 'Recruitment', 'Organization', 'Letters', 'Expense', 'EmployeeSeparation', 'EmployeeTravelling', 'HelpDesk']
const LIMIT_GB = 15
const SIZES = [10, 25, 50, 100]

/** Organization Settings > Document Management: which modules may carry attachments and how much storage each uses. */
export function DocumentManagementPage() {
  const app = useApp()
  const [values, setValues] = useState<Record<string, string> | null>(null)
  const [draft, setDraft] = useState({ name: '', allowed: 'Yes' })
  const [filters, setFilters] = useState({ name: '', allowed: 'Yes' })
  const [size, setSize] = useState(25)
  const [details, setDetails] = useState<string | null>(null)
  const [showFilters, setShowFilters] = useState(true)

  useEffect(() => { api<Record<string, string>>(`/settings/${SCREEN}`).then(setValues).catch(() => setValues({})) }, [])
  const allowed = (module: string) => (values?.[module] ?? 'Yes') === 'Yes'
  const rows = useMemo(() => MODULES.filter((module) => module.toLowerCase().includes(filters.name.trim().toLowerCase()) && (allowed(module) ? 'Yes' : 'No') === filters.allowed), [filters, values])  // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = async (module: string) => {
    const next = allowed(module) ? 'No' : 'Yes'
    setValues((current) => ({ ...(current ?? {}), [module]: next }))
    try { await api(`/settings/${SCREEN}`, { method: 'PUT', body: { values: { [module]: next } } }) } catch (failure) { app.notify(failure instanceof ApiError ? failure.message : 'Could not save.', 'bad') }
  }

  return (
    <Panel title="Document Management" extra={<button type="button" className="log-filter" onClick={() => setShowFilters(!showFilters)}><span className="log-angles" aria-hidden="true"><i /><i /></span>Filters</button>}>
      {showFilters ? (
        <form className="filters const-filters" onSubmit={(event) => { event.preventDefault(); setFilters(draft) }}>
          <label className="field"><span>Module Name</span><input className="input" value={draft.name} placeholder="Module Name" onChange={(event) => setDraft({ ...draft, name: event.target.value })} /></label>
          <label className="field"><span>Attachment Allowed</span>
            <select className="input" value={draft.allowed} onChange={(event) => setDraft({ ...draft, allowed: event.target.value })}><option>Yes</option><option>No</option></select>
          </label>
          <div className="filter-actions"><Button type="submit">Apply</Button><Button variant="ghost" onClick={() => { setDraft({ name: '', allowed: 'Yes' }); setFilters({ name: '', allowed: 'Yes' }) }}>Clear Filters</Button></div>
        </form>
      ) : null}
      <div className="table-tools">
        <label className="page-size">Show <select className="input mini" value={size} onChange={(event) => setSize(Number(event.target.value))}>{SIZES.map((item) => <option key={item}>{item}</option>)}</select> Records</label>
        <b className="storage-total">Total Size : 0.00 / {LIMIT_GB} GB</b>
      </div>
      <div className="table-wrap">
        <table className="wide slim">
          <thead><tr><th>S#</th><th>Module</th><th>Attachment Allowed</th><th>Details</th><th>Storage Status</th></tr></thead>
          <tbody>
            {values === null ? <tr><td colSpan={5} className="empty"><Loading /></td></tr> : rows.slice(0, size).map((module, index) => (
              <tr key={module}>
                <td>{index + 1}</td><td>{module}</td>
                <td><button type="button" className="icon-hit" aria-label={`Attachments in ${module}: ${allowed(module) ? 'allowed' : 'not allowed'}`} aria-pressed={allowed(module)} onClick={() => void toggle(module)}>{allowed(module) ? <span className="ok">&#10003;</span> : <span className="muted">&#10007;</span>}</button></td>
                <td><button type="button" className="icon-hit" aria-label={`Details of ${module}`} onClick={() => setDetails(module)}><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8"><rect x="4" y="5" width="16" height="15" rx="2" /><path d="M4 10h16M9 3v4M15 3v4" /></svg></button></td>
                <td><b>0.00</b> KB</td>
              </tr>
            ))}
            {values !== null && !rows.length ? <tr><td colSpan={5} className="empty">No Record Found</td></tr> : null}
          </tbody>
        </table>
      </div>
      {details ? (
        <Modal title="Module Details" onClose={() => setDetails(null)}>
          <p>Please choose the year to display file details accordingly</p>
          <p className="muted">No files are stored for {details} yet. Files attached to requests will be listed here by year and month.</p>
          <div className="filter-actions"><Button variant="ghost" onClick={() => setDetails(null)}>Close</Button></div>
        </Modal>
      ) : null}
    </Panel>
  )
}
