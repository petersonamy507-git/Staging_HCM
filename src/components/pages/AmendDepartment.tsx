import { useEffect, useMemo, useState } from 'react'
import type { Employee } from '../../types'
import { distinct } from '../../data/catalog'
import { api, ApiError } from '../../lib/api'
import { isoDate } from '../../lib/dates'
import { departmentId, patchEmployee } from '../../lib/requests'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { DataTable } from '../ui/DataTable'
import { countOn, FilterToggle, KeyValue, PageSize } from '../ui/Feedback'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'

const SCOPE: [string, keyof Employee][] = [['Country', 'country'], ['Province', 'province'], ['City', 'city'], ['Area', 'area'], ['Vendor', 'vendor'], ['Station', 'station'],
  ['Department', 'department'], ['Sub Department', 'sub'], ['Employee Group', 'group']]

export function AmendDepartment() {
  const app = useApp()
  const today = isoDate(new Date())
  const blank = { ...Object.fromEntries(SCOPE.map(([, key]) => [key, '--ALL--'])), employee: '--ALL--', code: '', from: today, to: today }
  const [draft, setDraft] = useState<Record<string, string>>(blank)
  const [applied, setApplied] = useState<Record<string, string>>(blank)
  const [open, setOpen] = useState(true)
  const [size, setSize] = useState(10)
  const [page, setPage] = useState(1)
  const [departments, setDepartments] = useState<string[]>([])
  const [chosen, setChosen] = useState<Record<string, string>>({})
  const [checked, setChecked] = useState<Record<string, boolean>>({})
  const [sameDialog, setSameDialog] = useState(false)
  const [same, setSame] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => { api<{ name: string }[]>('/departments').then((list) => setDepartments(list.map((item) => item.name))).catch(() => undefined) }, [])
  const active = app.employees.filter((employee) => employee.accountStatus === 'Active')
  const filtered = useMemo(() => active.filter((employee) => {
    for (const [, key] of SCOPE) { const value = applied[key]; if (value && value !== '--ALL--' && employee[key] !== value) return false }
    if (applied.employee !== '--ALL--' && employee.name !== applied.employee) return false
    if (applied.code && !employee.code.toLowerCase().includes(applied.code.toLowerCase())) return false
    return true
  }), [active, applied])
  const pages = Math.max(1, Math.ceil(filtered.length / size))
  const current = Math.min(page, pages)
  const visible = filtered.slice((current - 1) * size, current * size)
  useEffect(() => { setPage(1) }, [applied, size])

  const target = (employee: Employee) => chosen[employee.id] ?? employee.department
  const changed = filtered.filter((employee) => chosen[employee.id] !== undefined && chosen[employee.id] !== employee.department)
  const set = (key: string, value: string) => setDraft((state) => ({ ...state, [key]: value }))

  const save = async () => {
    if (!changed.length) { setError('No department was changed.'); return }
    setBusy(true)
    setError('')
    const failed: string[] = []
    for (const employee of changed) {
      try {
        await patchEmployee(employee.id, { department_id: await departmentId(chosen[employee.id]) })
      } catch (failure) {
        failed.push(`${employee.name}: ${failure instanceof ApiError || failure instanceof Error ? failure.message : 'failed'}`)
      }
    }
    await app.reloadEmployees()
    setChosen({})
    setChecked({})
    setBusy(false)
    if (failed.length) setError(failed.join(' | '))
    else app.notify(`Department updated for ${changed.length} employee(s).`)
  }

  return (
    <Panel title="Amend Employee Department" extra={<FilterToggle onClick={() => setOpen(!open)} />}>
      {open ? (
        <form onSubmit={(event) => { event.preventDefault(); setApplied(draft); setDraft(blank) }}>
          <div className="filters">
            {SCOPE.map(([label, key]) => (
              <label key={key} className="field"><span>{label}</span>
                <select className="input" value={draft[key]} onChange={(event) => set(key, event.target.value)}>
                  <option>--ALL--</option>
                  {distinct(app.employees, key).map((item) => <option key={item}>{item}</option>)}
                </select>
              </label>
            ))}
            <label className="field"><span>Employee</span>
              <select className="input" value={draft.employee} onChange={(event) => set('employee', event.target.value)}>
                <option>--ALL--</option>
                {active.map((employee) => <option key={employee.id}>{employee.name}</option>)}
              </select>
            </label>
            <label className="field"><span>Employee Code</span><input className="input" value={draft.code} placeholder="Employee Code" onChange={(event) => set('code', event.target.value)} /></label>
            <label className="field"><span>From Date</span><input className="input" type="date" value={draft.from} onChange={(event) => set('from', event.target.value)} /></label>
            <label className="field"><span>To Date</span><input className="input" type="date" value={draft.to} onChange={(event) => set('to', event.target.value)} /></label>
          </div>
          <div className="filter-actions">
            <Button type="submit">Apply</Button>
            <Button variant="ghost" onClick={() => { setDraft(blank); setApplied(blank) }}>Clear Filters</Button>
          </div>
        </form>
      ) : null}
      <div className="table-tools">
        <PageSize value={size} onChange={setSize} selected={countOn(checked)} />
        <div className="toolbar-btns">
          <Button onClick={() => { setSame(''); setSameDialog(true) }}>Apply Same Department</Button>
          <Button onClick={() => void save()} disabled={busy}>Save</Button>
        </div>
      </div>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <DataTable
        wide
        columns={[
          <input key="all" type="checkbox" aria-label="Select all" checked={visible.length > 0 && visible.every((employee) => checked[employee.id])}
            onChange={(event) => setChecked(Object.fromEntries(visible.map((employee) => [employee.id, event.target.checked])))} />,
          'S#', 'Employee', 'Employee Details', 'Date', 'Reset to Default', 'Department',
        ]}
        rows={visible.map((employee, index) => [
          <input key="c" type="checkbox" aria-label="Select row" checked={Boolean(checked[employee.id])} onChange={(event) => setChecked((state) => ({ ...state, [employee.id]: event.target.checked }))} />,
          (current - 1) * size + index + 1,
          <ul key="e" className="kv"><li><b>Code :</b> {employee.code}</li><li><b>Name :</b> {employee.name}</li></ul>,
          <KeyValue key="d" rows={[['Country', employee.country], ['Province', employee.province], ['City', employee.city], ['Area', employee.area], ['Vendor', employee.vendor],
            ['Station', employee.station], ['Dept', employee.department], ['Sub Department', employee.sub], ['Group', employee.group]]} />,
          applied.from,
          <input key="r" type="checkbox" aria-label="Reset to default" checked={chosen[employee.id] === undefined} onChange={() => setChosen((state) => { const next = { ...state }; delete next[employee.id]; return next })} />,
          <select key="s" className="input" value={target(employee)} onChange={(event) => setChosen((state) => ({ ...state, [employee.id]: event.target.value }))}>
            {[...new Set([employee.department, ...departments])].filter(Boolean).map((name) => <option key={name}>{name}</option>)}
          </select>,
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
      {sameDialog ? (
        <Modal title="Apply Same Department" onClose={() => setSameDialog(false)}>
          <label className="field"><span>Department</span>
            <select className="input" value={same} onChange={(event) => setSame(event.target.value)}>
              <option value="">Select One</option>
              {departments.map((name) => <option key={name}>{name}</option>)}
            </select>
          </label>
          <p className="muted">Applies to the {Object.values(checked).filter(Boolean).length} selected row(s). Nothing is saved until you press Save.</p>
          <div className="filter-actions">
            <Button disabled={!same} onClick={() => {
              setChosen((state) => ({ ...state, ...Object.fromEntries(filtered.filter((employee) => checked[employee.id]).map((employee) => [employee.id, same])) }))
              setSameDialog(false)
            }}>Apply</Button>
          </div>
        </Modal>
      ) : null}
    </Panel>
  )
}
