import { useCallback, useEffect, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { todayIso } from '../../lib/dates'
import { cleanInput } from '../../lib/inputRules'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'
import { MenuButton, RecordMenu } from '../lists/RecordMenu'

type Rec = { id: number; cells: string[]; status: string }
type Form = { refno: string; name: string; relation: string; cnic: string; marital: string; dob: string; handicap: boolean }
const blank = (): Form => ({ refno: '', name: '', relation: '', cnic: '', marital: '', dob: todayIso(), handicap: true })
const MARITAL = ['Married', 'UnMarried', 'Divorce']
const empty = { refno: '', name: '', relation: '', cnic: '', marital: '--ALL--', handicap: '--ALL--' }

/** Employee List > Dependant Information. Rows live in the generic records store under one screen key per employee. */
export function EmployeeDependants({ id, onClose }: { id: string; onClose: () => void }) {
  const app = useApp()
  const screen = `employee-dependants-${id}`
  const employee = app.employees.find((item) => item.id === id)
  const [rows, setRows] = useState<Rec[]>([])
  const [filters, setFilters] = useState(empty)
  const [applied, setApplied] = useState(empty)
  const [open, setOpen] = useState(true)
  const [size, setSize] = useState(10)
  const [form, setForm] = useState<{ editing: Rec | null; values: Form } | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      setRows((await api<{ items: Rec[] }>(`/records/${screen}?size=200`)).items)
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not load the dependants.')
    }
  }, [screen])
  useEffect(() => { void load() }, [load])

  const refno = (rec: Rec, index: number) => rec.cells[0] || String(index + 1)
  const shown = rows.filter((rec, index) => {
    const [, name, relation, cnic, , marital, handicap] = rec.cells
    const has = (value: string, term: string) => !term.trim() || String(value ?? '').toLowerCase().includes(term.trim().toLowerCase())
    return has(refno(rec, index), applied.refno) && has(name, applied.name) && has(relation, applied.relation) && has(cnic, applied.cnic)
      && (applied.marital === '--ALL--' || marital === applied.marital) && (applied.handicap === '--ALL--' || handicap === applied.handicap)
  }).slice(0, size)

  const save = async () => {
    if (!form) return
    const { values, editing } = form
    if (!values.refno.trim() || !values.name.trim() || !values.relation.trim() || !values.cnic.trim() || !values.marital) return setError('Refno, Dependant Name, Relation, Cnic No and Marital Status are required.')
    const cells = [values.refno.trim(), values.name.trim(), values.relation, values.cnic.trim(), values.dob, values.marital, values.handicap ? 'Yes' : 'No']
    try {
      if (editing) await api(`/records/${screen}/${editing.id}`, { method: 'PUT', body: { cells, status: '' } })
      else await api(`/records/${screen}`, { method: 'POST', body: { cells, status: '' } })
      setForm(null)
      setError('')
      app.notify(editing ? 'Dependant updated.' : 'Dependant added.')
      await load()
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not save the dependant.')
    }
  }
  const remove = async (rec: Rec) => {
    app.patch({ rowMenu: null })
    try {
      await api(`/records/${screen}/${rec.id}`, { method: 'DELETE' })
      app.notify('Dependant deleted.')
      await load()
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not delete the dependant.', 'bad')
    }
  }
  const text = (key: keyof typeof empty, label: string) => (
    <label className="field"><span>{label}</span><input className="input" value={filters[key]} onChange={(event) => setFilters({ ...filters, [key]: event.target.value })} /></label>
  )

  return (
    <Panel
      title={`Dependant Information (${employee?.name ?? ''})`}
      extra={<span><button type="button" className="link-btn" onClick={onClose}>&laquo; Back</button> <button type="button" className="log-filter" onClick={() => setOpen(!open)}>Filters</button></span>}
    >
      <div className="log-section"><span>Employee Dependants</span></div>
      {open ? (
        <form onSubmit={(event) => { event.preventDefault(); setApplied(filters); setFilters(empty) }}>
          <div className="filters">
            {text('refno', 'Refno')}{text('name', 'Dependant Name')}{text('relation', 'Relation')}{text('cnic', 'Cnic No')}
            <label className="field"><span>Marital Status</span>
              <select className="input" value={filters.marital} onChange={(event) => setFilters({ ...filters, marital: event.target.value })}>{['--ALL--', ...MARITAL].map((option) => <option key={option}>{option}</option>)}</select>
            </label>
            <label className="field"><span>Nominee</span>
              <select className="input" value={filters.handicap} onChange={(event) => setFilters({ ...filters, handicap: event.target.value })}>{['--ALL--', 'Yes', 'No'].map((option) => <option key={option}>{option}</option>)}</select>
            </label>
          </div>
          <div className="filter-actions">
            <Button type="submit">Apply</Button>
            <Button variant="ghost" onClick={() => { setFilters(empty); setApplied(empty) }}>Clear Filters</Button>
          </div>
        </form>
      ) : null}
      <div className="table-tools">
        <label className="show-rec">Show
          <select className="input mini" value={size} onChange={(event) => setSize(Number(event.target.value))}>{[10, 25, 50, 100].map((option) => <option key={option}>{option}</option>)}</select> Records
        </label>
        <div className="toolbar-btns"><Button onClick={() => { setError(''); setForm({ editing: null, values: blank() }) }}>+ Add New Dependant</Button></div>
      </div>
      <div className="table-wrap">
        <table className="wide">
          <thead><tr><th>S#</th><th>Refno</th><th>Name</th><th>Relation</th><th>Cnic No</th><th>Date Of Birth</th><th>Marital Status</th><th>Nominee</th><th>Actions</th></tr></thead>
          <tbody>
            {shown.map((rec, index) => (
              <tr key={rec.id}>
                <td>{index + 1}</td><td>{refno(rec, index)}</td><td>{rec.cells[1]}</td><td>{rec.cells[2]}</td><td>{rec.cells[3] || '--'}</td><td>{rec.cells[4] || '--'}</td><td>{rec.cells[5]}</td><td>{rec.cells[6]}</td>
                <td>
                  <RecordMenu token={`dependant:${rec.id}`}>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); setError(''); setForm({ editing: rec, values: { refno: rec.cells[0], name: rec.cells[1], relation: rec.cells[2], cnic: rec.cells[3], dob: rec.cells[4], marital: rec.cells[5], handicap: rec.cells[6] === 'Yes' } }) }}>Edit</MenuButton>
                    <MenuButton onClick={() => void remove(rec)}>Delete</MenuButton>
                  </RecordMenu>
                </td>
              </tr>
            ))}
            {shown.length ? null : <tr><td colSpan={9} className="empty">No Record Found</td></tr>}
          </tbody>
        </table>
      </div>
      {form ? (
        <Modal title="Employee Dependants" onClose={() => setForm(null)}>
          <form onSubmit={(event) => { event.preventDefault(); void save() }}>
            <div className="form-grid">
              <label className="field"><span>Refno <b className="req">*</b></span><input className="input" placeholder="Refno" value={form.values.refno} onChange={(event) => setForm({ ...form, values: { ...form.values, refno: event.target.value } })} /></label>
              <label className="field"><span>Dependant Name <b className="req">*</b></span><input className="input" placeholder="Dependant Name" value={form.values.name} onChange={(event) => setForm({ ...form, values: { ...form.values, name: cleanInput('Dependant Name', 'Dependant Name', event.target.value) } })} /></label>
              <label className="field"><span>Relation <b className="req">*</b></span><input className="input" placeholder="Relation" value={form.values.relation} onChange={(event) => setForm({ ...form, values: { ...form.values, relation: event.target.value } })} /></label>
              <label className="field"><span>Cnic No <b className="req">*</b></span><input className="input" placeholder="Cnic No" value={form.values.cnic} onChange={(event) => setForm({ ...form, values: { ...form.values, cnic: cleanInput('Cnic No', 'Cnic No', event.target.value) } })} /></label>
              <label className="field"><span>Marital Status <b className="req">*</b></span>
                <select className="input" value={form.values.marital} onChange={(event) => setForm({ ...form, values: { ...form.values, marital: event.target.value } })}>
                  <option value="">Select One</option>{(form.values.marital && !MARITAL.includes(form.values.marital) ? [form.values.marital, ...MARITAL] : MARITAL).map((option) => <option key={option}>{option}</option>)}
                </select>
              </label>
              <label className="field"><span>Date Of Birth</span><input className="input" type="date" value={form.values.dob} onChange={(event) => setForm({ ...form, values: { ...form.values, dob: event.target.value } })} /></label>
            </div>
            <button type="button" className={`switch${form.values.handicap ? ' on' : ''}`} onClick={() => setForm({ ...form, values: { ...form.values, handicap: !form.values.handicap } })}><i /> Nominee</button>
            {error ? <p className="form-error" role="alert">{error}</p> : null}
            <div className="filter-actions"><Button type="submit">Save</Button></div>
          </form>
        </Modal>
      ) : (error ? <p className="form-error" role="alert">{error}</p> : null)}
    </Panel>
  )
}
