import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, ApiError } from '../../lib/api'
import { formatStamp } from '../../lib/dates'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { DataTable } from '../ui/DataTable'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'
import { Loading } from '../ui/Loading'

export type SettingsSection = 'approval' | 'mandatory' | 'category' | 'additional' | 'general'

export const SECTION_OF_ROUTE: Record<string, SettingsSection> = {
  EmployeeInfoApprovalSettings: 'approval',
  EmployeeFieldMandatorySettings: 'mandatory',
  SuggestionCategory: 'category',
  AdditionalInfoSettings: 'additional',
  EmployeeSetting: 'general',
}

const SIDE: [SettingsSection, string, string][] = [
  ['approval', 'Employee Info Approval Settings', 'EmployeeInfoApprovalSettings'],
  ['mandatory', 'Employee Field Mandatory Settings', 'EmployeeFieldMandatorySettings'],
  ['category', 'Suggestion Category', 'SuggestionCategory'],
  ['additional', 'Additional Info Settings', 'AdditionalInfoSettings'],
  ['general', 'General Employee Setting', 'EmployeeSetting'],
]

const GENERAL = ['First Name', 'Image', 'Last Name', 'Mobile No', 'Email', 'Father Name', 'Employee Reports To']
const ADDITIONAL = ['Marital Status', 'Date Of Birth', 'Place Of Birth', 'Family Code', 'Gender', 'Nationality', 'Religion', 'Cnic No', 'Emirates ID']
const COMPANY = ['Sub Department', 'Designation', 'Division', 'Grade', 'Employee Status', 'Employee Group', 'Joining Date', 'Confirmation Date', 'Resign Date', 'Leaving Date']

type Group = Record<string, string[]>

const APPROVAL_FIELDS: Group = { Fields: [...GENERAL, ...ADDITIONAL, ...COMPANY] }
const MANDATORY_FIELDS: Group = {
  'General Information': ['Last Name', 'Father Name', 'Email', 'Employee Reports To', 'Mobile No'],
  'Additional Information': ADDITIONAL,
  'Company Information': COMPANY,
}
const ADDITIONAL_FIELDS: Group = {
  'General Information': ['First Name', 'Last Name', 'Mobile No', 'Email'],
  'Additional Information': ['Marital Status', 'Gender', 'Birth Date', 'Place Of Birth'],
  'Company Information': ['Employee Status', 'Joining Date', 'Confirmation Date', 'Resign Date'],
  'Custom Field': [],
}

const HISTORY = 'EmployeeSettingHistory'

function useConfig(screen: string) {
  const [values, setValues] = useState<Record<string, string> | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    api<Record<string, string>>(`/settings/${screen}`).then(setValues).catch((failure) => { setValues({}); setError(failure instanceof ApiError ? failure.message : 'Could not load the settings.') })
  }, [screen])
  const save = (next: Record<string, string>) => api<Record<string, string>>(`/settings/${screen}`, { method: 'PUT', body: { values: next } }).then(setValues)
  return { values, save, error }
}

function Toggle({ on, onChange, label }: { on: boolean; onChange: (next: boolean) => void; label: string }) {
  return <button type="button" role="switch" aria-checked={on} aria-label={label} className={`tgl${on ? ' on' : ''}`} onClick={() => onChange(!on)}><span /></button>
}

/** Field list with one or two toggles per row, remembered per field with who changed it and when. */
function ToggleTable({ screen, groups, columns, history }: { screen: string; groups: Group; columns: string[]; history: boolean }) {
  const app = useApp()
  const { values, save, error } = useConfig(screen)
  const [tab, setTab] = useState(Object.keys(groups)[0])
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [shown, setShown] = useState<string | null>(null)
  const [message, setMessage] = useState('')
  useEffect(() => { if (values) setDraft(values) }, [values])
  const fields = groups[tab] ?? []
  const key = (field: string, column: string) => `${tab}|${field}|${column}`
  const get = (field: string, column: string) => (draft[key(field, column)] ?? 'No') === 'Yes'

  const submit = async () => {
    if (!values) return
    const changed = Object.keys(draft).filter((name) => !name.startsWith('mod|') && (draft[name] ?? 'No') !== (values[name] ?? 'No'))
    if (!changed.length) { setMessage('Nothing to save.'); return }
    setBusy(true)
    setMessage('')
    const stamp = formatStamp(new Date().toISOString())
    const next = { ...draft }
    try {
      for (const name of changed) {
        const [group, field, column] = name.split('|')
        next[`mod|${group}|${field}`] = `${stamp}|${app.account?.name ?? ''}`
        if (history) await api(`/records/${HISTORY}`, { method: 'POST', body: { cells: [screen, field, app.account?.name ?? '', stamp, (values[name] ?? 'No') === 'Yes' ? 'Yes' : 'No', draft[name] === 'Yes' ? 'Yes' : 'No', column], status: 'Active' } })
      }
      await save(next)
      app.notify('Settings saved.')
    } catch (failure) {
      setMessage(failure instanceof ApiError ? failure.message : 'Could not save the settings.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      {Object.keys(groups).length > 1 ? (
        <div className="seg emp-tabs" role="tablist">
          {Object.keys(groups).map((name) => <button key={name} type="button" role="tab" aria-selected={tab === name} className={tab === name ? 'active' : ''} onClick={() => setTab(name)}>{name}</button>)}
        </div>
      ) : null}
      {error || message ? <p className="form-error" role="alert">{error || message}</p> : null}
      <DataTable
        empty={tab === 'Custom Field' ? 'No custom fields. Add them under Organization > Custom Fields.' : 'No Record Found'}
        columns={['S#', 'Field Name', ...columns, 'Modified On', ...(history ? ['Action'] : [])]}
        rows={fields.map((field, index) => {
          const [at = '', by = ''] = (draft[`mod|${tab}|${field}`] ?? '').split('|')
          return [
            index + 1, field,
            ...columns.map((column) => <Toggle key={column} on={get(field, column)} label={`${field} ${column}`} onChange={(next) => setDraft((state) => ({ ...state, [key(field, column)]: next ? 'Yes' : 'No' }))} />),
            at ? <div key="m">{at}<div className="muted">By {by}</div></div> : '--',
            ...(history ? [<button key="h" type="button" className="linkish" onClick={() => setShown(field)}>View History</button>] : []),
          ]
        })}
      />
      {fields.length ? <div className="filter-actions"><Button onClick={() => void submit()} disabled={busy || !values}>Save</Button></div> : null}
      {shown ? <HistoryDialog screen={screen} field={shown} title={screen === 'EmployeeFieldMandatory' ? 'Employee Mandatory Setting History' : 'Additional Info Setting History'} onClose={() => setShown(null)} /> : null}
    </div>
  )
}

function HistoryDialog({ screen, field, title, onClose }: { screen: string; field: string; title: string; onClose: () => void }) {
  const [rows, setRows] = useState<string[][] | null>(null)
  useEffect(() => {
    api<{ items: { cells: string[] }[] }>(`/records/${HISTORY}?size=200`)
      .then((page) => setRows(page.items.map((item) => item.cells).filter((cells) => cells[0] === screen && cells[1] === field).reverse()))
      .catch(() => setRows([]))
  }, [screen, field])
  return (
    <Modal title={`${title} (${field})`} wide onClose={onClose}>
      <DataTable columns={['S#', 'Modified By', 'Date', 'From', 'To']} empty={rows === null ? <Loading /> : 'No Record Found'} rows={(rows ?? []).map((cells, index) => [index + 1, cells[2], cells[3], cells[4], cells[5]])} />
      <div className="filter-actions"><Button onClick={onClose}>Close</Button></div>
    </Modal>
  )
}

const YES_NO = ['No', 'Yes']
const CATEGORY = 'SuggestionCategory'

function Categories() {
  const app = useApp()
  const [rows, setRows] = useState<{ id: number; cells: string[]; created_at: string; updated_at: string }[] | null>(null)
  const [name, setName] = useState('')
  const [draft, setDraft] = useState({ anonymous: 'No', email: 'No', notify: 'No', approval: 'Auto Approved' })
  const [editing, setEditing] = useState<number | 'new' | null>(null)
  const [query, setQuery] = useState('')
  const [applied, setApplied] = useState('')
  const [error, setError] = useState('')
  const load = useCallback(() => { api<{ items: { id: number; cells: string[]; created_at: string; updated_at: string }[] }>(`/records/${CATEGORY}?size=200`).then((page) => setRows(page.items)).catch(() => setRows([])) }, [])
  useEffect(() => { load() }, [load])
  const shown = useMemo(() => (rows ?? []).filter((row) => !applied || String(row.cells[0]).toLowerCase().includes(applied.toLowerCase())), [rows, applied])

  const open = (row?: { id: number; cells: string[] }) => {
    setError('')
    setName(row ? String(row.cells[0]) : '')
    setDraft(row ? { anonymous: row.cells[2] || 'No', email: row.cells[3] || 'No', notify: row.cells[4] || 'No', approval: row.cells[5] || 'Auto Approved' } : { anonymous: 'No', email: 'No', notify: 'No', approval: 'Auto Approved' })
    setEditing(row ? row.id : 'new')
  }
  const save = async () => {
    const title = name.trim()
    if (!title) { setError('Suggestion Category is required.'); return }
    if ((rows ?? []).some((row) => row.id !== editing && String(row.cells[0]).toLowerCase() === title.toLowerCase())) { setError('This category already exists.'); return }
    const cells = [title, 'Active', draft.anonymous, draft.email, draft.notify, draft.approval]
    try {
      if (editing === 'new') await api(`/records/${CATEGORY}`, { method: 'POST', body: { cells, status: 'Active' } })
      else await api(`/records/${CATEGORY}/${editing}`, { method: 'PUT', body: { cells, status: 'Active' } })
      setEditing(null)
      load()
      app.notify('Suggestion category saved.')
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not save.')
    }
  }
  const select = (label: string, key: keyof typeof draft, options: string[]) => (
    <label className="field"><span>{label}</span><select className="input" value={draft[key]} onChange={(event) => setDraft((state) => ({ ...state, [key]: event.target.value }))}>{options.map((item) => <option key={item}>{item}</option>)}</select></label>
  )
  return (
    <div>
      <form onSubmit={(event) => { event.preventDefault(); setApplied(query); setQuery('') }}>
        <div className="filters">
          <label className="field"><span>Suggestion Category</span><input className="input" value={query} placeholder="Suggestion Category" onChange={(event) => setQuery(event.target.value)} /></label>
          <label className="field"><span>Flag</span><select className="input"><option>--ALL--</option><option>Yes</option><option>No</option></select></label>
        </div>
        <div className="filter-actions">
          <Button type="submit">Apply</Button>
          <Button variant="ghost" onClick={() => { setQuery(''); setApplied('') }}>Clear Filters</Button>
        </div>
      </form>
      <div className="table-tools"><span /><div className="toolbar-btns"><Button onClick={() => open()}>+ Add Suggestion Category</Button></div></div>
      <DataTable
        empty={rows === null ? <Loading /> : 'No Record Found'}
        columns={['S#', 'Suggestion Category', 'Added On', 'Modified On', 'Action']}
        rows={shown.map((row, index) => [
          index + 1, row.cells[0], formatStamp(row.created_at), formatStamp(row.updated_at),
          <button key="e" type="button" className="linkish" onClick={() => open(row)}>Edit</button>,
        ])}
      />
      {editing !== null ? (
        <Modal title={editing === 'new' ? 'Add Suggestion Category' : 'Edit Suggestion Category'} wide onClose={() => setEditing(null)}>
          <div className="emp-grid filters">
            <label className="field"><span>Suggestion Category<b className="req"> *</b></span><input className="input" value={name} placeholder="Suggestion Category" onChange={(event) => setName(event.target.value)} /></label>
            {select('Suggest Anonymously', 'anonymous', YES_NO)}
            {select('Send Email', 'email', YES_NO)}
            {select('Send Notification', 'notify', YES_NO)}
            {select('Approval/Level Type', 'approval', ['Auto Approved', 'Multi Level'])}
          </div>
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <div className="filter-actions"><Button onClick={() => void save()}>Save</Button></div>
        </Modal>
      ) : null}
    </div>
  )
}

const REQUESTS = ['Employee Profile Request', 'Employee Transfer Request', 'Employee Info Request', 'Employee Resignation Request', 'Additional Info Request']
const LEVELS = ['One Level', 'Two Levels', 'Three Levels', 'Four Levels', 'Five Levels']
const APPROVERS = ['Employee Reporting Line Manager', 'Employee Department Head', 'Employee Station Head', 'Employee Station HR Manager', 'Employee Station Accounts Manager',
  "Employee's Line Manager's Line Manager (Layer 2)", "Employee's Line Manager's Chain (Layer 3)", "Employee's Line Manager's Chain (Layer 4)", 'Employee SubDepartment Head']

type Flow = { type: string; levels: string; steps: { kind: string; approver: string; employee: string }[] }
const blankFlow = (): Flow => ({ type: 'Auto Approved', levels: 'One Level', steps: [] })

function General() {
  const app = useApp()
  const { values, save, error } = useConfig('EmployeeSetting')
  const [flows, setFlows] = useState<Record<string, Flow>>({})
  const [open, setOpen] = useState<string | null>(null)
  const [message, setMessage] = useState('')
  const [prefix, setPrefix] = useState('')
  useEffect(() => { setPrefix(values?.codePrefix ?? '') }, [values?.codePrefix])
  useEffect(() => {
    if (!values) return
    try { setFlows(values.config ? JSON.parse(values.config) as Record<string, Flow> : {}) } catch { setFlows({}) }
  }, [values])
  const flow = (name: string) => flows[name] ?? blankFlow()
  const change = (name: string, patch: Partial<Flow>) => setFlows((state) => {
    const next = { ...blankFlow(), ...state[name], ...patch }
    const count = LEVELS.indexOf(next.levels) + 1
    next.steps = Array.from({ length: next.type === 'Multi Level' ? count : 0 }, (_, i) => next.steps[i] ?? { kind: 'Specific Employee', approver: APPROVERS[0], employee: '' })
    return { ...state, [name]: next }
  })
  const step = (name: string, index: number, patch: Partial<Flow['steps'][number]>) => change(name, { steps: flow(name).steps.map((item, i) => (i === index ? { ...item, ...patch } : item)) })
  const people = app.employees.filter((employee) => employee.accountStatus === 'Active')

  const submit = async () => {
    for (const name of REQUESTS) {
      const item = flow(name)
      if (item.type === 'Multi Level' && item.steps.some((entry) => entry.kind === 'Specific Employee' && !entry.employee)) { setMessage(`${name}: choose an employee for every level.`); setOpen(name); return }
    }
    setMessage('')
    try {
      await save({ config: JSON.stringify(flows) })
      app.notify('Settings saved.')
    } catch (failure) {
      setMessage(failure instanceof ApiError ? failure.message : 'Could not save the settings.')
    }
  }

  return (
    <div className="emp-body">
      {error || message ? <p className="form-error" role="alert">{error || message}</p> : null}
      <div className="code-setting">
        <label className="field"><span>Employee Code Prefix</span><input className="input" value={prefix} placeholder="Continue the newest employee's series" onChange={(event) => setPrefix(event.target.value)} /></label>
        <Button variant="ghost" onClick={() => void save({ codePrefix: prefix.trim() }).then(() => app.notify('Employee code prefix saved.')).catch((failure) => setMessage(failure instanceof ApiError ? failure.message : 'Could not save.'))}>Save Prefix</Button>
        <p className="muted">New employees get the next number after this prefix (for example EMP-0007 then EMP-0008). Leave it empty to follow the series of the newest employee.</p>
      </div>
      {REQUESTS.map((name) => {
        const item = flow(name)
        return (
          <div key={name} className="accordion">
            <button type="button" className="accordion-head" aria-expanded={open === name} onClick={() => setOpen(open === name ? null : name)}>{name}<span>{open === name ? '−' : '+'}</span></button>
            {open === name ? (
              <div className="accordion-body">
                <div className="emp-grid filters">
                  <label className="field"><span>Approval Level Type</span>
                    <select className="input" value={item.type} onChange={(event) => change(name, { type: event.target.value })}><option>Auto Approved</option><option>Multi Level</option></select>
                  </label>
                  {item.type === 'Multi Level' ? (
                    <label className="field"><span>Approval Type</span>
                      <select className="input" value={item.levels} onChange={(event) => change(name, { levels: event.target.value })}>{LEVELS.map((level) => <option key={level}>{level}</option>)}</select>
                    </label>
                  ) : null}
                </div>
                {item.steps.map((entry, index) => (
                  <div key={index} className="emp-grid filters">
                    <label className="field"><span>Select Type</span>
                      <select className="input" value={entry.kind} onChange={(event) => step(name, index, { kind: event.target.value })}><option>Specific Employee</option><option>Other</option></select>
                    </label>
                    {entry.kind === 'Specific Employee' ? (
                      <label className="field"><span>Employee</span>
                        <select className="input" value={entry.employee} onChange={(event) => step(name, index, { employee: event.target.value })}>
                          <option value="">Select One</option>
                          {people.map((employee) => <option key={employee.id} value={`${employee.name} (${employee.code})`}>{employee.name} ({employee.code})</option>)}
                        </select>
                      </label>
                    ) : (
                      <label className="field"><span>Approval Type {index + 1}</span>
                        <select className="input" value={entry.approver} onChange={(event) => step(name, index, { approver: event.target.value })}>{APPROVERS.map((approver) => <option key={approver}>{approver}</option>)}</select>
                      </label>
                    )}
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        )
      })}
      <div className="filter-actions"><Button onClick={() => void submit()} disabled={!values}>Save</Button></div>
    </div>
  )
}

export function EmployeeSettingsPage({ route }: { route: string }) {
  const navigate = useNavigate()
  const section = SECTION_OF_ROUTE[route] ?? 'general'
  return (
    <Panel title={section === 'category' ? 'Suggestion Settings' : 'Employee Settings'}>
      <div className="settings-layout">
        <ul className="settings-side">
          {SIDE.map(([id, label, path]) => (
            <li key={id}><button type="button" className={section === id ? 'active' : ''} onClick={() => navigate(`/employee/${path}`)}>{label}</button></li>
          ))}
        </ul>
        <div className="settings-main">
          {section === 'approval' ? <ToggleTable screen="EmployeeInfoApproval" groups={APPROVAL_FIELDS} columns={['Enable', 'On Approval']} history={false} /> : null}
          {section === 'mandatory' ? <ToggleTable screen="EmployeeFieldMandatory" groups={MANDATORY_FIELDS} columns={['Mandatory Setting']} history /> : null}
          {section === 'category' ? <Categories /> : null}
          {section === 'additional' ? <ToggleTable screen="AdditionalInfoSetting" groups={ADDITIONAL_FIELDS} columns={['Active']} history /> : null}
          {section === 'general' ? <General /> : null}
        </div>
      </div>
    </Panel>
  )
}
