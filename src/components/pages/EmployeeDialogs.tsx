import { useEffect, useMemo, useState } from 'react'
import { ApiError, api, downloadFile, uploadFile } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import type { Employee } from '../../types'
import { Button } from '../ui/Button'
import { downloadTemplate, UPLOAD_ACCEPT } from '../../lib/uploads'
import { uploadInfo } from '../../data/uploads'
import { Modal } from '../ui/Modal'
import { MultiSelect } from '../ui/MultiSelect'
import { KeyValue } from '../ui/Feedback'
import { displayDate, todayIso } from '../../lib/dates'
import { useConstants } from '../../lib/options'

type PasswordLink = { employee_id: number; code: string; name: string; email: string; token: string; expires_in_hours: number }
const linkFor = (token: string) => `${window.location.origin}/setup-password?token=${encodeURIComponent(token)}`

export function ExportDialog({ rows, onClose }: { rows: Employee[]; onClose: () => void }) {
  const app = useApp()
  const [kind, setKind] = useState<'list' | 'specific'>('list')
  const [busy, setBusy] = useState(false)
  const run = async () => {
    setBusy(true)
    try {
      if (kind === 'list') await downloadFile('/employees/export', 'EmployeeTemplate.xlsx')
      else app.download('EmployeeSpecific.csv', [
        ['Code', 'Punch Code', 'Name', 'Department', 'Designation', 'Station', 'Employee Status', 'Joining Date', 'Status', 'Reports To'],
        ...rows.map((e) => [e.code, e.punch, e.name, e.department, e.designation, e.station, e.employmentStatus, e.joining, e.accountStatus, e.reportsTo]),
      ])
      onClose()
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not export.', 'bad')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title="Export Data" onClose={onClose}>
      <div className="radio-row">
        <label><input type="radio" name="export" checked={kind === 'list'} onChange={() => setKind('list')} /> Employee List</label>
        <label><input type="radio" name="export" checked={kind === 'specific'} onChange={() => setKind('specific')} /> Employee Specific</label>
      </div>
      <p className="muted">{kind === 'list' ? 'Every employee, in the Excel employee template (all columns). This file can be edited and uploaded again.' : `The ${rows.length} employees matching the current filters, as a CSV of the list columns.`}</p>
      <div className="filter-actions"><Button onClick={() => void run()} disabled={busy}>Export</Button></div>
    </Modal>
  )
}

/** The upload types of Employee List > Upload Excel: where each posts, which sample workbook it has and how rows are matched. */
const UPLOADS = [
  { id: 'employee', label: 'Employees', path: '/employees/import', template: 'employee', note: 'Employees are matched by Employee Code: existing ones are updated, new ones are added. Nothing is deleted.' },
  { id: 'specific', label: 'Employee Specific', path: '/employees/import/specific', template: 'employee-specific', note: 'Updates only the columns you fill in for employees that already exist (matched by Employee Code); blank cells change nothing.' },
  { id: 'dependants', label: 'Dependants', path: '/employees/import/dependants', template: 'employee-dependant', note: 'Adds dependants (name and relation are required) to the employee.' },
  { id: 'education', label: 'Education', path: '/employees/import/education', template: 'employee-education', note: 'Adds academic qualifications to the employee profile.' },
  { id: 'history', label: 'Work History', path: '/employees/import/history', template: 'employee-work-history', note: 'Adds previous employment to the employee profile.' },
  { id: 'assets', label: 'Assets', path: '/employees/import/assets', template: 'employee-asset', note: 'Adds assets to the employee (matched by Employee Code). An asset already recorded is skipped.' },
  { id: 'rehire', label: 'Rehire Employee', path: '/employees/import/rehire', template: 'rehire', note: 'A former employee is found by CNIC and comes back under a new employee code (the old record stays as history), with the details in the row and a new joining date.' },
] as const

/** Employee Specific > Employee Fields: the template column of each choice, in the order of the sample workbook. */
const SPECIFIC_FIELDS: [column: string, label: string][] = [
  ['PunchCode', 'Punch Code'], ['FirstName', 'First Name'], ['LastName', 'Last Name'], ['FatherName', 'Father Name'], ['MobileNo', 'Mobile No'], ['Email', 'Email'],
  ['AllowAttendanceFromMobile', 'Allow Attendance From Mobile'], ['AllowAttendanceFromWeb', 'Allow Attendance From Web'], ['RoleTemplate', 'Role Template'], ['AllowEmployeeLogin', 'Allow Employee Login'],
  ['MaritalStatus', 'Marital Status'], ['Gender', 'Gender'], ['DateOfBirth', 'Date Of Birth'], ['PlaceOfBirth', 'Place Of Birth'], ['CnicExpiryDate', 'Cnic Expiry Date'], ['CnicIssuanceDate', 'Cnic Issuance Date'],
  ['EmiratesID', 'Emirates ID'], ['EmiratesIDIssuanceDate', 'Emirates ID Issuance Date'], ['EmiratesIDExpiryDate', 'Emirates ID Expiry Date'], ['Religion', 'Religion'], ['Address', 'Address'], ['State', 'State'],
  ['AccountNo', 'Account No'], ['AccountTitle', 'Account Title'], ['Bank', 'Bank'], ['BranchCode', 'Branch Code'], ['Vendor', 'Vendor'], ['ZipCode', 'ZipCode'],
  ['EmergencyContactPerson', 'Emergency Contact Person'], ['RelationShip', 'RelationShip'], ['RelativeMobileNo', 'Relative Mobile No'], ['FamilyCode', 'Family Code'],
  ['EobiRegistrationNo', 'EOBI Registration No.'], ['EobiEntryDate', 'EOBI Entry Date'], ['SocialSecurityNo', 'Social Security No.'],
  ['PassportNo', 'Passport No.'], ['PassportIssuanceDate', 'Passport Issuance Date'], ['PassportExpiryDate', 'Passport Expiry Date'],
  ['VisaNo', 'Visa no.'], ['VisaIssuanceDate', 'Visa Issuance Date'], ['VisaExpiryDate', 'Visa Expiry Date'],
  ['InsuranceTitle', 'Insurance Title'], ['HealthInsurancePolicyNumber', 'Health Insurance Policy Number'], ['HealthInsurancePolicyIssuanceDate', 'Health Insurance Policy Issuance Date'], ['HealthInsurancePolicyExpiryDate', 'Health Insurance Policy Expiry Date'],
  ['EmployeeStatus', 'Employee Status'], ['EmployeeGroup', 'Employee Group'], ['CostCenter', 'Cost Center'], ['Region', 'Region'], ['GLClass', 'G.L Class'],
  ['JoiningDate', 'Joining Date'], ['ConfirmationDate', 'Confirmation Date'], ['ExpectedConfirmationDays', 'Expected Confirmation Days'], ['ContractStartDate', 'Contract Start Date'], ['ContractEndDate', 'Contract End Date'],
  ['ResignDate', 'Resign Date'], ['LeavingDate', 'Leaving Date'], ['LeavingReason', 'Leaving Reason'], ['Nationality', 'Nationality'], ['CnicNo', 'CNIC Number'],
  ['EmployeeReportsTo', 'Employee Reports To'], ['Designation', 'Designation'], ['Division', 'Division'], ['Grade', 'Grade'], ['PersonalLicenseNumber', 'Personal License Number'], ['NTNNo', 'NTN Number'],
]

type UploadSummary = Record<string, number | string[]>

export function UploadDialog({ onClose }: { onClose: () => void }) {
  const app = useApp()
  const [kind, setKind] = useState<(typeof UPLOADS)[number]['id']>('employee')
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [summary, setSummary] = useState<UploadSummary | null>(null)
  const [error, setError] = useState('')
  const [fields, setFields] = useState<string[]>([])
  const current = UPLOADS.find((item) => item.id === kind)!
  const pick = (next: (typeof UPLOADS)[number]['id']) => { setKind(next); setFile(null); setSummary(null); setError('') }
  const run = async () => {
    if (!file) return setError('Choose an .xlsx file first.')
    if (!/\.(xlsx|csv)$/i.test(file.name) || (kind === 'employee' && !/\.xlsx$/i.test(file.name))) return setError(kind === 'employee' ? 'The employee file must be an .xlsx workbook.' : 'Choose an .xlsx or .csv file.')
    setBusy(true)
    setError('')
    try {
      setSummary(await uploadFile<UploadSummary>(current.path, file))
      await app.reloadEmployees()
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not upload the file.')
    } finally {
      setBusy(false)
    }
  }
  const sample = () => (kind === 'employee'
    ? downloadFile('/employees/export?blank=true', 'EmployeeTemplate.xlsx')
    : kind === 'specific' && fields.length
      ? downloadFile(`/uploads/templates/${current.template}?fields=${encodeURIComponent(SPECIFIC_FIELDS.filter(([, label]) => fields.includes(label)).map(([column]) => column).join(','))}`, `${uploadInfo(current.template).file}.xlsx`)
      : downloadTemplate(current.template, uploadInfo(current.template).file)
  ).catch((failure) => app.notify(failure instanceof ApiError ? failure.message : 'Could not download the template.', 'bad'))
  const problems = Array.isArray(summary?.problems) ? summary.problems : []
  return (
    <Modal title="Upload Excel Files" wide onClose={onClose} locked={busy}>
      <div className="seg" role="tablist">
        {UPLOADS.map((item) => <button key={item.id} type="button" role="tab" aria-selected={kind === item.id} className={kind === item.id ? 'active' : ''} onClick={() => pick(item.id)}>{item.label}</button>)}
      </div>
      {kind === 'specific' ? <div className="field"><span>Employee Fields</span><MultiSelect label="Employee Fields" value={fields} options={SPECIFIC_FIELDS.map(([, label]) => label)} onChange={setFields} /></div> : null}
      {kind === 'specific' ? <button type="button" className="link-btn" onClick={() => void sample()}>Download Sample Template</button> : null}
      <label className="field"><span>Choose File</span>
        <input className="input" type="file" accept={kind === 'employee' ? '.xlsx' : UPLOAD_ACCEPT} key={kind} onChange={(event) => { setFile(event.target.files?.[0] ?? null); setSummary(null) }} />
      </label>
      {kind === 'specific' ? null : <button type="button" className="link-btn" onClick={() => void sample()}>{kind === 'employee' ? 'Download Employee Template' : kind === 'dependants' ? 'Download Dependant Template' : 'Download Sample Template'}</button>}
      <p className="muted">{current.note}</p>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      {summary ? <ul className="kv">{Object.entries(summary).filter(([, value]) => typeof value === 'number').map(([label, value]) => <li key={label}><b>{label}:</b> {value}</li>)}</ul> : null}
      {problems.length ? <ul className="upload-report" role="status">{problems.map((line) => <li key={line}>{line}</li>)}</ul> : null}
      <div className="filter-actions"><Button onClick={() => void run()} disabled={busy}>{busy ? 'Saving…' : 'Save'}</Button></div>
    </Modal>
  )
}

export function CredentialsDialog({ preselected, onClose }: { preselected: string[]; onClose: () => void }) {
  const app = useApp()
  const [filters, setFilters] = useState({ station: '--ALL--', department: '--ALL--', group: '--ALL--' })
  const [chosen, setChosen] = useState<Record<string, boolean>>(Object.fromEntries(preselected.map((id) => [id, true])))
  const [busy, setBusy] = useState(false)
  const active = useMemo(() => app.employees.filter((e) => e.accountStatus === 'Active'), [app.employees])
  const distinct = (pick: (e: Employee) => string) => ['--ALL--', ...[...new Set(active.map(pick))].filter((v) => v && v !== '--').sort()]
  const pool = active.filter((e) => (filters.station === '--ALL--' || e.station === filters.station) && (filters.department === '--ALL--' || e.department === filters.department) && (filters.group === '--ALL--' || e.group === filters.group))
  const ids = pool.filter((e) => chosen[e.id]).map((e) => Number(e.id))
  const email = async () => {
    if (!ids.length) return app.notify('Select at least one employee.', 'warn')
    setBusy(true)
    try {
      const result = await api<{ sent: number; skipped: number }>('/employees/password-links/email', { method: 'POST', body: { employee_ids: ids, origin: window.location.origin } })
      app.notify(`${result.sent} email(s) sent${result.skipped ? `; ${result.skipped} skipped (no usable email or not an employee login)` : ''}.`)
      onClose()
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not send the emails.', 'bad')
    } finally {
      setBusy(false)
    }
  }
  const send = async () => {
    if (!ids.length) return app.notify('Select at least one employee.', 'warn')
    setBusy(true)
    try {
      const links = await api<PasswordLink[]>('/employees/password-links', { method: 'POST', body: { employee_ids: ids } })
      app.download('login-setup-links.csv', [['Code', 'Name', 'Email', 'Setup link', 'Valid for (hours)'], ...links.map((l) => [l.code, l.name, l.email, linkFor(l.token), String(l.expires_in_hours)])])
      app.notify(`${links.length} link(s) created${links.length < ids.length ? `; ${ids.length - links.length} skipped (no usable email)` : ''}. Share them with each employee.`)
      onClose()
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not create the links.', 'bad')
    } finally {
      setBusy(false)
    }
  }
  const select = (key: 'station' | 'department' | 'group', label: string, options: string[]) => (
    <label className="field"><span>{label}</span><select className="input" value={filters[key]} onChange={(event) => setFilters({ ...filters, [key]: event.target.value })}>{options.map((o) => <option key={o}>{o}</option>)}</select></label>
  )
  return (
    <Modal title="Which Employees would you like to send login credentials?" wide onClose={onClose}>
      <div className="form-grid">
        {select('station', 'Station', distinct((e) => e.station))}
        {select('department', 'Department', distinct((e) => e.department))}
        {select('group', 'Employee Group', distinct((e) => e.group))}
      </div>
      <label className="check-row"><input type="checkbox" checked={pool.length > 0 && pool.every((e) => chosen[e.id])} onChange={(event) => setChosen({ ...chosen, ...Object.fromEntries(pool.map((e) => [e.id, event.target.checked])) })} /> Select all ({pool.length})</label>
      <div className="pick-list" role="group" aria-label="Employees">
        {pool.slice(0, 300).map((e) => <label key={e.id}><input type="checkbox" checked={Boolean(chosen[e.id])} onChange={(event) => setChosen({ ...chosen, [e.id]: event.target.checked })} /> {e.name} <span className="muted">({e.code})</span></label>)}
        {pool.length > 300 ? <p className="muted">Showing the first 300. Narrow the filters to see the rest.</p> : null}
      </div>
      <p className="muted">Send on Email mails each person their one-time password setup link (needs the mail server set up in Organization Settings, Email Settings). Download Links gives you the same links as a file to hand out. Links are valid 72 hours and usable once.</p>
      <div className="filter-actions"><Button onClick={() => void email()} disabled={busy}>Send on Email</Button><Button variant="ghost" onClick={() => void send()} disabled={busy}>Download Links</Button></div>
    </Modal>
  )
}

export function GenerateLinkDialog({ employee, onClose }: { employee: Employee; onClose: () => void }) {
  const app = useApp()
  const [link, setLink] = useState('')
  const [busy, setBusy] = useState(false)
  const run = async () => {
    setBusy(true)
    try {
      const [made] = await api<PasswordLink[]>('/employees/password-links', { method: 'POST', body: { employee_ids: [Number(employee.id)] } })
      if (!made) throw new ApiError(422, 'This employee needs a unique email (User Name) before a link can be created.')
      setLink(linkFor(made.token))
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not generate the link.', 'bad')
      onClose()
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title="Generate Password Setup Link" onClose={onClose}>
      {link ? (
        <>
          <p>Send this link to {employee.name}. It can be used once and expires in 72 hours.</p>
          <input className="input" readOnly value={link} aria-label="Password setup link" onFocus={(event) => event.currentTarget.select()} />
          <div className="filter-actions"><Button onClick={() => { void navigator.clipboard?.writeText(link); app.notify('Link copied.') }}>Copy</Button><Button variant="ghost" onClick={onClose}>Close</Button></div>
        </>
      ) : (
        <>
          <p>Generating a new link will invalidate any previously generated password setup link. Do you want to continue?</p>
          <div className="filter-actions"><Button variant="ghost" onClick={onClose}>Cancel</Button><Button onClick={() => void run()} disabled={busy}>Generate Link</Button></div>
        </>
      )}
    </Modal>
  )
}

type Former = { id: number; code: string; name: string; cnic: string; mobile: string; designation: string; left: string; reason: string; problem: string }
type NewEmployee = { id: number; code: string }

/**
 * Re-Hire Employee: find a former employee by employee code, CNIC, phone number or name, check what the company's rules say about
 * coming back, then create their new employment. The person gets a new employee code and the old record (attendance, payslips,
 * leaving details) stays as it was, linked to the new one.
 */
export function RehireDialog({ onClose, onRehired }: { onClose: () => void; onRehired?: (employeeId: string) => void }) {
  const app = useApp()
  const [q, setQ] = useState('')
  const [found, setFound] = useState<Former[] | null>(null)
  const [chosen, setChosen] = useState<Former | null>(null)
  const [form, setForm] = useState<Record<string, string>>({ joining_date: todayIso(), employment_status: 'Probation' })
  const [next, setNext] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const lists = useConstants(['designation', 'employee-station', 'employee-group', 'employee-status', 'grade'])
  const people = useMemo(() => app.employees.filter((employee) => employee.accountStatus === 'Active').map((employee) => `${employee.name} (${employee.code})`), [app.employees])

  useEffect(() => {
    const handle = window.setTimeout(() => {
      api<Former[]>(`/employees/former?q=${encodeURIComponent(q.trim())}`).then(setFound).catch((failure) => { setFound([]); setError(failure instanceof ApiError ? failure.message : 'Could not search.') })
    }, 250)
    return () => window.clearTimeout(handle)
  }, [q])
  useEffect(() => {
    if (chosen) api<{ code: string }>('/employees/next-code').then((result) => setNext(result.code)).catch(() => setNext(''))
  }, [chosen])

  const choose = (person: Former) => {
    setError('')
    setForm({ joining_date: todayIso(), employment_status: 'Probation', designation: person.designation })
    setChosen(person)
  }
  const set = (key: string, value: string) => setForm((current) => ({ ...current, [key]: value }))
  const field = (key: string, label: string, options: string[]) => (
    <label className="field"><span>{label}</span>
      <select className="input" value={form[key] ?? ''} onChange={(event) => set(key, event.target.value)}>
        <option value="">Same as before</option>
        {[...new Set([form[key] ?? '', ...options])].filter(Boolean).map((item) => <option key={item}>{item}</option>)}
      </select>
    </label>
  )
  const rehire = async () => {
    if (!chosen) return
    setBusy(true)
    setError('')
    try {
      const changes = Object.fromEntries(Object.entries(form).filter(([, value]) => value.trim() !== '').map(([key, value]) => [key, value.trim()]))
      const created = await api<NewEmployee>(`/employees/${chosen.id}/rehire`, { method: 'POST', body: { changes } })
      await app.reloadEmployees()
      app.notify(`${chosen.name} is back as ${created.code}. The old record (${chosen.code}) is kept as history.`)
      onClose()
      onRehired?.(String(created.id))
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not rehire.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="Re-Hire Employee" wide onClose={onClose} locked={busy}>
      {chosen ? (
        <>
          <KeyValue rows={[['Name', chosen.name], ['Old Employee Code', chosen.code], ['New Employee Code', next || 'Generated when saved'], ['CNIC', chosen.cnic || '--'], ['Mobile', chosen.mobile || '--'],
            ['Last Working Date', chosen.left ? displayDate(chosen.left) : '--'], ['Separation Reason', chosen.reason || '--']]} />
          <div className="form-grid emp-grid">
            <label className="field"><span>Joining Date</span><input className="input" type="date" value={form.joining_date ?? ''} onChange={(event) => set('joining_date', event.target.value)} /></label>
            {field('employment_status', 'Employee Status', lists['employee-status'] ?? ['Probation', 'Permanent'])}
            {field('designation', 'Designation', lists.designation ?? [])}
            {field('station', 'Station', lists['employee-station'] ?? [])}
            {field('employee_group', 'Employee Group', lists['employee-group'] ?? [])}
            {field('grade', 'Grade', lists.grade ?? [])}
            {field('reports_to', 'Employee Reports To', people)}
          </div>
          <p className="muted">The rest of the details are copied from the old record. Edit them on the next screen if they changed.</p>
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <div className="filter-actions"><Button variant="ghost" onClick={() => { setChosen(null); setError('') }}>&laquo; Back to search</Button><Button onClick={() => void rehire()} disabled={busy}>{busy ? 'Saving…' : 'Re-Hire'}</Button></div>
        </>
      ) : (
        <>
          <label className="field"><span>Search former employees</span><input className="input" value={q} placeholder="Employee code, CNIC, phone number or name" onChange={(event) => setQ(event.target.value)} autoFocus /></label>
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <div className="pick-list">
            {(found ?? []).map((person) => (
              <div key={person.id} className="pick-row">
                <span>{person.name} <span className="muted">({person.code}){person.cnic ? ` · ${person.cnic}` : ''}{person.mobile ? ` · ${person.mobile}` : ''}</span>
                  {person.problem ? <span className="form-error"> Cannot be rehired: {person.problem}</span> : null}</span>
                <Button size="sm" disabled={Boolean(person.problem)} onClick={() => choose(person)}>Select</Button>
              </div>
            ))}
            {found && !found.length ? <p className="muted">No former employee matches.</p> : null}
          </div>
        </>
      )}
    </Modal>
  )
}


type ScheduleRow = { id: number; name: string; employees: number }
const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

/** After a profile is created: put the new employee on a shift (a schedule of the month) right away, as the original asks. */
export function AssignShiftDialog({ code, name, onClose }: { code: string; name: string; onClose: () => void }) {
  const app = useApp()
  const today = new Date()
  const [year, setYear] = useState(String(today.getFullYear()))
  const [month, setMonth] = useState(String(today.getMonth() + 1))
  const [schedules, setSchedules] = useState<ScheduleRow[]>([])
  const [schedule, setSchedule] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    api<ScheduleRow[]>(`/schedules?year=${year}&month=${month}`).then((rows) => { setSchedules(rows); setSchedule((current) => (rows.some((row) => row.name === current) ? current : '')) }).catch(() => setSchedules([]))
  }, [year, month])
  const save = async () => {
    if (!schedule) return app.notify('Choose a shift schedule.', 'warn')
    setBusy(true)
    try {
      const result = await api<{ saved: number; skipped: string[] }>('/schedules/upload', { method: 'POST', body: { year: Number(year), month: Number(month), rows: [{ EmployeeCode: code, ScheduleName: schedule }] } })
      if (result.saved) app.notify(`${name} is on ${schedule} for ${MONTH_NAMES[Number(month) - 1]} ${year}.`)
      else app.notify(result.skipped[0] ?? 'Could not add the employee to the shift.', 'bad')
      onClose()
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not add the employee to the shift.', 'bad')
    } finally {
      setBusy(false)
    }
  }
  const years = [today.getFullYear() - 1, today.getFullYear(), today.getFullYear() + 1].map(String)
  return (
    <Modal title="Add the employee to a shift?" onClose={onClose}>
      <p className="muted">{name} ({code}) was created. Choose the schedule (shift pattern) they work this month, or skip and set it later under Attendance &gt; Schedule.</p>
      <div className="form-grid">
        <label className="field"><span>Month</span><select className="input" value={month} onChange={(event) => setMonth(event.target.value)}>{MONTH_NAMES.map((label, at) => <option key={label} value={String(at + 1)}>{label}</option>)}</select></label>
        <label className="field"><span>Year</span><select className="input" value={year} onChange={(event) => setYear(event.target.value)}>{years.map((item) => <option key={item}>{item}</option>)}</select></label>
        <label className="field"><span>Shift Schedule</span>
          <select className="input" value={schedule} onChange={(event) => setSchedule(event.target.value)}>
            <option value="">Select One</option>
            {schedules.map((row) => <option key={row.id} value={row.name}>{row.name} ({row.employees} employees)</option>)}
          </select>
        </label>
      </div>
      {schedules.length ? null : <p className="muted">No schedule exists for this month yet. Create one under Attendance &gt; Schedule, or copy last month there.</p>}
      <div className="filter-actions"><Button onClick={() => void save()} disabled={busy || !schedule}>Add to Shift</Button><Button variant="ghost" onClick={onClose}>Skip for now</Button></div>
    </Modal>
  )
}
