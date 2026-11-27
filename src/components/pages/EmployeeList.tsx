import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import type { Employee, EmployeeFilters } from '../../types'
import { defaultEmployeeFilters, distinct, filterEmployees } from '../../data/catalog'
import { can, canDeleteEmployee } from '../../lib/access'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { DataTable } from '../ui/DataTable'
import { FilterForm, type FieldConfig } from '../ui/Field'
import { CheckMark, countOn, FilterToggle, KeyValue, PageSize } from '../ui/Feedback'
import { Icon } from '../ui/Icon'
import { Panel } from '../ui/Panel'
import { MenuButton, RecordMenu } from '../lists/RecordMenu'
import { CredentialsDialog, ExportDialog, GenerateLinkDialog, RehireDialog, UploadDialog } from './EmployeeDialogs'
import { EmployeeDependants } from './EmployeeDependants'
import { EmployeeForm, type EmployeeDetail } from './EmployeeForm'
import { AssignShiftDialog } from './EmployeeDialogs'
import { EmployeeProfileView } from './EmployeeProfileView'

type Dialog = null | { kind: 'export' | 'upload' | 'credentials' | 'rehire' } | { kind: 'link' | 'delete'; employee: Employee } | { kind: 'shift'; created: EmployeeDetail }

export function EmployeeList() {
  const app = useApp()
  const [params, setParams] = useSearchParams()
  const [dialog, setDialog] = useState<Dialog>(null)
  const [page, setPage] = useState(1)
  const filters = app.filters.employee
  const filtered = [...filterEmployees(app.employees, filters)].sort((a, b) => Number(b.id) - Number(a.id))  // newest record first, so a new employee shows at the top
  const size = app.sizes.employee ?? 10
  const pages = Math.max(1, Math.ceil(filtered.length / size))
  const current = Math.min(page, pages)
  const visible = filtered.slice((current - 1) * size, current * size)
  useEffect(() => { setPage(1) }, [filters, size])
  const open = (key: 'form' | 'view' | 'dependants', value: string) => setParams({ [key]: value })
  const back = () => setParams({})
  // The server refuses what a login may not do; the buttons only follow it, so nobody is offered an action that ends in an error.
  const mayWrite = can(app.account, 'write:employee')
  const mayDelete = canDeleteEmployee(app.account)
  const maySeeSensitive = can(app.account, 'read:sensitive')
  const formId = mayWrite ? params.get('form') : null  // Edit / Add Employee are for logins that may write employees; typing ?form=<id> in the address must not open them for anybody else
  if (formId) return <EmployeeForm key={formId} id={formId === 'new' ? null : formId} onClose={back} onCreated={(employee) => { back(); setDialog({ kind: 'shift', created: employee }) }} />
  const viewId = params.get('view')
  if (viewId) return <EmployeeProfileView id={viewId} onClose={back} />
  const dependantsId = params.get('dependants')
  if (dependantsId) return <EmployeeDependants id={dependantsId} onClose={back} />
  const allChecked = visible.length > 0 && visible.every((employee) => app.selected.employee?.[employee.id])
  const options = (key: keyof Employee, extra: string[] = []) => ['--ALL--', ...extra, ...distinct(app.employees, key)]

  const SEVERAL = ['country', 'province', 'city', 'area', 'vendor', 'station', 'department', 'sub', 'group', 'designation', 'division', 'empStatus', 'region', 'role', 'reportsTo']
  const fields: FieldConfig[] = [
    ['Country', 'country', options('country')],
    ['Province', 'province', options('province')],
    ['City', 'city', options('city')],
    ['Area', 'area', options('area')],
    ['Vendor', 'vendor', options('vendor')],
    ['Station', 'station', options('station')],
    ['Department', 'department', options('department')],
    ['Sub Department', 'sub', options('sub')],
    ['Employee Group', 'group', options('group')],
    ['Designation', 'designation', options('designation')],
    ['Division', 'division', options('division')],
    ['Employee Code', 'code', null, 'Employee Code'],
    ['Employee Name', 'name', null, 'Type something'],
    ['User Name', 'username', null, 'Type something'],
    ['Status', 'status', ['--ALL--', 'Active', 'Inactive']],
    ['Employee Status', 'empStatus', ['ALL', ...distinct(app.employees, 'employmentStatus')]],
    ['Region', 'region', options('region')],
    ['Documents Attached', 'docs', ['ALL', 'Yes', 'No']],
    ['Assets Exists', 'assets', ['ALL', 'Yes', 'No']],
    ['Roles Template', 'role', options('role')],
    ['Cnic #', 'cnic', null, ''],
    ['Emirates ID', 'emirates', null, ''],
    ['Flag', 'flag', ['--ALL--', 'Yes', 'No']],
    ['Employee Reports To', 'reportsTo', options('reportsTo')],
    ['Blacklist/Whitelist', 'watch', ['Whitelist', 'Blacklist', 'All']],
  ].map(([label, name, opts, placeholder]) => ({
    label: String(label),
    name: String(name),
    type: !opts ? 'text' as const : SEVERAL.includes(String(name)) ? 'multi' as const : 'select' as const,
    options: opts ? opts as string[] : [],
    value: defaultEmployeeFilters[name as keyof EmployeeFilters] ?? '',  // the boxes always start at their standard values; the list keeps what was applied
    placeholder: placeholder ? String(placeholder) : '',
  }))

  return (
    <Panel title="Employee" extra={<FilterToggle onClick={() => app.toggleFilters('employee')} />}>
      {app.openFilters.employee !== false ? (
        <FilterForm
          resetAfterApply
          fields={fields}
          onApply={app.applyEmployeeFilters}
          onClear={app.clearEmployeeFilters}
        />
      ) : null}
      <div className="table-tools">
        <PageSize value={app.sizes.employee ?? 10} onChange={(size) => app.setPageSize('employee', size)} selected={countOn(app.selected.employee ?? {})} />
        <div className="toolbar-btns">
          {maySeeSensitive ? <Button onClick={() => setDialog({ kind: 'export' })}>Export Data</Button> : null}
          {mayWrite ? <Button onClick={() => setDialog({ kind: 'upload' })}>Upload Excel</Button> : null}
          {mayWrite ? <Button onClick={() => setDialog({ kind: 'credentials' })}>Send Credentials</Button> : null}
          {mayWrite ? <Button onClick={() => open('form', 'new')}>+ Add New Employee</Button> : null}
          {mayWrite ? <Button onClick={() => setDialog({ kind: 'rehire' })}>+ Re-Hire Employee</Button> : null}
        </div>
      </div>
      <DataTable
        wide
        columns={[
          '',
          <span key="head"><input type="checkbox" aria-label="Select all employees" checked={Boolean(allChecked)} onChange={(event) => app.toggleAll('employee', visible.map((employee) => employee.id), event.target.checked)} /> S# / Employee</span>,
          'Details', 'Role Template', 'M.Att Allow', 'W.Att Allow', 'Active', 'Added On', 'Modified On', 'Action',
        ]}
        rows={visible.map((employee) => [
          <button key="bookmark" type="button" className={`icon-hit${app.bookmarks[employee.id] ? ' on' : ''}`} aria-label="Bookmark" onClick={() => app.toggleBookmark(employee.id)}><Icon name="bookmark" /></button>,
          <div key="id">
            <input type="checkbox" aria-label="Select row" checked={Boolean(app.selected.employee?.[employee.id])} onChange={(event) => app.toggleRow('employee', employee.id, event.target.checked)} />
            <ul className="kv">
              <li><b>Code :</b> {employee.code}</li>
              <li><b>Punch Code :</b> {employee.punch}</li>
              <li><b>Name :</b> <button type="button" className="linkish" onClick={() => open('view', employee.id)}>{employee.name}</button></li>
              <li><b>Cnic # :</b> {employee.cnic}</li>
              <li><b>Emirates ID :</b> {employee.emirates || '--'}</li>
              <li><b>User Name :</b> {employee.username} ({employee.accountStatus})</li>
            </ul>
          </div>,
          <KeyValue key="details" rows={[
            ['Country', employee.country], ['Province', employee.province], ['City', employee.city], ['Area', employee.area],
            ['Station', employee.station], ['Department', employee.department], ['Sub Dep', employee.sub], ['Group', employee.group],
            ['Designation', employee.designation], ['Division', employee.division], ['Grade', employee.grade], ['Joining Date', employee.joining],
            ['Status', employee.employmentStatus], ['Vendor', employee.vendor], ['Doc. Exists', employee.docs], ['Asset Exists', employee.assets],
          ]} />,
          employee.role,
          <CheckMark key="m" on={employee.mAtt} />,
          <CheckMark key="w" on={employee.wAtt} />,
          <CheckMark key="a" on={employee.accountStatus === 'Active'} />,
          <div key="added">{employee.addedOn}<div className="muted">By {employee.addedBy}</div></div>,
          <div key="modified">{employee.modified}{employee.modified !== '--' ? <div className="muted">By {employee.modifiedBy ?? '--'}</div> : null}</div>,
          <RecordMenu key="menu" token={`employee:${employee.id}`}>
            {mayWrite ? <MenuButton onClick={() => open('form', employee.id)}>Edit</MenuButton> : null}
            <MenuButton onClick={() => open('view', employee.id)}>View Employee</MenuButton>
            <MenuButton onClick={() => open('dependants', employee.id)}>Dependant Information</MenuButton>
            {mayWrite ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); setDialog({ kind: 'link', employee }) }}>Generate Link</MenuButton> : null}
            {mayWrite ? <MenuButton onClick={() => void app.setEmployeeFlags(employee.id, { account_status: employee.accountStatus === 'Active' ? 'Inactive' : 'Active' })}>{employee.accountStatus === 'Active' ? 'InActive' : 'Active'}</MenuButton> : null}
            {mayWrite ? <MenuButton onClick={() => void app.setEmployeeFlags(employee.id, { watch: employee.watch === 'Blacklist' ? 'Whitelist' : 'Blacklist' })}>{employee.watch === 'Blacklist' ? 'Whitelist' : 'Blacklist'}</MenuButton> : null}
            {mayDelete && employee.id !== app.account?.employeeId ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); setDialog({ kind: 'delete', employee }) }}>Delete</MenuButton> : null}
          </RecordMenu>,
        ])}
      />
      {filtered.length ? (
        <div className="log-pager">
          <span>Records {(current - 1) * size + 1} - {Math.min(current * size, filtered.length)} of {filtered.length}</span>
          <div>
            <button type="button" disabled={current === 1} onClick={() => setPage(1)}>First</button>
            {Array.from({ length: Math.min(7, pages) }, (_, i) => Math.max(1, Math.min(current - 3, pages - 6)) + i).map((n) => (
              <button key={n} type="button" className={n === current ? 'on' : ''} onClick={() => setPage(n)}>{n}</button>
            ))}
            <button type="button" disabled={current === pages} onClick={() => setPage(current + 1)}>Next</button>
            <button type="button" disabled={current === pages} onClick={() => setPage(pages)}>Last</button>
          </div>
        </div>
      ) : null}
      {dialog?.kind === 'export' ? <ExportDialog rows={filtered} onClose={() => setDialog(null)} /> : null}
      {dialog?.kind === 'upload' ? <UploadDialog onClose={() => setDialog(null)} /> : null}
      {dialog?.kind === 'credentials' ? <CredentialsDialog preselected={Object.entries(app.selected.employee ?? {}).filter(([, on]) => on).map(([key]) => key)} onClose={() => setDialog(null)} /> : null}
      {dialog?.kind === 'rehire' ? <RehireDialog onClose={() => setDialog(null)} onRehired={(employeeId) => open('form', employeeId)} /> : null}
      {dialog?.kind === 'link' ? <GenerateLinkDialog employee={dialog.employee} onClose={() => setDialog(null)} /> : null}
      {dialog?.kind === 'delete' ? (
        <ConfirmDialog title="Delete employee?" confirmLabel="Delete" onCancel={() => setDialog(null)} onConfirm={async () => { const problem = await app.deleteEmployee(dialog.employee.id); if (problem) return problem; setDialog(null) }}>
          <p><b>{dialog.employee.name}</b> ({dialog.employee.code}) will be removed from every list, report and payroll, and their login will stop working. To keep the employee in the lists, use InActive instead.</p>
        </ConfirmDialog>
      ) : null}
      {dialog?.kind === 'shift' ? <AssignShiftDialog code={dialog.created.code} name={dialog.created.name} onClose={() => setDialog(null)} /> : null}
    </Panel>
  )
}
