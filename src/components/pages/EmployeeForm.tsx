import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { can } from '../../lib/access'
import { ApiError, api } from '../../lib/api'
import { experienceText, formatStamp, isoDate, monthLabel, monthToIso, todayIso, toIso } from '../../lib/dates'
import { recordNames, useConstants } from '../../lib/options'
import { PAYROLL_SETUPS_SCREEN } from '../../data/payrollCatalogs'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { Panel } from '../ui/Panel'
import { PasswordInput } from '../ui/PasswordInput'
import { Loading } from '../ui/Loading'

/** The employee as the API returns it (fields this form uses). */
export type EmployeeDetail = {
  id: number
  code: string
  punch: string
  name: string
  cnic: string
  emirates_id: string
  username: string
  account_status: string
  employment_status: string
  country: string
  province: string
  city: string
  area: string
  station: string
  department_id: number | null
  department_name: string | null
  sub_department: string
  employee_group: string
  designation: string
  division: string
  grade: string
  joining_date: string
  vendor: string
  role_name: string
  manual_attendance: boolean
  web_attendance: boolean
  reports_to: string
  birthday: string
  anniversary: string
  profile: Record<string, unknown> | null
}

type Values = Record<string, string>
type Row = Record<string, string>
type Salary = { payroll: string; type: string; currency: string; overtime: boolean; shortTime: boolean; payment: boolean; unlink: boolean; deduction: string; monthly: string; allowance: boolean; recurringDeduction: boolean }

const ALL_TABS = ['General Information', 'Additional Information', 'Company Information', 'Employee Documents', 'Employee Assets', 'Salary Information'] as const
const DOCUMENT_TYPES = ['Emirates/CNIC', 'Domicile', 'Matric Certificate', 'Matric Marksheet', 'Intermediate Certificate', 'Intermediate Marksheet', 'Degree', 'Certificate', 'Other', 'HR Letter']
const QUALIFICATIONS = ['Matric', 'Intermediate', 'Diploma', 'Bachelors', 'Masters', 'MPhil', 'PhD', 'Other']
const NATIONALITIES = ['Pakistani', 'Afghan', 'American', 'Bangladeshi', 'British', 'Chinese', 'Emirati', 'Indian', 'Saudi', 'Other']
const RELIGIONS = ['Islam', 'Christian', 'Hindu', 'Sikh', 'Buddhist', 'Other']

// Keys stored in the employee's own columns; everything else in `Values` goes to the profile.
const CORE_KEYS = new Set([
  'EmployeeCode', 'PunchCode', 'Email', 'EmployeeReportsTo', 'AllowAttendanceFromMobile', 'AllowAttendanceFromWeb', 'RoleTemplate',
  'DateOfBirth', 'CnicNo', 'EmiratesID', 'Country', 'Province', 'City', 'Area', 'Vendor', 'Station', 'Department', 'SubDepartment',
  'Designation', 'Division', 'Grade', 'EmployeeStatus', 'EmployeeGroup', 'JoiningDate', 'Status', 'LoginPassword', 'LoginPassword2',
])

const blankSalary: Salary = { payroll: '', type: 'Monthly Salary', currency: 'Pakistani rupee [ Rs ]', overtime: false, shortTime: false, payment: false, unlink: false, deduction: '', monthly: '', allowance: false, recurringDeduction: false }
const asRows = (value: unknown): Row[] => (Array.isArray(value) ? value.filter((item): item is Row => typeof item === 'object' && item !== null) : [])
const stampNow = () => formatStamp(new Date().toISOString())

function toValues(employee: EmployeeDetail): Values {
  const profile = employee.profile ?? {}
  const [first, ...rest] = employee.name.split(' ')
  const text = (key: string) => (typeof profile[key] === 'string' ? (profile[key] as string) : '')
  const base: Values = {}
  Object.keys(profile).filter((key) => !key.startsWith('_') && typeof profile[key] === 'string').forEach((key) => { base[key] = profile[key] as string })
  return {
    ...base,
    EmployeeCode: employee.code, PunchCode: employee.punch, FirstName: text('FirstName') || first || '', LastName: 'LastName' in profile ? text('LastName') : rest.join(' '),
    Email: employee.username, EmployeeReportsTo: employee.reports_to, RoleTemplate: employee.role_name,
    AllowAttendanceFromMobile: employee.manual_attendance ? 'Yes' : 'No', AllowAttendanceFromWeb: employee.web_attendance ? 'Yes' : 'No',
    AllowEmployeeLogin: text('AllowEmployeeLogin') || 'Yes',
    DateOfBirth: employee.birthday, CnicNo: employee.cnic, EmiratesID: employee.emirates_id, Country: employee.country, Province: employee.province,
    City: employee.city, Area: employee.area, Vendor: employee.vendor, Station: employee.station, Department: employee.department_name ?? '',
    SubDepartment: employee.sub_department, Designation: employee.designation, Division: employee.division, Grade: employee.grade,
    EmployeeStatus: employee.employment_status, EmployeeGroup: employee.employee_group, JoiningDate: employee.joining_date,
    Status: employee.account_status === 'Active' ? 'Active' : 'InActive',
  }
}

type Option = string | [value: string, label: string]
type Def = { key: string; label: string; options?: Option[]; area?: boolean; required?: boolean; readOnly?: boolean; placeholder?: string; password?: boolean; type?: 'date' | 'tel'; max?: string; min?: string; format?: 'cnic' | 'emirates' }

/** 00000-0000000-0: the dashes are put in while the number is typed. */
const formatCnic = (raw: string) => { const d = raw.replace(/\D/g, '').slice(0, 13); return [d.slice(0, 5), d.slice(5, 12), d.slice(12)].filter((part, at) => part || at === 0).join('-') }
const NAME_OK = /^[^\d_]+$/u
const CODE_OK = /^\d[\d-]*$/
const MOBILE_OK = /^[\d+\s()./-]{10,20}$/
/** 784-0000-0000000-0: the Emirates ID gets its dashes while typed. */
const formatEmirates = (raw: string) => { const d = raw.replace(/\D/g, '').slice(0, 15); return [d.slice(0, 3), d.slice(3, 7), d.slice(7, 14), d.slice(14)].filter((part, at) => part || at === 0).join('-') }
/** What each typed field may hold (checked when it is not empty). */
const FIELD_RULES: [key: string, label: string, test: RegExp, message: string][] = [
  ['RelativeMobileNo', 'Relative Mobile No', MOBILE_OK, 'can only have digits'],
  ['ZipCode', 'ZipCode', /^\d{3,10}$/, 'must be a number'],
  ['EmiratesID', 'Emirates ID', /^784-\d{4}-\d{7}-\d$/, 'must be 15 digits (784-0000-0000000-0)'],
  ['NTNNo', 'NTN Number', /^[\d-]{7,15}$/, 'must be digits (with dashes)'],
  ['AccountNo', 'Account #', /^[A-Za-z0-9]{5,34}$/, 'must be the account number or IBAN without spaces'],
  ['BranchCode', 'Branch Code', /^\d{2,10}$/, 'must be a number'],
  ['PassportNo', 'Passport No', /^[A-Za-z0-9]{5,15}$/, 'must be letters and digits only'],
  ['EobiRegistrationNo', 'EOBI Registration No', /^[A-Za-z0-9/-]{3,30}$/, 'must be letters and digits only'],
  ['SocialSecurityNo', 'Social Security No', /^[A-Za-z0-9/-]{3,30}$/, 'must be letters and digits only'],
  ['HealthInsurancePolicyNumber', 'Health Insurance Policy Number', /^[A-Za-z0-9/-]{3,30}$/, 'must be letters and digits only'],
  ['EmergencyContactPerson', 'Emergency Contact Person', /^[^\d_]+$/u, 'can only have letters'],
]
/** Letters, spaces, dots, apostrophes and hyphens: a person's name or a place. */
const onlyLetters = (text: string) => text.replace(/[^\p{L}\s.'’-]/gu, '')
const onlyDigits = (text: string) => text.replace(/\D/g, '')
const onlyCode = (text: string) => text.replace(/[^\d-]/g, '')
const onlyPhone = (text: string) => text.replace(/[^\d+\s()./-]/g, '')
const onlyAlnum = (text: string) => text.replace(/[^A-Za-z0-9/-]/g, '')
/** What is let through while a field is typed in: a name takes no digits, a code or number takes no letters. */
const KEY_FILTER: Record<string, (text: string) => string> = {
  FirstName: onlyLetters, LastName: onlyLetters, FatherName: onlyLetters, PlaceOfBirth: onlyLetters, AccountTitle: onlyLetters, EmergencyContactPerson: onlyLetters, RelationShip: onlyLetters,
  EmployeeCode: onlyCode, PreviousCode: onlyCode, PunchCode: onlyCode,
  MobileNo: onlyPhone, RelativeMobileNo: onlyPhone, ZipCode: onlyDigits, ExpectedConfirmationDays: onlyDigits, BranchCode: onlyDigits, NTNNo: onlyCode,
  AccountNo: onlyAlnum, PassportNo: onlyAlnum, VisaNo: onlyAlnum, EobiRegistrationNo: onlyAlnum, SocialSecurityNo: onlyAlnum, HealthInsurancePolicyNumber: onlyAlnum, FamilyCode: onlyAlnum,
}
/** The message for a finished value that is not acceptable ('' when it is fine or empty). */
const fieldProblem = (key: string, label: string, value: string): string => {
  const text = (value ?? '').trim()
  if (!text) return ''
  if (['FirstName', 'LastName', 'FatherName', 'PlaceOfBirth', 'AccountTitle', 'RelationShip'].includes(key)) return NAME_OK.test(text) ? '' : `${label} can only have letters.`
  if (['EmployeeCode', 'PreviousCode', 'PunchCode'].includes(key)) return CODE_OK.test(text) ? '' : `${label} must be a number (digits and dashes only).`
  if (key === 'MobileNo') return MOBILE_OK.test(text) ? '' : 'Mobile No can only have digits (10 to 15).'
  if (key === 'CnicNo') return text.replace(/\D/g, '').length === 13 ? '' : 'CNIC must have 13 digits (00000-0000000-0).'
  if (key === 'Email') return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(text) ? '' : 'Enter a valid email address.'
  if (key === 'ExpectedConfirmationDays') return /^\d{1,3}$/.test(text) ? '' : `${label} must be a number of days.`
  const rule = FIELD_RULES.find(([ruleKey]) => ruleKey === key)
  return rule && !rule[2].test(text) ? `${rule[1]} ${rule[3]}.` : ''
}
/** Date pairs that must be in order: [earlier, later, label of the later one]. */
const DATE_ORDER: [string, string, string][] = [
  ['CnicIssuanceDate', 'CnicExpiryDate', 'Cnic Expiry Date'], ['PassportIssuanceDate', 'PassportExpiryDate', 'Passport Expiry Date'],
  ['VisaIssuanceDate', 'VisaExpiryDate', 'Visa Expiry Date'], ['EmiratesIDIssuanceDate', 'EmiratesIDExpiryDate', 'Emirates ID Expiry Date'],
  ['ContractStartDate', 'ContractEndDate', 'Contract End Date'], ['JoiningDate', 'ConfirmationDate', 'Confirmation Date'],
  ['JoiningDate', 'ResignDate', 'Resign Date'], ['JoiningDate', 'LeavingDate', 'Leaving Date'], ['ResignDate', 'LeavingDate', 'Leaving Date'],
]
/** Labels of the fields that are checked, for the messages. */
const LABELS: Record<string, string> = {
  FirstName: 'First Name', LastName: 'Last Name', FatherName: 'Father Name', PlaceOfBirth: 'Place Of Birth', AccountTitle: 'Account Title', RelationShip: 'Relationship', EmployeeCode: 'Employee Code', PreviousCode: 'Previous Employee Code',
  PunchCode: 'Punch Code', MobileNo: 'Mobile No', CnicNo: 'Cnic No', Email: 'Email', ExpectedConfirmationDays: 'Expected Confirmation Days', CnicIssuanceDate: 'Cnic Issuance Date', PassportIssuanceDate: 'Passport Issuance Date',
  VisaIssuanceDate: 'Visa Issuance Date', EmiratesIDIssuanceDate: 'Emirates ID Issuance Date', ContractStartDate: 'Contract Start Date', JoiningDate: 'Joining Date', ResignDate: 'Resign Date',
}
/** The latest date of birth of somebody who is 18 today. */
const adultBirthday = () => { const d = new Date(); d.setFullYear(d.getFullYear() - 18); return isoDate(d) }

export type EmployeeRequestMode = {
  kind: 'profile' | 'info'
  /** Receives the employee body instead of saving it; the request is approved later. */
  onSubmit: (body: Record<string, unknown>, info: RequestInfo) => Promise<void>
  /** Info requests: the Employee drop down, shown first in the form. */
  picker?: ReactNode
  /** No employee chosen yet: the form is shown greyed out. */
  blank?: boolean
}

const TAB_ICONS: Record<string, string> = {
  'General Information': 'user', 'Additional Information': 'info', 'Company Information': 'building', 'Employee Documents': 'file', 'Employee Assets': 'briefcase', 'Salary Information': 'money',
}

export type RequestInfo = {
  department: string
  /** Core fields that differ from the stored employee (info requests). */
  changes: Record<string, unknown>
  /** Profile keys that differ from the stored profile (only when the viewer may read it). */
  profile: Record<string, unknown>
  /** Human readable "old -> new" per changed field. */
  summary: Record<string, string>
}

export function EmployeeForm({ id, onClose, request, onCreated }: { id: string | null; onClose: () => void; request?: EmployeeRequestMode; onCreated?: (employee: EmployeeDetail) => void }) {
  const app = useApp()
  const TABS = request ? ALL_TABS.slice(0, 4) : ALL_TABS
  const editing = id !== null
  const mayManageLogins = can(app.account, 'write:user')  // User Name and password are the login: only somebody who manages logins may change them
  const [tab, setTab] = useState<(typeof ALL_TABS)[number]>(ALL_TABS[0])
  const [values, setValues] = useState<Values>({ AllowAttendanceFromMobile: 'No', AllowAttendanceFromWeb: 'No', AllowEmployeeLogin: 'Yes', RoleTemplate: 'User', Status: 'Active', EmployeeStatus: 'Probation', Country: 'Pakistan', ExpectedConfirmationDays: '90' })
  const [education, setEducation] = useState<Row[]>([])
  const [work, setWork] = useState<Row[]>([])
  const [documents, setDocuments] = useState<Row[]>([])
  const [assets, setAssets] = useState<Row[]>([])
  const [salary, setSalary] = useState<Salary>(blankSalary)
  const [photo, setPhoto] = useState('')
  const [original, setOriginal] = useState<EmployeeDetail | null>(null)
  const [departments, setDepartments] = useState<{ id: number; name: string }[]>([])
  const [setups, setSetups] = useState<string[]>([])
  const [mandatory, setMandatory] = useState<Set<string>>(new Set())
  const [loading, setLoading] = useState(editing)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const photoInput = useRef<HTMLInputElement>(null)
  const baseline = useRef<{ values: Values; education: Row[]; work: Row[]; documents: Row[] } | null>(null)
  const lists = useConstants(['country', 'province', 'city', 'area', 'employee-station', 'sub-department', 'designation', 'division', 'grade', 'employee-status', 'employee-group', 'processing-entity', 'region', 'cost-center', 'gl-class', 'vendor', 'employee-bank', 'nationality', 'job-field', 'institute', 'field-of-study'])

  useEffect(() => {
    api<{ id: number; name: string }[]>('/departments').then(setDepartments).catch(() => undefined)
    recordNames(PAYROLL_SETUPS_SCREEN).then(setSetups).catch(() => setSetups([]))  // the payroll setups of Payroll Settings, one per company
    // Employee > Employee Setting > Employee Field Mandatory Settings: every switched-on field becomes required.
    api<Record<string, string>>('/settings/EmployeeFieldMandatory')
      .then((saved) => setMandatory(new Set(Object.entries(saved).filter(([key, value]) => value === 'Yes' && !key.startsWith('mod|')).map(([key]) => key.split('|')[1]))))
      .catch(() => undefined)
  }, [])

  // A new employee is offered the next free code (the server generates one anyway when it is left empty).
  useEffect(() => {
    if (editing || request) return
    api<{ code: string }>('/employees/next-code').then((found) => setValues((current) => (current.EmployeeCode ? current : { ...current, EmployeeCode: found.code }))).catch(() => undefined)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (id === null) return
    let cancelled = false
    api<EmployeeDetail>(`/employees/${id}`)
      .then((employee) => {
        if (cancelled) return
        const profile = employee.profile ?? {}
        setOriginal(employee)
        baseline.current = { values: toValues(employee), education: asRows(profile._education), work: asRows(profile._work_history), documents: asRows(profile._documents) }
        setValues(toValues(employee))
        setEducation(asRows(profile._education))
        setWork(asRows(profile._work_history))
        setDocuments(asRows(profile._documents))
        setAssets(asRows(profile._assets))
        const savedSalary = { ...blankSalary, ...(typeof profile._salary === 'object' && profile._salary ? profile._salary as Partial<Salary> : {}) }
        setSalary({ ...savedSalary, currency: savedSalary.currency.includes('Pkr') ? blankSalary.currency : savedSalary.currency })
        setPhoto(typeof profile._photo === 'string' ? profile._photo : '')
      })
      .catch((failure) => { if (!cancelled) setError(failure instanceof ApiError ? failure.message : 'Could not load the employee.') })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [id])

  const set = (key: string, value: string) => setValues((current) => ({ ...current, [key]: KEY_FILTER[key] ? KEY_FILTER[key](value) : value }))
  const pick = (id_: string, current: string) => { const base = lists[id_] ?? []; return current && !base.includes(current) ? [current, ...base] : base }
  const people = useMemo(() => app.employees.filter((employee) => employee.accountStatus === 'Active').map((employee) => `${employee.name} (${employee.code})`), [app.employees])
  const roles = useMemo(() => [...new Set(['User', 'Manager', 'Admin', ...app.employees.map((employee) => employee.role)])].filter((role) => role && role !== '--'), [app.employees])

  const options_free = (def: Def) => !def.options && !def.area && def.type !== 'date' && !def.password
  const input = (def: Def) => {
    const value = values[def.key] ?? ''
    const problem = options_free(def) ? fieldProblem(def.key, def.label, value) : ''
    const options = def.options?.map((option) => (typeof option === 'string' ? [option, option] as const : option))
    return (
      <label className={`field${problem ? ' has-problem' : ''}`} key={def.key}>
        <span>{def.label}{def.required || mandatory.has(def.label) ? <b className="req"> *</b> : null}</span>
        {options ? (
          <select className="input" value={value} disabled={def.readOnly} onChange={(event) => set(def.key, event.target.value)}>
            <option value="">Select One</option>
            {options.map(([optionValue, label]) => <option key={optionValue} value={optionValue}>{label}</option>)}
          </select>
        ) : def.area ? (
          <textarea className="input" rows={3} value={value} placeholder={def.placeholder} onChange={(event) => set(def.key, event.target.value)} />
        ) : def.type === 'date' ? (
          <input className="input" type="date" value={toIso(value)} max={def.max} min={def.min} readOnly={def.readOnly} onChange={(event) => set(def.key, event.target.value)} />
        ) : def.password ? (
          <PasswordInput value={value} autoComplete="new-password" placeholder={def.placeholder} onChange={(event) => set(def.key, event.target.value)} />
        ) : (
          <input className="input" type={def.type === 'tel' ? 'tel' : 'text'} inputMode={def.format ? 'numeric' : undefined} maxLength={def.format === 'cnic' ? 15 : def.format === 'emirates' ? 18 : undefined} autoComplete={def.password ? 'new-password' : undefined} value={value} readOnly={def.readOnly} placeholder={def.placeholder} onChange={(event) => set(def.key, def.format === 'cnic' ? formatCnic(event.target.value) : def.format === 'emirates' ? formatEmirates(event.target.value) : event.target.value)} />
        )}
        {problem ? <small className="field-problem" role="alert">{problem}</small> : null}
      </label>
    )
  }
  const grid = (defs: Def[]) => <div className="form-grid emp-grid">{defs.map(input)}</div>
  const section = (title: string, body: ReactNode) => <><div className="log-section"><span>{title}</span></div><div className="emp-section">{body}</div></>
  const yesNo: Option[] = ['Yes', 'No']
  const date = (key: string, label: string, required = false): Def => ({ key, label, required, type: 'date', ...(key === 'DateOfBirth' ? { max: adultBirthday() } : {}), ...(DATE_ORDER.find(([, later]) => later === key) && toIso(values[DATE_ORDER.find(([, later]) => later === key)![0]] ?? '') ? { min: toIso(values[DATE_ORDER.find(([, later]) => later === key)![0]]) } : {}) })

  const chosenPhoto = (file: File | undefined) => {
    if (!file) return
    if (!file.type.startsWith('image/')) return setError('Choose an image file.')
    const reader = new FileReader()
    reader.onload = () => {
      const image = new Image()
      image.onload = () => {
        const size = 240
        const scale = Math.min(1, size / Math.max(image.width, image.height))
        const canvas = document.createElement('canvas')
        canvas.width = Math.round(image.width * scale)
        canvas.height = Math.round(image.height * scale)
        canvas.getContext('2d')?.drawImage(image, 0, 0, canvas.width, canvas.height)
        setPhoto(canvas.toDataURL('image/jpeg', 0.8))
      }
      image.src = String(reader.result)
    }
    reader.readAsDataURL(file)
  }

  const general = (
    <div className="emp-photo-layout">
      <div>
        {request?.picker ? <div className="emp-picker">{request.picker}</div> : null}
        <fieldset className="emp-fieldset" disabled={Boolean(request?.blank)}>
        {grid([
          { key: 'Prefix', label: 'Prefix', options: ['None', 'Mr.', 'Mrs.', 'Ms.', 'Dr.'] },
          { key: 'EmployeeCode', label: 'Employee Code', placeholder: editing ? 'Digits and dashes only' : 'Auto generated' },
          ...(editing || request ? [] : [{ key: 'PreviousCode', label: 'Previous Employee Code', placeholder: 'If the person worked here before' }]),
          { key: 'PunchCode', label: 'Punch Code', required: editing, placeholder: editing ? undefined : 'Same as the employee code' },
          { key: 'FirstName', label: 'First Name', required: true },
          { key: 'LastName', label: 'Last Name' },
          { key: 'FatherName', label: 'Father Name' },
          { key: 'MobileNo', label: 'Mobile No', required: !editing, type: 'tel', placeholder: '0300-1234567' },
          { key: 'Email', label: 'Email' },
          { key: 'EmployeeReportsTo', label: 'Employee Reports To', options: values.EmployeeReportsTo && !people.includes(values.EmployeeReportsTo) ? [values.EmployeeReportsTo, ...people] : people },
          { key: 'AllowAttendanceFromMobile', label: 'Allow Attendance From Mobile', options: yesNo },
          { key: 'AllowAttendanceFromWeb', label: 'Allow Attendance From Web', options: yesNo },
          { key: 'RoleTemplate', label: 'Roles Template', options: roles, readOnly: editing },
        ])}
        {request ? null : <label className="check-row"><input type="checkbox" checked={values.AllowEmployeeLogin !== 'No'} onChange={(event) => set('AllowEmployeeLogin', event.target.checked ? 'Yes' : 'No')} /> Allow Employee Login</label>}
        <div className="form-grid emp-grid">{input({ key: 'Email', label: 'User Name', placeholder: 'The email the person signs in with' })}</div>
        {!request && editing && mayManageLogins ? grid([
          { key: 'LoginPassword', label: 'New Password (leave empty to keep the current one)', password: true, placeholder: 'At least 8 characters, with a letter and a number' },
          { key: 'LoginPassword2', label: 'Confirm New Password', password: true },
        ]) : null}
        {!editing && !request && values.AllowEmployeeLogin !== 'No' ? grid([
          { key: 'LoginPassword', label: 'Set Password for Login', password: true, placeholder: 'At least 8 characters, with a letter and a number' },
          { key: 'LoginPassword2', label: 'Confirm Password', password: true },
        ]) : null}
        </fieldset>
      </div>
      <div className="emp-photo">
        <div className="emp-avatar">{photo ? <img src={photo} alt="Employee" /> : <span aria-hidden="true">&#128100;</span>}</div>
        <input ref={photoInput} type="file" accept="image/*" hidden onChange={(event) => { chosenPhoto(event.target.files?.[0]); event.currentTarget.value = '' }} />
        <div className="emp-photo-actions">
          <Button variant="ghost" size="sm" onClick={() => photoInput.current?.click()}>Upload Photo</Button>
          <Button variant="ghost" size="sm" onClick={() => setPhoto('')}>Clear Photo</Button>
        </div>
      </div>
    </div>
  )

  const rowEditor = (rows: Row[], setRows: (rows: Row[]) => void, blank: Row, title: string, render: (row: Row, update: (key: string, value: string) => void, patch: (changes: Row) => void) => ReactNode) => (
    <>
      {rows.map((row, index) => (
        <div className="emp-repeat" key={index}>
          {render(row, (key, value) => setRows(rows.map((item, at) => (at === index ? { ...item, [key]: value } : item))), (changes) => setRows(rows.map((item, at) => (at === index ? { ...item, ...changes } : item))))}
          <button type="button" className="link-btn" onClick={() => setRows(rows.filter((_, at) => at !== index))}>Delete</button>
        </div>
      ))}
      <button type="button" className="link-btn" onClick={() => setRows([...rows, { ...blank }])}>+ Add {title}</button>
    </>
  )
  type Cell = { required?: boolean; area?: boolean; month?: boolean; disabled?: boolean }
  const cellInput = (row: Row, update: (key: string, value: string) => void, key: string, label: string, options?: string[], placeholder?: string, extra: Cell = {}) => (
    <label className="field" key={key}>
      <span>{label}{extra.required ? <b className="req"> *</b> : null}</span>
      {options ? (
        <select className="input" value={row[key] ?? ''} onChange={(event) => update(key, event.target.value)}><option value="">Select One</option>{options.map((option) => <option key={option} value={option}>{option}</option>)}</select>
      ) : extra.area ? <textarea className="input" rows={4} value={row[key] ?? ''} placeholder={placeholder} onChange={(event) => update(key, event.target.value)} />
        : extra.month ? <input className="input" type="month" value={monthToIso(row[key])} disabled={extra.disabled} onChange={(event) => update(key, monthLabel(event.target.value))} />
        : <input className="input" value={row[key] ?? ''} placeholder={placeholder} onChange={(event) => update(key, event.target.value)} />}
    </label>
  )
  /** A drop-down whose last choice is Other: the name is typed in a second field that follows it. The row keeps the final name under `key` and "Other" under `selKey`. */
  const choiceInput = (row: Row, patch: (changes: Row) => void, key: string, selKey: string, label: string, otherLabel: string, base: string[], required = true) => {
    const names = [...new Set([...base.filter((name) => name !== 'Other'), 'Other'])]
    const other = row[selKey] === 'Other' || Boolean(row[key] && !names.includes(row[key]))
    return [
      <label className="field" key={key}>
        <span>{label}{required ? <b className="req"> *</b> : null}</span>
        <select className="input" value={other ? 'Other' : row[key] ?? ''} onChange={(event) => (event.target.value === 'Other' ? patch({ [selKey]: 'Other', [key]: other ? row[key] ?? '' : '' }) : patch({ [selKey]: '', [key]: event.target.value }))}>
          <option value="">Select One</option>{names.map((name) => <option key={name} value={name}>{name}</option>)}
        </select>
      </label>,
      other ? <label className="field" key={`${key}-other`}><span>{otherLabel}{required ? <b className="req"> *</b> : null}</span><input className="input" value={row[key] ?? ''} onChange={(event) => patch({ [key]: event.target.value })} /></label> : null,
    ]
  }

  const additional = (
    <>
      {grid([
        { key: 'MaritalStatus', label: 'Marital Status', options: ['Married', 'UnMarried', 'Divorced', 'Widowed'] },
        { key: 'Gender', label: 'Gender', options: ['Male', 'Female', 'Other'], required: !editing },
        date('DateOfBirth', 'Date Of Birth'),
        { key: 'PlaceOfBirth', label: 'Place Of Birth' },
        { key: 'Nationality', label: 'Nationality', options: [...new Set([...pick('nationality', values.Nationality ?? ''), ...NATIONALITIES])] },
        { key: 'Religion', label: 'Religion', options: values.Religion && !RELIGIONS.includes(values.Religion) ? [values.Religion, ...RELIGIONS] : RELIGIONS },
        { key: 'FamilyCode', label: 'Family Code' },
      ])}
      {section('Payroll Information', grid([
        { key: 'ProcessingEntity', label: 'Processing Entity', options: pick('processing-entity', values.ProcessingEntity ?? '') },
      ]))}
      {section('Bank Information', grid([
        { key: 'AccountNo', label: 'Account #' }, { key: 'AccountTitle', label: 'Account Title' },
        { key: 'Bank', label: 'Bank', options: pick('employee-bank', values.Bank ?? '') }, { key: 'BranchCode', label: 'Branch Code' },
      ]))}
      {section('Contact Information', grid([
        { key: 'Address', label: 'Address', area: true }, { key: 'State', label: 'State', options: pick('province', values.State ?? '') }, { key: 'ZipCode', label: 'ZipCode' },
      ]))}
      {section('Emergency Contact Information', grid([
        { key: 'EmergencyContactPerson', label: 'Emergency Contact Person' }, { key: 'RelationShip', label: 'Relationship' }, { key: 'RelativeMobileNo', label: 'Phone/MobileNo.' },
      ]))}
      {section('Government Registration', grid([
        { key: 'CnicNo', label: 'Cnic No', required: !editing, format: 'cnic', placeholder: '00000-0000000-0' }, date('CnicIssuanceDate', 'Cnic Issuance Date'), date('CnicExpiryDate', 'Cnic Expiry Date'),
        { key: 'EobiRegistrationNo', label: 'EOBI Registration No' }, date('EobiEntryDate', 'EOBI Entry Date'), { key: 'SocialSecurityNo', label: 'Social Security No' },
        { key: 'PassportNo', label: 'Passport No' }, date('PassportIssuanceDate', 'Passport Issuance Date'), date('PassportExpiryDate', 'Passport Expiry Date'),
        { key: 'VisaNo', label: 'Visa No' }, date('VisaIssuanceDate', 'Visa Issuance Date'), date('VisaExpiryDate', 'Visa Expiry Date'),
        { key: 'EmiratesID', label: 'Emirates ID', format: 'emirates', placeholder: '784-0000-0000000-0' }, date('EmiratesIDIssuanceDate', 'Emirates ID Issuance Date'), date('EmiratesIDExpiryDate', 'Emirates ID Expiry Date'),
        { key: 'NTNNo', label: 'NTN Number' },
      ]))}
      {section('Health Insurance', grid([
        { key: 'InsuranceTitle', label: 'Insurance Title', options: ['Health', 'Life', 'Other'] }, { key: 'HealthInsurancePolicyNumber', label: 'Health Insurance Policy Number' },
        date('HealthInsurancePolicyIssuanceDate', 'Health Insurance Policy Issuance Date'), date('HealthInsurancePolicyExpiryDate', 'Health Insurance Policy Expiry Date'),
      ]))}
      {section('Academic Information', rowEditor(education, setEducation, {}, 'Education', (row, update, patch) => (
        <div className="form-grid emp-grid emp-rows">
          {cellInput(row, update, 'qualification', 'Qualification Type', QUALIFICATIONS, undefined, { required: true })}
          {choiceInput(row, patch, 'institute', 'instituteSel', 'Institute/University', 'Other Institute Name', lists.institute ?? [])}
          {choiceInput(row, patch, 'field', 'fieldSel', 'Field Of Study', 'Other Field Of Study', lists['field-of-study'] ?? [])}
          {cellInput(row, update, 'grade', 'Grade/CGPA')}
          {cellInput(row, update, 'from', 'Date from', undefined, undefined, { month: true })}
          {cellInput(row, update, 'to', 'Date To', undefined, undefined, { month: true })}
          {cellInput(row, update, 'majors', 'Majors')}
          {cellInput(row, update, 'description', 'Description', undefined, undefined, { area: true })}
        </div>
      )))}
      {section('Work History', rowEditor(work, setWork, { current: 'No' }, 'Position', (row, update, patch) => {
        const worked = (changes: Row) => { const next = { ...row, ...changes }; patch({ ...changes, experience: experienceText(next.start, next.end, next.current === 'Yes') }) }
        return (
          <div className="form-grid emp-grid emp-rows">
            {cellInput(row, update, 'organization', 'Organization', undefined, undefined, { required: true })}
            {choiceInput(row, patch, 'designation', 'designationSel', 'Designation', 'Other Designation', lists.designation ?? [])}
            {choiceInput(row, patch, 'jobField', 'jobFieldSel', 'Job Field', 'Other Job Field', lists['job-field'] ?? [])}
            <label className="field"><span>Currently Working<b className="req"> *</b></span>
              <select className="input" value={row.current ?? 'No'} onChange={(event) => worked(event.target.value === 'Yes' ? { current: 'Yes', end: '' } : { current: 'No' })}>{yesNo.map((option) => <option key={String(option)}>{String(option)}</option>)}</select>
            </label>
            <label className="field"><span>Start Date</span><input className="input" type="month" value={monthToIso(row.start)} onChange={(event) => worked({ start: monthLabel(event.target.value) })} /></label>
            <label className="field"><span>End Date</span>
              <input className="input" type="month" value={monthToIso(row.end)} min={monthToIso(row.start) || undefined} disabled={row.current === 'Yes'} onChange={(event) => worked({ end: monthLabel(event.target.value) })} />
              {experienceText(row.start, row.end, row.current === 'Yes') ? <small className="muted">Total Experience : {experienceText(row.start, row.end, row.current === 'Yes')}</small> : null}
            </label>
            {cellInput(row, update, 'salary', 'Salary')}
            {cellInput(row, update, 'reason', 'Reason For Leaving')}
            {cellInput(row, update, 'description', 'Description', undefined, undefined, { area: true })}
          </div>
        )
      }))}
      {section('Note', grid([{ key: 'Note', label: 'Note', area: true }]))}
    </>
  )

  const company = (
    <>
      {grid([
        { key: 'Country', label: 'Country', options: pick('country', values.Country ?? ''), required: !editing },
        { key: 'Province', label: 'Province', options: pick('province', values.Province ?? ''), required: !editing },
        { key: 'City', label: 'City', options: pick('city', values.City ?? ''), required: !editing },
        { key: 'Area', label: 'Area', options: pick('area', values.Area ?? '') },
        { key: 'Station', label: 'Station', options: [...new Set([...pick('employee-station', values.Station ?? ''), ...app.employees.map((employee) => employee.station).filter((station) => station && station !== '--')])].sort(), required: !editing },
        { key: 'Department', label: 'Department', options: (values.Department && !departments.some((item) => item.name === values.Department) ? [values.Department] : []).concat(departments.map((item) => item.name)), required: !editing },
        { key: 'SubDepartment', label: 'Sub Department', options: pick('sub-department', values.SubDepartment ?? '') },
        { key: 'Designation', label: 'Designation', options: pick('designation', values.Designation ?? ''), required: !editing },
        { key: 'Division', label: 'Division', options: pick('division', values.Division ?? '') },
        { key: 'Grade', label: 'Grade', options: pick('grade', values.Grade ?? '') },
        { key: 'EmployeeStatus', label: 'Employee Status', options: pick('employee-status', values.EmployeeStatus ?? ''), required: !editing },
        { key: 'EmployeeGroup', label: 'Employee Group', options: pick('employee-group', values.EmployeeGroup ?? ''), required: !editing },
        { key: 'Region', label: 'Region', options: pick('region', values.Region ?? '') },
        { key: 'CostCenter', label: 'Cost Center', options: pick('cost-center', values.CostCenter ?? '') },
        { key: 'GLClass', label: 'G.L Class', options: pick('gl-class', values.GLClass ?? '') },
        { key: 'Vendor', label: 'Vendor', options: pick('vendor', values.Vendor ?? '') },
        { key: 'Status', label: 'Status', options: [['Active', 'Active'], ['InActive', 'InActive']] },
      ])}
      {section('Appointment Information', grid([date('JoiningDate', 'Joining Date'), date('ConfirmationDate', 'Confirmation Date'), { key: 'ExpectedConfirmationDays', label: 'Expected Confirmation Days', options: [...new Set([values.ExpectedConfirmationDays ?? '', '30', '45', '60', '90', '120', '180'])].filter(Boolean).sort((a, b) => Number(a) - Number(b)) }, date('ContractStartDate', 'Contract Start Date'), date('ContractEndDate', 'Contract End Date')]))}
      {section('Leaving Information', grid([date('ResignDate', 'Resign Date'), date('LeavingDate', 'Leaving Date'), { key: 'LeavingReason', label: 'Leaving Reason' }]))}
    </>
  )

  const documentsTab = (
    <>
      <div className="table-wrap">
        <table className="wide">
          <thead><tr><th>S#</th><th>Title</th><th>Document Type</th><th>Choose File</th><th>Document Path</th><th>Uploaded By</th><th>Uploaded On</th><th>Attachment</th><th>Delete</th></tr></thead>
          <tbody>
            {documents.map((row, index) => (
              <tr key={index}>
                <td>{index + 1}</td>
                <td><input className="input" value={row.title ?? ''} placeholder="Title" onChange={(event) => setDocuments(documents.map((item, at) => (at === index ? { ...item, title: event.target.value } : item)))} /></td>
                <td>
                  <select className="input" value={row.type ?? ''} onChange={(event) => setDocuments(documents.map((item, at) => (at === index ? { ...item, type: event.target.value } : item)))}>
                    <option value="">Select One</option>{DOCUMENT_TYPES.map((type) => <option key={type} value={type}>{type}</option>)}
                  </select>
                </td>
                <td>
                  <input type="file" onChange={(event) => { const file = event.target.files?.[0]; if (file) setDocuments(documents.map((item, at) => (at === index ? { ...item, fileName: file.name, uploadedBy: app.account?.name ?? '', uploadedOn: stampNow() } : item))) }} />
                </td>
                <td>{row.fileName || '--'}</td>
                <td>{row.uploadedBy || '--'}</td>
                <td>{row.uploadedOn || '--'}</td>
                <td>{row.fileName ? 'Attached' : '--'}</td>
                <td><button type="button" className="link-btn" onClick={() => setDocuments(documents.filter((_, at) => at !== index))}>Delete</button></td>
              </tr>
            ))}
            {documents.length ? null : <tr><td colSpan={9} className="empty">Please add Employee&apos;s Document</td></tr>}
          </tbody>
        </table>
      </div>
      <button type="button" className="link-btn" onClick={() => setDocuments([...documents, {}])}>+ Add New Line</button>
      <p className="muted">Only the document details are kept. The file itself is not stored by this version.</p>
    </>
  )

  const assetsTab = (
    <>
      <div className="table-wrap">
        <table className="wide">
          <thead><tr><th>S#</th><th>Title</th><th>Asset Category</th><th>Asset Type</th><th>RefNo</th><th>SerialNo</th><th>In Possession</th><th>CheckInDate</th><th>CheckOutDate</th><th>Added On</th><th>Modified On</th><th>Delete</th></tr></thead>
          <tbody>
            {assets.map((row, index) => {
              const update = (key: string, value: string) => setAssets(assets.map((item, at) => (at === index ? { ...item, [key]: value, modifiedOn: stampNow() } : item)))
              const possession = (inside: boolean) => setAssets(assets.map((item, at) => (at === index ? { ...item, inPossession: inside ? 'Yes' : 'No', checkOut: inside ? '' : item.checkOut || todayIso(), modifiedOn: stampNow() } : item)))
              return (
                <tr key={index}>
                  <td>{index + 1}</td>
                  <td><input className="input" value={row.title ?? ''} onChange={(event) => update('title', event.target.value)} /></td>
                  <td><select className="input" value={row.category ?? ''} onChange={(event) => update('category', event.target.value)}><option value="">Select One</option><option>Default Category</option></select></td>
                  <td><input className="input" value={row.type ?? ''} onChange={(event) => update('type', event.target.value)} /></td>
                  <td><input className="input" value={row.refNo ?? ''} onChange={(event) => update('refNo', event.target.value)} /></td>
                  <td><input className="input" value={row.serialNo ?? ''} onChange={(event) => update('serialNo', event.target.value)} /></td>
                  <td><button type="button" className={`switch${row.inPossession !== 'No' ? ' on' : ''}`} onClick={() => possession(row.inPossession === 'No')}><i /></button></td>
                  <td><input className="input" type="date" value={toIso(row.checkIn)} onChange={(event) => update('checkIn', event.target.value)} /></td>
                  <td><input className="input" type="date" value={toIso(row.checkOut)} min={toIso(row.checkIn) || undefined} disabled={row.inPossession !== 'No'} onChange={(event) => update('checkOut', event.target.value)} /></td>
                  <td>{row.addedOn || '--'}</td>
                  <td>{row.modifiedOn || '--'}</td>
                  <td><button type="button" className="link-btn" onClick={() => setAssets(assets.filter((_, at) => at !== index))}>Delete</button></td>
                </tr>
              )
            })}
            {assets.length ? null : <tr><td colSpan={12} className="empty">Please Add Employee Asset</td></tr>}
          </tbody>
        </table>
      </div>
      <button type="button" className="link-btn" onClick={() => setAssets([...assets, { inPossession: 'Yes', checkIn: todayIso(), addedOn: stampNow() }])}>+ Add New Line</button>
    </>
  )

  const monthly = Number(salary.monthly.replace(/,/g, '')) || 0
  const money = (amount: number) => amount.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  const setPay = <K extends keyof Salary>(key: K, value: Salary[K]) => setSalary((current) => ({ ...current, [key]: value }))
  const toggle = (key: 'overtime' | 'shortTime' | 'payment' | 'unlink' | 'allowance' | 'recurringDeduction', label: string) => (
    <button type="button" className={`switch${salary[key] ? ' on' : ''}`} onClick={() => setPay(key, !salary[key])}><i /> {label}</button>
  )
  const salaryTab = (
    <>
      <div className="form-grid emp-grid">
        <label className="field"><span>Payroll Setup</span>
          <select className="input" value={salary.payroll} onChange={(event) => setPay('payroll', event.target.value)}><option value="">Select One</option>{(salary.payroll && !setups.includes(salary.payroll) ? [salary.payroll, ...setups] : setups).map((name) => <option key={name} value={name}>{name}</option>)}</select>
        </label>
        <label className="field"><span>Salary Type</span>
          <select className="input" value={salary.type} onChange={(event) => setPay('type', event.target.value)}>{['Monthly Salary', 'Hourly Salary', 'Daily Salary'].map((name) => <option key={name}>{name}</option>)}</select>
        </label>
      </div>
      <div className="seg emp-pay-tabs" role="tablist">
        {['Monthly Salary', 'Hourly Salary', 'Daily Salary'].map((name) => <button key={name} type="button" role="tab" aria-selected={salary.type === name} className={salary.type === name ? 'active' : ''} disabled={salary.type !== name}>{name}</button>)}
      </div>
      <div className="form-grid emp-grid">
        <label className="field"><span>Currency:</span>
          <select className="input" value={salary.currency} onChange={(event) => setPay('currency', event.target.value)}><option>Pakistani rupee [ Rs ]</option></select>
        </label>
      </div>
      <div className="emp-toggles">
        {toggle('overtime', 'Overtime rates of this employee?')}
        {toggle('shortTime', 'Short time rate of this employee?')}
        {toggle('payment', 'Payment Details?')}
        {toggle('unlink', 'Unlink Cash Distribution Settings from Payroll Setup')}
      </div>
      <div className="form-grid emp-grid">
        <label className="field"><span>Fixed Deduction Type</span>
          <select className="input" value={salary.deduction} onChange={(event) => setPay('deduction', event.target.value)}><option value="">Select One</option></select>
        </label>
      </div>
      <div className="form-grid emp-grid">
        <label className="field"><span>Monthly Gross Salary</span>
          <input className="input" inputMode="decimal" value={salary.monthly} placeholder="0.000" onChange={(event) => setPay('monthly', event.target.value)} />
        </label>
        <label className="field"><span>Annual Gross Salary</span><input className="input" readOnly value={money(monthly * 12)} /></label>
      </div>
      {section('Salary Breakup (Monthly)', (
        <table className="wide">
          <thead><tr><th>S#</th><th>Salary Item</th><th>Amount</th></tr></thead>
          <tbody><tr><td>1</td><td><input className="input" readOnly value="Basic Salary (100%)" /></td><td><input className="input" readOnly value={money(monthly)} /></td></tr></tbody>
        </table>
      ))}
      <div className="emp-toggles">
        {toggle('allowance', 'Add Recurring Allowance?')}
        {toggle('recurringDeduction', 'Add Recurring Deduction?')}
      </div>
      <h3 className="emp-total">Estimated Monthly Salary: {money(monthly)}</h3>
    </>
  )

  const submit = async () => {
    const missing: string[] = []
    const need = (key: string, label: string) => { if (!(values[key] ?? '').trim()) missing.push(label) }
    if (editing) { need('EmployeeCode', 'Employee Code'); need('PunchCode', 'Punch Code') }
    need('FirstName', 'First Name')
    if (!editing) { need('MobileNo', 'Mobile No'); need('Gender', 'Gender'); need('CnicNo', 'Cnic No'); need('Country', 'Country'); need('Province', 'Province'); need('City', 'City'); need('Station', 'Station'); need('Department', 'Department'); need('Designation', 'Designation'); need('EmployeeStatus', 'Employee Status'); need('EmployeeGroup', 'Employee Group') }
    mandatory.forEach((label) => {
      if (label === 'Image') { if (!photo) missing.push(label); return }
      const key = label.replace(/\s+/g, '')
      need(key, label)
    })
    if (missing.length) { setError(`Required: ${[...new Set(missing)].join(', ')}.`); return }
    if (values.Email && !/^[^@\s]+@[^@\s]+$/.test(values.Email.trim())) { setError('Enter a valid email address.'); return }
    for (const [key, text] of Object.entries(values)) {
      const problem = fieldProblem(key, LABELS[key] ?? key, text)
      if (problem) { setError(problem); return }
    }
    for (const [earlier, later, label] of DATE_ORDER) {
      if (toIso(values[earlier] ?? '') && toIso(values[later] ?? '') && toIso(values[later]) < toIso(values[earlier])) { setError(`${label} cannot be before ${LABELS[earlier] ?? earlier}.`); return }
    }
    if (toIso(values.JoiningDate ?? '') && toIso(values.DateOfBirth ?? '')) {
      const earliest = new Date(toIso(values.DateOfBirth)); earliest.setFullYear(earliest.getFullYear() + 18)
      if (toIso(values.JoiningDate) < isoDate(earliest)) { setError('The joining date must be after the employee turned 18.'); return }
    }
    // Codes must be unique: the server refuses a clash too, but saying who has it is friendlier.
    const codeOwner = app.employees.find((item) => item.id !== id && item.code.trim().toLowerCase() === (values.EmployeeCode ?? '').trim().toLowerCase() && (values.EmployeeCode ?? '').trim())
    if (codeOwner) { setError(`Employee Code ${values.EmployeeCode.trim()} already belongs to ${codeOwner.name}.`); return }
    // A former (Inactive) record does not keep its punch code: a rehired person is on the device under the same number.
    const punchOwner = app.employees.find((item) => item.id !== id && item.accountStatus === 'Active' && item.punch.trim() ===(values.PunchCode ?? '').trim() && (values.PunchCode ?? '').trim())
    if (punchOwner) { setError(`Punch Code ${values.PunchCode.trim()} already belongs to ${punchOwner.name} (${punchOwner.code}).`); return }
    if (salary.monthly.trim() && !(Number(salary.monthly.replace(/,/g, '')) > 0)) { setError('Monthly Gross Salary must be a number.'); return }
    if (salary.monthly.trim() && !salary.payroll) { setError('Choose the Payroll Setup for the salary.'); return }
    const started = (rows: Row[], before: Row[] | undefined) => rows.filter((row) => !(before ?? []).some((old) => JSON.stringify(old) === JSON.stringify(row)))
    for (const row of started(education, baseline.current?.education)) {
      if (!row.qualification) { setError('Academic Information: choose the Qualification Type.'); return }
      if (!(row.institute ?? '').trim()) { setError('Academic Information: choose the Institute/University (or Other and type its name).'); return }
      if (!(row.field ?? '').trim()) { setError('Academic Information: choose the Field Of Study (or Other and type it).'); return }
      if (monthToIso(row.from) && monthToIso(row.to) && monthToIso(row.to) < monthToIso(row.from)) { setError('Academic Information: Date To cannot be before Date from.'); return }
    }
    for (const row of started(work, baseline.current?.work)) {
      if (!(row.organization ?? '').trim()) { setError('Work History: enter the Organization.'); return }
      if (!(row.designation ?? '').trim()) { setError('Work History: choose the Designation (or Other and type it).'); return }
      if (!(row.jobField ?? '').trim()) { setError('Work History: choose the Job Field (or Other and type it).'); return }
      if (monthToIso(row.start) && monthToIso(row.end) && monthToIso(row.end) < monthToIso(row.start)) { setError('Work History: End Date cannot be before Start Date.'); return }
    }
    if ((values.CnicNo ?? '').trim() && values.CnicNo.replace(/\D/g, '').length !== 13) { setError('CNIC must have 13 digits (00000-0000000-0).'); return }
    if ((values.DateOfBirth ?? '').trim() && toIso(values.DateOfBirth) > adultBirthday()) { setError('The employee must be at least 18 years old.'); return }
    const password = values.LoginPassword ?? ''
    const withLogin = !request && password !== '' && (editing ? mayManageLogins : values.AllowEmployeeLogin !== 'No')
    if (withLogin) {
      if (!values.Email?.trim()) { setError('Enter the official email: it is the login name.'); return }
      if (password.length < 8 || !/[A-Za-z]/.test(password) || !/\d/.test(password)) { setError('The password needs at least 8 characters with a letter and a number.'); return }
      if (password !== (values.LoginPassword2 ?? '')) { setError('The two passwords do not match.'); return }
    }
    const department = values.Department ? departments.find((item) => item.name === values.Department) : null
    if (values.Department && !department) { setError(`Department "${values.Department}" does not exist. Add it under Organization > Department first.`); return }
    const build = (vals: Values, edu: Row[], wrk: Row[], docs: Row[]) => {
      const text = (key: string) => (vals[key] ?? '').trim()
      const dept = vals.Department ? departments.find((item) => item.name === vals.Department) : null
      const profile: Record<string, unknown> = {}
      Object.entries(vals).filter(([key]) => !CORE_KEYS.has(key)).forEach(([key, value]) => { profile[key] = value.trim() })
      profile.FirstName = (vals.FirstName ?? '').trim()
      profile.LastName = (vals.LastName ?? '').trim()
      profile._education = edu
      profile._work_history = wrk
      profile._documents = docs
      profile._assets = assets
      profile._salary = salary
      profile._photo = photo
      const body = {
        code: text('EmployeeCode'), name: `${text('FirstName')} ${text('LastName')}`.trim(), punch: text('PunchCode'), cnic: text('CnicNo'), emirates_id: text('EmiratesID'),
        username: text('Email'), account_status: text('Status') === 'InActive' ? 'Inactive' : 'Active', employment_status: text('EmployeeStatus') || 'Permanent',
        country: text('Country'), province: text('Province'), city: text('City'), area: text('Area'), station: text('Station'), department_id: dept?.id ?? null,
        sub_department: text('SubDepartment'), employee_group: text('EmployeeGroup'), designation: text('Designation'), division: text('Division'), grade: text('Grade'),
        joining_date: text('JoiningDate'), vendor: text('Vendor'), role_name: text('RoleTemplate') || 'User', manual_attendance: vals.AllowAttendanceFromMobile === 'Yes',
        web_attendance: vals.AllowAttendanceFromWeb === 'Yes', reports_to: text('EmployeeReportsTo'), birthday: text('DateOfBirth'), anniversary: original?.anniversary ?? '', profile,
        ...(withLogin ? { login_password: password } : {}),
      }
      return { body, profile }
    }
    const { body, profile } = build(values, education, work, documents)
    setBusy(true)
    setError('')
    try {
      if (request) {
        const changes: Record<string, unknown> = {}
        const summary: Record<string, string> = {}
        const changedProfile: Record<string, unknown> = {}
        const base = baseline.current
        if (request.kind === 'info' && base) {
          const before = build(base.values, base.education, base.work, base.documents)
          const show = (value: unknown) => (typeof value === 'object' && value !== null ? 'updated' : String(value ?? '') || '--')
          Object.entries(body).forEach(([key, value]) => {
            if (key === 'profile' || JSON.stringify(value ?? '') === JSON.stringify((before.body as Record<string, unknown>)[key] ?? '')) return
            changes[key] = value
            summary[key.replace(/_/g, ' ')] = `${show((before.body as Record<string, unknown>)[key])} -> ${show(value)}`
          })
          Object.entries(profile).forEach(([key, value]) => {
            if (['_assets', '_salary', '_photo'].includes(key) || JSON.stringify(value ?? '') === JSON.stringify(before.profile[key] ?? '')) return
            changedProfile[key] = value
            summary[key.replace(/^_/, '').replace(/_/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2')] = `${show(before.profile[key])} -> ${show(value)}`
          })
          if (!Object.keys(summary).length) { setError('Nothing was changed.'); setBusy(false); return }
        }
        await request.onSubmit(body, { department: values.Department ?? '', changes, profile: changedProfile, summary })
        app.notify('Request submitted for approval.')
        onClose()
        return
      }
      const saved = editing ? await api<EmployeeDetail>(`/employees/${id}`, { method: 'PUT', body }) : await api<EmployeeDetail>('/employees', { method: 'POST', body })
      await app.reloadEmployees()
      app.notify(editing ? 'Employee updated.' : `Employee added with Employee Code ${saved.code}.`)
      if (!editing && onCreated) onCreated(saved)
      else onClose()
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not save the employee.')
    } finally {
      setBusy(false)
    }
  }

  const index = TABS.indexOf(tab)
  const bodies = [general, additional, company, documentsTab, assetsTab, salaryTab]
  return (
    <Panel title={request ? (request.kind === 'profile' ? 'Add Employee Profile Request' : 'Add Employee Info') : editing ? 'Edit Employee' : 'Add Employee'} extra={<button type="button" className="link-btn" onClick={onClose}>&laquo; Back</button>}>
      <div className="emp-steps" role="tablist">
        {TABS.map((name) => (
          <button key={name} type="button" role="tab" aria-selected={tab === name} className={tab === name ? 'active' : ''} onClick={() => setTab(name)}>
            <span className="emp-step-ico"><Icon name={TAB_ICONS[name] ?? 'list'} /></span>{name}
          </button>
        ))}
      </div>
      {loading ? <p className="muted"><Loading /></p> : (
        <div className="emp-body">
          {bodies[index]}
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <div className="filter-actions">
            {index > 0 ? <Button variant="ghost" onClick={() => setTab(TABS[index - 1])}>&laquo; Previous</Button> : null}
            <Button onClick={() => void submit()} disabled={busy || Boolean(request?.blank)}>{request ? 'Submit Request' : editing ? 'Update' : 'Save'}</Button>
            {index < TABS.length - 1 ? <Button variant="ghost" onClick={() => setTab(TABS[index + 1])}>Next &raquo;</Button> : null}
          </div>
        </div>
      )}
    </Panel>
  )
}
