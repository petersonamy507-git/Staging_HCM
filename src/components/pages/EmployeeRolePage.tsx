import { useCallback, useEffect, useState } from 'react'
import { api, ApiError } from '../../lib/api'
import { can } from '../../lib/access'
import { headerKey, tableRecords } from '../../lib/uploads'
import { patchEmployee } from '../../lib/requests'
import { useApp } from '../../state/AppProvider'
import { GridUpload } from '../attendance/Shared'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'
import { PermissionMatrix, type Catalog } from './PermissionMatrix'

const TABS = ['Employee Role', 'Copy Role', 'Role Templates'] as const

type TemplateInfo = { name: string; built_in: boolean; fixed: boolean; customised: boolean; permissions: string[]; employees: number }
type EmployeeAccess = {
  employee_id: number; name: string; code: string; template: string; template_permissions: string[]; granted: string[]; revoked: string[]; effective: string[]
  login_role: string | null; has_login: boolean; in_sync: boolean; entities: string[]
}
type EntityOptions = { entities: string[]; all_allowed: boolean }

const message = (failure: unknown, fallback: string) => (failure instanceof ApiError || failure instanceof Error ? failure.message : fallback)
const same = (a: string[], b: string[]) => a.length === b.length && a.every((item) => b.includes(item))

export function EmployeeRolePage() {
  const app = useApp()
  const manage = can(app.account, 'write:access')
  const [tab, setTab] = useState<(typeof TABS)[number]>(TABS[0])
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [templates, setTemplates] = useState<TemplateInfo[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [employeeId, setEmployeeId] = useState('')
  const [access, setAccess] = useState<EmployeeAccess | null>(null)
  const [mine, setMine] = useState<string[]>([])  // the permissions as being edited for the selected employee
  const [apply, setApply] = useState(false)
  const [pickedRole, setPickedRole] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [template, setTemplate] = useState('')
  const [draft, setDraft] = useState<string[]>([])  // the permissions as being edited for the selected template
  const [creating, setCreating] = useState(false)
  const [title, setTitle] = useState('')
  const [cloneOf, setCloneOf] = useState('')
  const [uploading, setUploading] = useState(false)
  const [entityOptions, setEntityOptions] = useState<EntityOptions>({ entities: [], all_allowed: true })
  const [entityPick, setEntityPick] = useState<string[]>([])  // the entities as being edited for the selected employee
  const [entitySome, setEntitySome] = useState(false)  // "Only these entities" (false = All Entities)
  const people = app.employees.filter((employee) => employee.accountStatus === 'Active')
  const names = templates.map((item) => item.name)
  const selected = people.find((employee) => employee.id === employeeId)
  const picked = templates.find((item) => item.name === template)

  const loadTemplates = useCallback(() => api<TemplateInfo[]>('/access/templates').then(setTemplates).catch(() => undefined), [])
  useEffect(() => {
    void loadTemplates()
    api<Catalog>('/access/catalog').then(setCatalog).catch(() => undefined)
    api<EntityOptions>('/access/entities').then(setEntityOptions).catch(() => undefined)
  }, [loadTemplates])

  const loadAccess = useCallback(async (id: string) => {
    if (!id) { setAccess(null); return }
    try {
      const found = await api<EmployeeAccess>(`/access/employees/${id}`)
      setAccess(found)
      setMine(found.effective)
      setEntityPick(found.entities)
      setEntitySome(found.entities.length > 0)
    } catch (failure) {
      setAccess(null)
      setError(message(failure, 'Could not load the permissions.'))
    }
  }, [])
  useEffect(() => { void loadAccess(employeeId) }, [employeeId, loadAccess])
  useEffect(() => { setDraft(picked?.permissions ?? []) }, [picked])

  const run = async (job: () => Promise<void>, done: string) => {
    setBusy(true)
    setError('')
    try {
      await job()
      app.notify(done)
    } catch (failure) {
      setError(message(failure, 'Could not save.'))
    } finally {
      setBusy(false)
    }
  }

  const label = (employee: { name: string; code: string }) => `${employee.name} (${employee.code})`
  const employeeSelect = (value: string, set: (id: string) => void, empty: string) => (
    <select className="input" value={value} onChange={(event) => set(event.target.value)}>
      <option value="">{empty}</option>
      {people.map((employee) => <option key={employee.id} value={employee.id}>{label(employee)}</option>)}
    </select>
  )

  // What differs from the template is what the person has of their own: given or taken away.
  const saveEmployee = () => access && run(async () => {
    const base = access.template_permissions
    const expanded = base.includes('*') && catalog ? catalog.permissions : base
    const granted = mine.filter((item) => !expanded.includes(item))
    const revoked = expanded.filter((item) => !mine.includes(item))
    await api(`/access/employees/${access.employee_id}`, { method: 'PUT', body: { granted, revoked } })
    await loadAccess(employeeId)
  }, 'Permissions saved.')

  const unsaved = Boolean(access) && !same(mine, access?.effective ?? [])
  const entitiesWanted = entitySome ? entityPick : []
  const entitiesUnsaved = Boolean(access) && !same(entitiesWanted, access?.entities ?? [])
  const saveEntities = () => access && run(async () => {
    if (entitySome && !entityPick.length) throw new Error('Tick at least one entity, or choose All Entities.')
    await api(`/access/employees/${access.employee_id}/entities`, { method: 'PUT', body: { entities: entitiesWanted } })
    await loadAccess(employeeId)
  }, entitySome ? 'Entity rights saved.' : 'This person can now see All Entities.')

  return (
    <Panel title="Employee Role" extra={tab === 'Employee Role' ? <button type="button" className="link-btn" onClick={() => setUploading(true)}>Upload Role Excel</button> : undefined}>
      <div className="split-setup role-split">
        <nav className="inner-nav log-tabs vertical" aria-label="Employee Role" role="tablist">
          {TABS.map((name) => <button key={name} type="button" role="tab" aria-selected={tab === name} className={tab === name ? 'active' : ''} onClick={() => { setTab(name); setError('') }}>{name}</button>)}
        </nav>
        <div className="role-main">
          <div className="log-section">{tab}</div>
          {error ? <p className="form-error" role="alert">{error}</p> : null}

      {tab === 'Employee Role' ? (
        <div className="emp-body">
          <div className="role-bar">
            <label className="field"><span>Employee</span>{employeeSelect(employeeId, setEmployeeId, 'Please Select an Employee')}</label>
            <Button disabled={!selected} onClick={() => { setPickedRole(selected?.role ?? ''); setApply(true) }}>Apply Role Templates</Button>
          </div>
          {selected ? (
            <ul className="kv">
              <li><b>Employee :</b> {label(selected)}</li>
              <li><b>Current Role Template :</b> {selected.role || '--'}</li>
              <li><b>Department :</b> {selected.department || '--'}</li>
              <li><b>Designation :</b> {selected.designation || '--'}</li>
            </ul>
          ) : <p className="empty">Please Select an Employee</p>}
          {selected && access && catalog ? (
            <>
            <div className="perm-card">
              <h4>Entity Rights</h4>
              <p className="muted">
                Which entities (employee groups) {access.name}'s login can see and work with in full: their employees, attendance, leave, payroll, requests, reports and dashboards.
                {manage ? ' Choose All Entities, or tick one or more entities.' : ' You can look at this; changing it needs permission to manage roles.'}
              </p>
              <label className="check-row">
                <input type="radio" name="entity-mode" disabled={!manage || !entityOptions.all_allowed} checked={!entitySome} onChange={() => setEntitySome(false)} /> All Entities
              </label>
              <label className="check-row">
                <input type="radio" name="entity-mode" disabled={!manage} checked={entitySome} onChange={() => setEntitySome(true)} /> Only these entities
              </label>
              {entitySome ? (
                <div className="role-entities">
                  {entityOptions.entities.map((name) => (
                    <label key={name} className="check-row">
                      <input type="checkbox" disabled={!manage} checked={entityPick.includes(name)} onChange={(event) => setEntityPick(event.target.checked ? [...entityPick, name] : entityPick.filter((item) => item !== name))} /> {name}
                    </label>
                  ))}
                </div>
              ) : null}
              {manage ? (
                <div className="filter-actions">
                  <Button disabled={busy || !entitiesUnsaved} onClick={() => void saveEntities()}>Save Entity Rights</Button>
                  <Button variant="ghost" disabled={busy || !entitiesUnsaved} onClick={() => { setEntityPick(access.entities); setEntitySome(access.entities.length > 0) }}>Undo</Button>
                </div>
              ) : null}
            </div>
            <div className="perm-card">
              <h4>Permissions</h4>
              <p className="muted">
                Everything below comes from the <b>{access.template || 'User'}</b> template. {manage ? 'Tick or clear a permission to change it for this person only.' : 'You can look at these; changing them needs permission to manage roles.'}
              </p>
              {!access.in_sync && access.has_login ? (
                <p className="form-error" role="status">
                  This person's login still works with the permissions of an older role, not the ones shown.
                  {manage ? <> <button type="button" className="link-btn" disabled={busy} onClick={() => void run(async () => { await api(`/access/employees/${access.employee_id}/apply`, { method: 'POST' }); await loadAccess(employeeId) }, 'The login now follows the template.')}>Apply to the login</button></> : null}
                </p>
              ) : null}
              {!access.has_login ? <p className="muted">This employee has no login yet; the permissions apply once one is created.</p> : null}
              <PermissionMatrix catalog={catalog} value={mine} baseline={access.template_permissions} onChange={manage ? setMine : undefined} readOnly={!manage} />
              {manage ? (
                <div className="filter-actions">
                  <Button disabled={busy || !unsaved} onClick={() => void saveEmployee()}>Save Permissions</Button>
                  <Button variant="ghost" disabled={busy || (!access.granted.length && !access.revoked.length && !unsaved)} onClick={() => setMine(access.template_permissions.includes('*') && catalog ? catalog.permissions : access.template_permissions)}>Reset to template</Button>
                </div>
              ) : null}
            </div>
            </>
          ) : null}
        </div>
      ) : null}

      {tab === 'Copy Role' ? (
        <div className="emp-body">
          <label className="field"><span>Copy Roles From (Source)<b className="req"> *</b></span>{employeeSelect(from, setFrom, 'Please Select an Employee')}</label>
          <label className="field"><span>Copy Roles To (Destination)<b className="req"> *</b></span>{employeeSelect(to, setTo, 'Please Select an Employee')}</label>
          <p className="muted">The template, the person's own permissions and their Entity Rights are copied.</p>
          <div className="filter-actions">
            <Button disabled={busy} onClick={() => {
              const source = people.find((employee) => employee.id === from)
              if (!source || !to) { setError('Select both employees.'); return }
              if (from === to) { setError('Source and destination must be different.'); return }
              void run(async () => {
                await patchEmployee(to, { role_name: source.role || 'User' })
                if (manage) {
                  const own = await api<EmployeeAccess>(`/access/employees/${from}`)
                  await api(`/access/employees/${to}`, { method: 'PUT', body: { granted: own.granted, revoked: own.revoked } })
                  await api(`/access/employees/${to}/entities`, { method: 'PUT', body: { entities: own.entities } })
                }
                await app.reloadEmployees()
                setFrom('')
                setTo('')
              }, `Role "${source.role || 'User'}" copied.`)
            }}>Save</Button>
          </div>
        </div>
      ) : null}

      {tab === 'Role Templates' ? (
        <div className="emp-body">
          <div className="role-bar">
            <label className="field"><span>Role Template</span>
              <select className="input" value={template} onChange={(event) => setTemplate(event.target.value)}>
                <option value="">Select One</option>
                {templates.map((item) => <option key={item.name} value={item.name}>{item.name}{item.fixed ? ' (full access)' : ''}</option>)}
              </select>
            </label>
            {manage ? <Button onClick={() => { setTitle(''); setCloneOf(''); setCreating(true) }}>Create New Template</Button> : null}
          </div>
          {picked && catalog ? (
            <div className="perm-card">
              <h4>{picked.name}</h4>
              <p className="muted">
                {picked.employees} employee(s) use this template.
                {picked.fixed ? ' Full access cannot be edited.' : manage ? ' Tick the permissions this template gives, then save.' : ' You can look at these; changing them needs permission to manage roles.'}
                {picked.built_in && picked.customised ? ' Its permissions were edited from the built-in ones.' : ''}
              </p>
              <PermissionMatrix catalog={catalog} value={draft} onChange={manage && !picked.fixed ? setDraft : undefined} readOnly={!manage || picked.fixed} />
              {manage && !picked.fixed ? (
                <div className="filter-actions">
                  <Button disabled={busy || same(draft, picked.permissions)} onClick={() => void run(async () => {
                    await api(`/access/templates/${encodeURIComponent(picked.name)}`, { method: 'PUT', body: { permissions: draft } })
                    await loadTemplates()
                    await app.reloadEmployees()
                  }, 'Template permissions saved.')}>Save Permissions</Button>
                  {picked.customised ? (
                    <Button variant="ghost" disabled={busy} onClick={() => void run(async () => {
                      await api(`/access/templates/${encodeURIComponent(picked.name)}`, { method: 'DELETE' })
                      if (!picked.built_in) setTemplate('')
                      await loadTemplates()
                      await app.reloadEmployees()
                    }, picked.built_in ? 'Back to the built-in permissions.' : 'Template deleted.')}>{picked.built_in ? 'Reset to built-in' : 'Delete Template'}</Button>
                  ) : null}
                </div>
              ) : null}
              <h4>Employees with this template</h4>
              <ul className="kv">{app.employees.filter((employee) => employee.role === picked.name).slice(0, 25).map((employee) => <li key={employee.id}>{label(employee)}</li>)}</ul>
            </div>
          ) : <p className="empty">Please Select a Role Template</p>}
        </div>
      ) : null}

        </div>
      </div>

      {uploading ? (
        <GridUpload title="Upload Role Excel" templateKey="employee-role" templateFile="EmployeeRoleTemplate" onClose={() => setUploading(false)} onSave={async (table) => {
          const rows = tableRecords(table).map((row) => Object.fromEntries(Object.entries(row).map(([key, value]) => [headerKey(key), value])))
          if (!rows.length || !('employeecode' in rows[0]) || !('roletemplate' in rows[0])) throw new Error('The file needs the columns EmployeeCode and RoleTemplate. Download the sample for the layout.')
          let done = 0
          const skipped: string[] = []
          for (const row of rows) {
            const person = app.employees.find((item) => item.code === row.employeecode)
            if (!person) { skipped.push(`${row.employeecode} (no such employee)`); continue }
            if (!names.includes(row.roletemplate)) { skipped.push(`${row.employeecode} (unknown role template "${row.roletemplate}")`); continue }
            await patchEmployee(person.id, { role_name: row.roletemplate })
            done += 1
          }
          await app.reloadEmployees()
          return `${done} role(s) updated.${skipped.length ? ` Skipped: ${skipped.slice(0, 5).join(', ')}${skipped.length > 5 ? ` and ${skipped.length - 5} more` : ''}.` : ''}`
        }} />
      ) : null}

      {apply ? (
        <Modal title="Role Templates" onClose={() => setApply(false)}>
          <label className="field"><span>Role Template</span>
            <select className="input" value={pickedRole} onChange={(event) => setPickedRole(event.target.value)}>
              <option value="">Select One</option>
              {names.map((name) => <option key={name}>{name}</option>)}
            </select>
          </label>
          <div className="filter-actions">
            <Button disabled={busy || !pickedRole} onClick={() => void run(async () => { await patchEmployee(employeeId, { role_name: pickedRole }); await app.reloadEmployees(); await loadAccess(employeeId); setApply(false) }, 'Role template applied.')}>Save</Button>
          </div>
        </Modal>
      ) : null}

      {creating ? (
        <Modal title="Add New Template" onClose={() => setCreating(false)}>
          <label className="field"><span>Template Title<b className="req"> *</b></span><input className="input" value={title} placeholder="Template Title" onChange={(event) => setTitle(event.target.value)} /></label>
          <label className="field"><span>Clone it from Another Template?</span>
            <select className="input" value={cloneOf} onChange={(event) => setCloneOf(event.target.value)}>
              <option value="">No</option>
              {names.map((name) => <option key={name}>{name}</option>)}
            </select>
          </label>
          <div className="filter-actions">
            <Button disabled={busy} onClick={() => {
              const name = title.trim()
              if (!name) { setError('Template title is required.'); return }
              void run(async () => {
                await api('/access/templates', { method: 'POST', body: { name, clone_of: cloneOf } })
                await loadTemplates()
                setTemplate(name)
                setCreating(false)
              }, 'Template created. Now choose its permissions.')
            }}>Save</Button>
          </div>
        </Modal>
      ) : null}
    </Panel>
  )
}
