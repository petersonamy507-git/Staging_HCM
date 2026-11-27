import { num, yesNo } from './uploads'
import { displayDate } from '../lib/dates'
import { toIso } from '../lib/dates'
import type { RequestData, RequestRow } from '../lib/requests'

/** Where the options of a select come from. */
export type Source =
  | string[]
  | { constant: string; /** Only rows whose second column (a category) is this. */ category?: string }
  | { employees: 'department' | 'station' | 'country' | 'province' | 'city' | 'area' | 'vendor' | 'sub' | 'group' | 'designation' | 'division' | 'grade' | 'role' | 'name' | 'label' | 'reportsTo' | 'region' }
  | { records: string }

export type Filter = {
  key: string
  label: string
  type?: 'select' | 'text' | 'date'
  options?: Source
  /** Value that means "no filter". Selects start on it unless `initial` is given. */
  all?: string
  initial?: string
  placeholder?: string
  /** Custom test; without it the key is matched against the employee snapshot. */
  match?: (row: RequestRow, value: string) => boolean
}

export type Field = {
  key: string
  label: string
  type?: 'text' | 'select' | 'date' | 'time' | 'number' | 'textarea' | 'file' | 'readonly' | 'policy' | 'worklines' | 'lines'
  options?: Source
  required?: boolean
  placeholder?: string
  /** Initial value; "today" for dates. */
  initial?: string
  /** Shown only while another form field has one of these values. */
  showWhen?: { key: string; values: string[] }
  /** `lines` fields: the columns of the little table, one row per line (stored as JSON text). */
  lineColumns?: { key: string; label: string; type?: 'text' | 'number' | 'date' | 'select'; options?: string[]; initial?: string; placeholder?: string }[]
  /** `lines` fields: the value that becomes the total of the lines' number column. */
  sumKey?: string
  /** `lines` fields: values copied from the first line (value key -> line key), for the screens that read one date or type. */
  copyFirst?: Record<string, string>
}

/** "Upload Excel": the sample template and how one row becomes a request. Rows are matched to employees by EmployeeCode. */
export type UploadSpec = { title: string; /** Key of the sample workbook (see data/uploads.ts). */ key: string; values: (row: Record<string, string>) => Record<string, string> }

const uploadSpec = (key: string, title: string, values: UploadSpec['values']): UploadSpec => ({ key, title, values })

export type Column = { label: string; text?: (data: RequestData) => string; kv?: (data: RequestData) => [string, string][]
  /** Shown after Approvals instead of before Status (the Amount of an advance salary). */
  late?: boolean }

export type Spec = {
  id: string
  screen: string
  title: string
  addLabel: string
  addTitle: string
  reportHref?: string
  /** The list stays empty ("Select Criteria and Press Apply Button") until Apply is pressed, as on FlowHCM's Shift Transfer Request. */
  applyFirst?: boolean
  filters: Filter[]
  columns: Column[]
  /** Plain request form. Profile and info requests use the employee form instead. */
  form?: Field[]
  /** Form keys copied from the selected employee when the employee changes (form key -> employee snapshot key). */
  prefill?: Record<string, string>
  /** Side table "old data / new data": label, snapshot key, form key. */
  history?: [string, string, string][]
  /** Needs an employee picked in the form. */
  withEmployee?: boolean
  /** Field of `values` to show in the "Details" column. */
  summary?: string[]
  /** Label of the employee picker (default "Employee"). */
  employeeLabel?: string
  /** Extra add buttons that open the same form with some values preset (e.g. Swap / Transfer). */
  variants?: { label: string; title: string; values: Record<string, string>; form?: Field[] }[]
  /** Buttons that download a file next to the add button (path of the API, file name). */
  exports?: { label: string; path: string; file: string }[]
  /** Overtime Request: "Apply multiple overtime" opens the page that asks for many employees' overtime at once. */
  multipleOvertime?: boolean
  upload?: UploadSpec
  /** Right-hand panel of the add page. */
  side?: 'leave-summary' | 'payroll' | 'shift-details' | 'salary-change'
  /** Shift Request: "Add Multiple Shift Request" opens the page that asks for many employees' shifts at once. */
  multiple?: boolean
  /** Hide the Status column (lists that show it inside another column). */
  noStatus?: boolean
}

const SCOPE: Filter[] = [
  { key: 'country', label: 'Country' }, { key: 'province', label: 'Province' }, { key: 'city', label: 'City' }, { key: 'area', label: 'Area' },
  { key: 'vendor', label: 'Vendor' }, { key: 'station', label: 'Station' }, { key: 'department', label: 'Department' }, { key: 'sub', label: 'Sub Department' },
  { key: 'group', label: 'Employee Group' },
]

export const scopeFilters = (...extra: Filter[]): Filter[] => [
  ...SCOPE.map((filter) => ({ ...filter, type: 'select' as const, options: { employees: filter.key as 'country' }, all: '--ALL--' })),
  ...extra,
]

const employeeFilter: Filter = { key: 'employee', label: 'Employee', type: 'select', options: { employees: 'name' }, all: '--ALL--' }
const requestType: Filter = { key: '_type', label: 'Request Type', type: 'select', options: ['My Requests'], all: 'ALL Requests', initial: 'My Requests' }
const action: Filter = { key: '_status', label: 'Action', type: 'select', options: ['Pending', 'Approved', 'Cancelled', 'Rejected'], all: 'ALL' }
const flag: Filter = { key: '_flag', label: 'Flag', type: 'select', options: ['Mark', 'UnMark'], all: '--ALL--' }
const year: Filter = { key: '_year', label: 'Year', type: 'select', options: ['2024', '2025', '2026', '2027'], all: 'ALL' }
const month: Filter = { key: '_month', label: 'Month', type: 'select', options: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'], all: 'ALL' }

const details = (data: RequestData): [string, string][] => {
  const s = data.snap ?? {}
  return [['Country', s.country], ['Province', s.province], ['City', s.city], ['Area', s.area], ['Vendor', s.vendor], ['Stn', s.station], ['Dept', s.department],
    ['Sub-Dept', s.sub], ['Grp', s.group]].map(([label, value]) => [label, value || '--'])
}

const who = (data: RequestData) => `${data.employee ?? '--'}${data.code ? ` (${data.code})` : ''}`

export const SPECS: Spec[] = [
  {
    id: 'EmployeeProfileRequest', screen: 'employee-profile-request', title: 'Employee Profile Request', addLabel: 'Add New Employee', addTitle: 'Add Employee Profile Request',
    filters: [
      ...scopeFilters(
        { key: 'designation', label: 'Designation', type: 'select', options: { employees: 'designation' }, all: '--ALL--' },
        { key: 'code', label: 'Employee Code', type: 'text' }, { key: 'name', label: 'Employee Name', type: 'text' }, { key: 'username', label: 'User Name', type: 'text' },
        { ...action }, { key: 'docs', label: 'Documents Attached', type: 'select', options: ['Yes', 'No'], all: '--ALL--' },
        { key: 'role', label: 'Roles Template', type: 'select', options: { employees: 'role' }, all: '--ALL--' }, { key: 'cnic', label: 'Cnic #', type: 'text' }, { key: 'emirates', label: 'Emirates ID', type: 'text' }, { ...flag },
      ),
    ],
    columns: [
      { label: 'Employee', kv: (d) => [['Code', d.code ?? '--'], ['Name', d.employee ?? '--']] },
      { label: 'Details', kv: details },
      { label: 'Role Template', text: (d) => d.snap?.role || '--' },
      { label: 'M.Att Allow', text: (d) => d.snap?.mAtt ?? 'No' },
      { label: 'W.Att Allow', text: (d) => d.snap?.wAtt ?? 'No' },
    ],
  },
  {
    id: 'employeeTransfer', screen: 'employee-transfer', title: 'Employee Transfer Request', addLabel: 'Apply for Employee Transfer', addTitle: 'Add Employee Transfer',
    reportHref: '/reports/employeetrasnferreport',
    filters: [
      ...scopeFilters({ ...employeeFilter }, { ...year }, { ...month }, { ...action }, { ...requestType },
        { key: 'type', label: 'Type', type: 'select', options: ['Transfer', 'Transition'], all: 'ALL' }, { ...flag }),
    ],
    columns: [
      { label: 'Employee', text: who },
      { label: 'Employee Details', kv: details },
      { label: 'Transfer Details', kv: (d) => [['Station', d.values?.Station || '--'], ['Department', d.values?.Department || '--'], ['Reports To', d.values?.EmployeeReportsTo || '--'], ['Group', d.values?.EmployeeGroup || '--']] },
      { label: 'Type', kv: (d) => [['Type', d.values?.Type || '--'], ...(d.values?.Type === 'Transition' ? [['Transition', d.values?.TransitionType || '--'] as [string, string], ['Designation', d.values?.Designation || '--'] as [string, string], ['New Code', d.values?.EmployeeCode || '--'] as [string, string]] : [])] },
      { label: 'Transfer Date', text: (d) => displayDate(d.values?.TransferDate) || '--' },
    ],
    withEmployee: true,
    // Employee Transition: a promotion, demotion or correction of the designation, where the employee code and punch code may change too.
    variants: [{ label: 'Apply for Employee Transition', title: 'Add Employee Transition', values: { Type: 'Transition' }, form: [
      { key: 'Type', label: 'Type', type: 'select', options: ['Transition'], initial: 'Transition', required: true },
      { key: 'TransferDate', label: 'Transition Date', type: 'date', required: true },
      { key: 'TransitionType', label: 'Transition Type', type: 'select', options: ['Promotion', 'Demotion', 'Correction'], required: true },
      { key: 'EmployeeCode', label: 'Employee Code', type: 'text', required: true, placeholder: 'Digits and dashes only' },
      { key: 'PunchCode', label: 'Punch Code', type: 'text', required: true },
      { key: 'Designation', label: 'Designation', type: 'select', options: { constant: 'designation' }, required: true },
      { key: 'Grade', label: 'Grade', type: 'select', options: { constant: 'grade' } },
      { key: 'Department', label: 'Department', type: 'select', options: { records: 'departments' } },
      { key: 'Station', label: 'Station', type: 'select', options: { employees: 'station' } },
      { key: 'EmployeeReportsTo', label: 'Employee Reports To', type: 'select', options: { employees: 'label' } },
      { key: 'Description', label: 'Description', type: 'textarea', required: true },
      { key: 'Attachment', label: 'Upload Attachment', type: 'file' },
    ] }],
    form: [
      { key: 'Type', label: 'Type', type: 'select', options: ['Transfer'], initial: 'Transfer', required: true },
      { key: 'Prefix', label: 'Prefix', type: 'select', options: { constant: 'employee-prefix' } },
      { key: 'TransferDate', label: 'Transfer Date', type: 'date', required: true },
      { key: 'EmployeeCode', label: 'Employee Code', type: 'readonly', placeholder: 'Employee Code' },
      { key: 'PunchCode', label: 'Punch Code', type: 'text', required: true },
      { key: 'Country', label: 'Country', type: 'select', options: { constant: 'country' }, required: true },
      { key: 'Province', label: 'Province', type: 'select', options: { constant: 'province' }, required: true },
      { key: 'City', label: 'City', type: 'select', options: { constant: 'city' }, required: true },
      { key: 'Area', label: 'Area', type: 'select', options: { constant: 'area' }, required: true },
      { key: 'Division', label: 'Division', type: 'select', options: { constant: 'division' } },
      { key: 'Station', label: 'Station', type: 'select', options: { employees: 'station' }, required: true },
      { key: 'EmployeeReportsTo', label: 'Employee Reports To', type: 'select', options: { employees: 'label' } },
      { key: 'Department', label: 'Department', type: 'select', options: { records: 'departments' }, required: true },
      { key: 'SubDepartment', label: 'Sub Department', type: 'select', options: { constant: 'sub-department' } },
      { key: 'EmployeeGroup', label: 'Employee Group', type: 'select', options: { constant: 'employee-group' }, required: true },
      { key: 'Vendor', label: 'Vendor', type: 'select', options: { constant: 'vendor' } },
      { key: 'Grade', label: 'Grade', type: 'select', options: { constant: 'grade' } },
      { key: 'CostCenter', label: 'Cost Center', type: 'select', options: { constant: 'cost-center' } },
      { key: 'Description', label: 'Description', type: 'textarea', required: true },
      { key: 'Attachment', label: 'Upload Attachment', type: 'file' },
    ],
    prefill: { EmployeeCode: 'code', PunchCode: 'punch', Country: 'country', Province: 'province', City: 'city', Area: 'area', Station: 'station', Division: 'division',
      EmployeeReportsTo: 'reportsTo', Department: 'department', SubDepartment: 'sub', EmployeeGroup: 'group', Vendor: 'vendor', Grade: 'grade', Designation: 'designation' },
    history: [['Prefix', 'prefix', 'Prefix'], ['Employee Code', 'code', 'EmployeeCode'], ['Punch Code', 'punch', 'PunchCode'], ['Country', 'country', 'Country'], ['Province', 'province', 'Province'], ['City', 'city', 'City'],
      ['Area', 'area', 'Area'], ['Station', 'station', 'Station'], ['Employee Reports To', 'reportsTo', 'EmployeeReportsTo'], ['Department', 'department', 'Department'],
      ['Sub Department', 'sub', 'SubDepartment'], ['Vendor', 'vendor', 'Vendor'], ['Grade', 'grade', 'Grade'], ['Cost Center', 'costCenter', 'CostCenter'], ['Designation', 'designation', 'Designation']],
  },
  {
    // A new CNIC or confirmation date, applied by the server when HR approves (see backend/app/services/employee_change.py).
    id: 'employeeChange', screen: 'employee-change', title: 'Employee Detail Change Request', addLabel: 'Apply for Detail Change', addTitle: 'Add Employee Detail Change',
    filters: scopeFilters({ ...employeeFilter }, { ...action }, { ...requestType },
      { key: 'kind', label: 'Change', type: 'select', options: ['CNIC', 'Confirmation Date'], all: '--ALL--', match: (row, value) => row.data.values?.ChangeType === value }, { ...flag }),
    columns: [
      { label: 'Employee', text: who }, { label: 'Employee Details', kv: details },
      { label: 'Change', kv: (d) => [['Change', d.values?.ChangeType || '--'], ['New Value', d.values?.ChangeType === 'Confirmation Date' ? displayDate(d.values?.NewValue) || '--' : d.values?.NewValue || '--']] },
      { label: 'Description', text: (d) => d.values?.Description || '--' },
    ],
    withEmployee: true,
    form: [
      { key: 'ChangeType', label: 'What to Change', type: 'select', options: ['CNIC', 'Confirmation Date'], required: true },
      { key: 'NewValue', label: 'New CNIC (13 digits)', type: 'text', placeholder: '42101-1234567-1', required: true, showWhen: { key: 'ChangeType', values: ['CNIC'] } },
      { key: 'NewValue', label: 'New Confirmation Date', type: 'date', required: true, showWhen: { key: 'ChangeType', values: ['Confirmation Date'] } },
      { key: 'Description', label: 'Reason', type: 'textarea', required: true },
      { key: 'Attachment', label: 'Upload Attachment', type: 'file' },
    ],
  },
  {
    id: 'EmployeeInfoRequest', screen: 'employee-info-request', title: 'Employee Info Request', addLabel: 'Apply for Employee Info', addTitle: 'Add Employee Info',
    filters: [...scopeFilters({ ...employeeFilter }, { ...action, all: '--ALL--' }, { ...requestType }, { ...flag })],
    columns: [
      { label: 'Employee Name', text: who },
      { label: 'Details', kv: details },
    ],
  },
  {
    id: 'EmployeeResignation', screen: 'employee-resignation', title: 'Employee Resignation Request', addLabel: 'Add New Request', addTitle: 'Add Resignation Request',
    reportHref: '/reports/resignationdetail',
    filters: [
      ...scopeFilters({ ...employeeFilter },
        { key: 'inactive', label: 'In-Active Employees', type: 'select', options: ['Yes', 'No'], all: '' },
        { key: 'reason', label: 'Resign Reason', type: 'select', options: { constant: 'resign-type' }, all: '--ALL--' },
        { key: '_status', label: 'Status', type: 'select', options: ['Pending', 'Approved', 'Rejected', 'Cancelled'], all: '--ALL--' },
        { ...requestType }, { ...flag },
        { key: 'from', label: 'Resignation From Date', type: 'date' }, { key: 'to', label: 'Resignation To Date', type: 'date' }),
    ],
    columns: [
      { label: 'Employee', text: who },
      { label: 'Details', kv: details },
      { label: 'Resignation Details', kv: (d) => [['Resignation Date', displayDate(d.values?.ResignationDate) || '--'], ['Last Working Date', displayDate(d.values?.LastWorkingDate) || '--'], ['Reason', d.values?.ResignReason || '--']] },
    ],
    withEmployee: true,
    form: [
      { key: 'ResignationDate', label: 'Resignation Date', type: 'date', required: true },
      { key: 'ResignReason', label: 'Resign Reason', type: 'select', options: { constant: 'resign-type', category: 'Voluntary' }, required: true },
      { key: 'LastWorkingDate', label: 'Last Preferred Working Date', type: 'date', required: true },
      { key: 'Reason', label: 'Reason', type: 'textarea' },
      { key: 'Attachment', label: 'Upload Attachment', type: 'file' },
    ],
  },
  {
    id: 'AdditionalInfoRequest', screen: 'additional-info-request', title: 'Additional Info Request', addLabel: 'Additional Info Request', addTitle: 'Add Additional Info Request',
    filters: [...scopeFilters({ ...employeeFilter }, { ...action }, { ...requestType }, { ...flag })],
    columns: [
      { label: 'Employee Name', text: who },
      { label: 'Details', kv: details },
    ],
    withEmployee: true,
    form: [
      { key: 'Description', label: 'Description', type: 'textarea', required: true },
      { key: 'Attachment', label: 'Upload Attachment', type: 'file' },
    ],
    history: [],
  },
  {
    id: 'Suggestions', screen: 'suggestions', title: 'Suggestions', addLabel: 'Add New Suggestion', addTitle: 'Add a Suggestion',
    filters: [
      { key: 'title', label: 'Suggestion Title', type: 'text', placeholder: 'Suggestion Title' }, { ...action, label: 'Status', all: '--ALL--' }, { ...flag },
    ],
    columns: [
      { label: 'Title', text: (d) => String(d.values?.Title ?? '--') },
    ],
    form: [
      { key: 'Title', label: 'Suggestion Title', type: 'text', required: true },
      { key: 'Category', label: 'Suggestion Category', type: 'select', options: { records: 'SuggestionCategory' }, required: true },
      { key: 'Suggestion', label: 'Suggestions', type: 'textarea', required: true },
    ],
  },
]

// ---- Attendance and Leave (screenshots 0450-0550) ------------------------------------------------------------------

const v = (key: string) => (d: RequestData) => String(d.values?.[key] ?? '') || '--'
const vDate = (key: string) => (d: RequestData) => displayDate(d.values?.[key]) || '--'
const onOrAfter = (key: string) => (row: RequestRow, value: string) => { const at = toIso(row.data.values?.[key]); return Boolean(at) && at >= value }
const onOrBefore = (key: string) => (row: RequestRow, value: string) => { const at = toIso(row.data.values?.[key]); return Boolean(at) && at <= value }
const sameDay = (key: string) => (row: RequestRow, value: string) => toIso(row.data.values?.[key]) === value
const equals = (key: string) => (row: RequestRow, value: string) => row.data.values?.[key] === value
const statusOf = (...options: string[]): Filter => ({ key: '_status', label: 'Status', type: 'select', options, all: '--ALL--' })
const REQUEST_STATUSES = ['Pending', 'Approved', 'Cancelled', 'Rejected', 'Forcefully Approved']
const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const YEARS = ['2024', '2025', '2026', '2027']
const codeFilter: Filter = { key: 'code', label: 'Employee Code', type: 'text', placeholder: 'Employee Code' }
const nameFilter: Filter = { key: 'name', label: 'Employee Name', type: 'text', placeholder: 'Employee Name' }
const attendanceReasons: Source = { records: 'catalog-attendance-reason-type' }
const leaveTypes: Source = { records: 'catalog-leave-type' }
const shifts: Source = { records: 'catalog-shift' }
export const ATTENDANCE_FLAG_TYPES = ['Late', 'Half Day', 'Short Day', 'Early', 'Absent For Short Time', 'Missing Entry', 'Absent']
const leavePeriod = (d: RequestData): [string, string][] => [['From', displayDate(d.values?.FromDate) || '--'], ['To', displayDate(d.values?.ToDate) || '--']]
const leaveDetails = (d: RequestData): [string, string][] => [
  ['Leave Type', d.values?.LeaveType || '--'], ['Duration', d.values?.Duration || '--'],
  ['Days', d.values?.Days ? `${Number(d.values.Days).toFixed(2)} Working Day` : '--'], ['Reason', d.values?.Reason || '--'],
]
const weekday = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString('en-GB', { weekday: 'long' })

SPECS.push(
  {
    id: 'request', screen: 'attendance-request', title: 'Attendance Request', addLabel: 'Add New Request', addTitle: 'Add Attendance Request', reportHref: '/reports/attendanceRequest',
    variants: [{ label: 'Add Irregular Attendance Request', title: 'Add Irregular Attendance Request', values: { ChangeType: 'Irregular Attendance', AttendanceType: 'Irregular Attendance' } }],
    filters: [
      ...scopeFilters({ ...employeeFilter },
        { key: 'from', label: 'Attendance From Date', type: 'date', match: onOrAfter('AttendanceDate') },
        { key: 'to', label: 'Attendance To Date', type: 'date', match: onOrBefore('AttendanceDate') },
        statusOf(...REQUEST_STATUSES), codeFilter, nameFilter, { ...requestType }, { ...flag },
        { key: 'dashboard', label: 'Is Mark From Dashboard', type: 'select', options: ['Yes', 'No'], all: '--ALL--', match: (row, value) => (row.data.values?.FromDashboard ?? 'No') === value },
        { key: 'attType', label: 'Attendance Type', type: 'select', options: attendanceReasons, all: '--ALL--', match: equals('AttendanceType') }),
    ],
    columns: [
      { label: 'Employee', text: who },
      { label: 'Employee Details', kv: details },
      { label: 'Attendance Date', text: (d) => { const at = toIso(d.values?.AttendanceDate); return at ? `${displayDate(at)} (${weekday(at)})` : '--' } },
      { label: 'Change Type', text: (d) => d.values?.ChangeType || 'New Request' },
    ],
    withEmployee: true,
    form: [
      { key: 'AttendanceDate', label: 'Attendance Date', type: 'date', initial: 'today' },
      { key: 'InDate', label: 'In Date', type: 'date', initial: 'today' },
      { key: 'InTime', label: 'In Time', type: 'time', required: true },
      { key: 'OutDate', label: 'Out Date', type: 'date', initial: 'today' },
      { key: 'OutTime', label: 'Out Time', type: 'time', required: true },
      { key: 'AttendanceType', label: 'Attendance Type', type: 'select', options: attendanceReasons, initial: 'Other' },
      { key: 'Reason', label: 'Reason', type: 'textarea', required: true },
    ],
    upload: uploadSpec('attendance-request', 'Upload Attendance Request Excel', (r) => ({
      AttendanceDate: toIso(r.AttendanceDate), InDate: toIso(r.InDate || r.AttendanceDate), OutDate: toIso(r.OutDate || r.AttendanceDate),
      InTime: r.InTime, OutTime: r.OutTime, AttendanceType: 'Other', Reason: r.Reason, ChangeType: 'Excel Upload',
    })),
  },
  {
    id: 'ExemptionRequest', screen: 'exemption-request', title: 'Exemption Request', addLabel: 'Add New Request', addTitle: 'Add Exemption Request',
    filters: [
      ...scopeFilters({ ...employeeFilter },
        { key: 'date', label: 'Exemption Date', type: 'date', match: sameDay('Date') },
        statusOf(...REQUEST_STATUSES),
        { key: 'flagType', label: 'Flag Type', type: 'select', options: ATTENDANCE_FLAG_TYPES, all: '--ALL--', match: equals('FlagType') },
        codeFilter, nameFilter, { ...requestType }, { ...flag },
        { key: 'exType', label: 'Exemption Type', type: 'select', options: { records: 'catalog-exemption-reason-type' }, all: '--ALL--', match: equals('ExemptionType') }),
    ],
    columns: [{ label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Date', text: vDate('Date') }, { label: 'Flag Type', text: v('FlagType') }],
    withEmployee: true,
    form: [
      { key: 'Date', label: 'Date', type: 'date', initial: 'today' },
      { key: 'FlagType', label: 'Flag Type', type: 'select', options: ATTENDANCE_FLAG_TYPES, required: true },
      { key: 'ExemptionType', label: 'Exemption Type', type: 'select', options: { records: 'catalog-exemption-reason-type' }, initial: 'Other' },
      { key: 'Reason', label: 'Reason', type: 'textarea' },
    ],
  },
  {
    id: 'worksheet', screen: 'worksheet', title: 'Work Sheet', addLabel: 'Add New WorkSheet', addTitle: 'Work Sheet',
    filters: [
      ...scopeFilters({ ...employeeFilter },
        { key: 'title', label: 'Title', type: 'text', placeholder: 'Title' },
        { key: 'wyear', label: 'Year', type: 'select', options: YEARS, all: '--ALL--', match: (row, value) => (toIso(row.data.values?.Date) ?? '').startsWith(value) },
        { key: 'wmonth', label: 'Month', type: 'select', options: MONTH_NAMES, all: '--ALL--', match: (row, value) => (toIso(row.data.values?.Date) ?? '').slice(5, 7) === String(MONTH_NAMES.indexOf(value) + 1).padStart(2, '0') },
        { ...action, options: REQUEST_STATUSES, all: '--ALL--' }, { ...requestType }, { ...flag }),
    ],
    columns: [{ label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Title', text: v('Title') }, { label: 'Date', text: vDate('Date') }],
    withEmployee: true,
    form: [
      { key: 'Title', label: 'Title', type: 'text', required: true },
      { key: 'Date', label: 'Date', type: 'date', initial: 'today' },
      { key: 'Lines', label: 'Work Lines', type: 'worklines' },
      { key: 'Description', label: 'Description :', type: 'textarea', required: true },
    ],
    upload: uploadSpec('worksheet', 'Upload WorkSheet Excel', (r) => ({
      Title: r.Title, Date: toIso(r.Date), Project: r.Project, StartDate: toIso(r.StartDate), EndDate: toIso(r.EndDate), StartTime: r.StartTime, EndTime: r.EndTime, Description: r.Description,
    })),
  },
  {
    id: 'ShiftRequest', screen: 'shift-request', title: 'Shift Request', addLabel: 'Add New Request', addTitle: 'Add Shift Request', multiple: true,
    filters: [
      ...scopeFilters({ ...employeeFilter },
        { key: 'date', label: 'Shift Date', type: 'date', match: sameDay('ShiftDate') },
        statusOf(...REQUEST_STATUSES), codeFilter, nameFilter, { ...requestType }, { ...flag }),
    ],
    columns: [{ label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Shift Date', text: vDate('ShiftDate') }],
    withEmployee: true,
    form: [
      { key: 'ShiftDate', label: 'Shift Date', type: 'date', initial: 'today' },
      { key: 'CurrentShift', label: 'Current Shift', type: 'readonly', placeholder: 'Current Shift' },
      { key: 'DesiredShift', label: 'Desired Shift', type: 'select', options: shifts, required: true },
      { key: 'Reason', label: 'Reason', type: 'textarea', required: true },
    ],
    upload: uploadSpec('multiple-shift', 'Upload Shift Request Excel', (r) => ({ ShiftDate: toIso(r.ShiftDate), CurrentShift: r.CurrentShift, DesiredShift: r.DesiredShift, Reason: r.Reason, Remarks: r.Remarks })),
  },
  {
    id: 'ShiftTransferRequest', screen: 'shift-transfer-request', title: 'Shift Transfer Request', addLabel: 'Add Swap Request', addTitle: 'Add Swap Request', applyFirst: true,
    filters: [
      ...scopeFilters({ ...employeeFilter },
        { key: 'from', label: 'From Date', type: 'date', match: onOrAfter('FromDate') },
        { key: 'to', label: 'To Date', type: 'date', match: onOrBefore('ToDate') },
        statusOf(...REQUEST_STATUSES),
        { key: 'kind', label: 'Shift Request Type', type: 'select', options: ['Swap', 'Transfer'], all: '--ALL--', match: equals('ShiftRequestType') },
        { ...requestType }, { ...flag }),
    ],
    columns: [
      { label: 'Employee Name', text: (d) => `${who(d)} → ${d.values?.ToEmployee || '--'}` },
      { label: 'Employee Details', kv: details },
      { label: 'Shift Request Type', text: v('ShiftRequestType') },
      { label: 'Date', text: (d) => `${displayDate(d.values?.FromDate) || '--'} - ${displayDate(d.values?.ToDate) || '--'}` },
    ],
    withEmployee: true, employeeLabel: 'From Employee', side: 'shift-details',
    variants: [{ label: 'Add Transfer Request', title: 'Add Transfer Request', values: { ShiftRequestType: 'Transfer' } }],
    form: [
      { key: 'ShiftRequestType', label: 'Shift Request Type', type: 'readonly', initial: 'Swap' },
      { key: 'ToEmployee', label: 'To Employee', type: 'select', options: { employees: 'name' }, required: true },
      { key: 'FromDate', label: 'From Date', type: 'date', initial: 'today', required: true },
      { key: 'ToDate', label: 'To Date', type: 'date', initial: 'today', required: true },
      { key: 'Reason', label: 'Reason', type: 'textarea', required: true },
    ],
  },
  {
    id: 'attendanceClose', screen: 'attendance-close', title: 'Attendance Close', addLabel: 'Add Attendance Close', addTitle: 'Attendance Close',
    filters: [
      ...scopeFilters({ ...employeeFilter },
        { key: 'period', label: 'Payslip Period', type: 'select', options: ['Monthly Payslip', 'Daily Payslip', 'Hourly Payslip'], all: '--ALL--', match: equals('PayslipPeriod') },
        { key: 'pmonth', label: 'Payslip Month', type: 'select', options: MONTH_NAMES, all: '--ALL--', match: equals('PayslipMonth') },
        { key: 'pyear', label: 'Year', type: 'select', options: YEARS, all: '--ALL--', match: equals('Year') },
        { key: 'inactive', label: 'In-Active Employees', type: 'select', options: ['No', 'Yes'], all: '--ALL--' },
        statusOf(...REQUEST_STATUSES), { ...requestType }, { ...flag }),
    ],
    columns: [
      { label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Payslip Period', text: v('PayslipPeriod') },
      { label: 'Request Date', text: (d) => d.addedOn.split(' ')[0] }, { label: 'Payslip Dates', text: (d) => `${d.values?.PayslipMonth ?? '--'} ${d.values?.Year ?? ''}` },
    ],
    withEmployee: true,
    form: [
      { key: 'PayslipPeriod', label: 'Payslip Period', type: 'select', options: ['Monthly Payslip', 'Daily Payslip', 'Hourly Payslip'], initial: 'Monthly Payslip', required: true },
      { key: 'PayslipMonth', label: 'Payslip Month', type: 'select', options: MONTH_NAMES, initial: MONTH_NAMES[new Date().getMonth()], required: true },
      { key: 'Year', label: 'Year', type: 'select', options: YEARS, initial: String(new Date().getFullYear()), required: true },
      { key: 'Remarks', label: 'Remarks', type: 'textarea' },
    ],
  },
  {
    id: 'leave-request', screen: 'leave-request', title: 'Leave Request', addLabel: 'Apply for Leave', addTitle: 'Add Leave Request',
    filters: [
      ...scopeFilters({ ...employeeFilter },
        { key: 'leaveType', label: 'Leave Type', type: 'select', options: leaveTypes, all: '--ALL--', match: equals('LeaveType') },
        statusOf(...REQUEST_STATUSES),
        { key: 'from', label: 'From Date', type: 'date', match: onOrAfter('FromDate') },
        { key: 'to', label: 'To Date', type: 'date', match: onOrBefore('ToDate') },
        { ...requestType }, { ...flag }),
    ],
    columns: [{ label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Leave Details', kv: (d) => [...leavePeriod(d), ...leaveDetails(d)] }],
    withEmployee: true, side: 'leave-summary',
    form: [
      { key: 'LeaveType', label: 'Leave Type', type: 'select', options: leaveTypes, required: true },
      { key: 'Duration', label: 'Leave Duration', type: 'select', options: ['Full Day', 'Half Day', 'Quarter Day'], initial: 'Full Day', required: true },
      { key: 'Days', label: 'Leave Days', type: 'readonly', placeholder: '0.00 Working Day' },
      { key: 'FromDate', label: 'Leave From', type: 'date', initial: 'today', required: true },
      { key: 'ToDate', label: 'Leave To', type: 'date', initial: 'today', required: true },
      { key: 'Reason', label: 'Reason', type: 'textarea', required: true },
      { key: 'Attachment', label: 'Upload Attachment', type: 'file' },
    ],
    upload: uploadSpec('leave-request', 'Upload Leave Request Excel', (r) => ({
      LeaveType: r.LeaveType, Duration: r.Duration || 'Full Day', FromDate: toIso(r.FromDate), ToDate: toIso(r.ToDate || r.FromDate), Reason: r.Reason, Attachment: r.AttachmentFileName,
    })),
  },
  {
    id: 'CompensationLeave', screen: 'compensation-leave-request', title: 'Compensation Leave Request', addLabel: 'Apply For Comp O.T.', addTitle: 'Add Compensation O.T. Leave Request',
    filters: [
      ...scopeFilters(
        { key: 'division', label: 'Division', type: 'select', options: { employees: 'division' }, all: '--ALL--' },
        { ...employeeFilter },
        { key: 'leaveType', label: 'Leave Type', type: 'select', options: leaveTypes, all: 'ALL', match: equals('LeaveType') },
        { ...statusOf(...REQUEST_STATUSES), all: 'ALL' },
        { key: 'from', label: 'From Date', type: 'date', match: onOrAfter('Date') },
        { key: 'to', label: 'To Date', type: 'date', match: onOrBefore('Date') },
        { ...requestType },
        { key: 'compType', label: 'Compensation Type', type: 'select', options: ['Over Time', 'Holiday Work'], all: 'ALL', match: equals('CompensationType') },
        { ...flag }),
    ],
    columns: [
      { label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Compensation Type', text: v('CompensationType') },
      { label: 'Leave Period', text: vDate('Date') },
      { label: 'Leave Details', kv: (d) => [['Leave Type', d.values?.LeaveType || '--'], ['Leave Count', d.values?.LeaveCount || '--'], ['Reason', d.values?.Reason || '--']] },
    ],
    withEmployee: true,
    form: [
      { key: 'CompensationType', label: 'Compensation Type', type: 'select', options: ['Over Time', 'Holiday Work'], initial: 'Over Time', required: true },
      { key: 'Date', label: 'Worked On', type: 'date', initial: 'today', required: true },
      { key: 'LeaveType', label: 'Leave Type', type: 'select', options: leaveTypes, required: true },
      { key: 'LeaveCount', label: 'Leave Count', type: 'select', options: ['0.5', '1'], initial: '1', required: true },
      { key: 'Reason', label: 'Reason', type: 'textarea', required: true },
    ],
  },
)

// ---- Payroll requests (screenshots 0647-0718) ----------------------------------------------------------------------

export const ALLOWANCE_TITLES = ['House Allowance', 'Utilities', 'Medical', 'Others', 'Car Allowance', 'Transportation Allowance', 'Salary Arrears', 'Non Salary Arrears']
export const DEDUCTION_TITLES = ['EOBI', 'Income Tax', 'Car Dep', 'LWP Deduction', 'Work From Home']
const YES_NO_FIRST_NO = ['No', 'Yes']
const amountOf = (key = 'Amount') => (d: RequestData) => { const value = Number(d.values?.[key] ?? 0); return value ? value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '--' }
const titleFilter = (label: string): Filter => ({ key: 'title', label, type: 'text', placeholder: label, match: (row, value) => (row.data.values?.Title ?? '').toLowerCase().includes(value.toLowerCase()) })
const yearOf = (key: string): Filter => ({ key: `${key}Year`, label: 'Year', type: 'select', options: YEARS, all: '--ALL--', match: (row, value) => (toIso(row.data.values?.[key]) || '').startsWith(value) || row.data.values?.Year === value })
const monthOf = (key: string): Filter => ({
  key: `${key}Month`, label: 'Month', type: 'select', options: MONTH_NAMES, all: '--ALL--',
  match: (row, value) => row.data.values?.Month === value || (toIso(row.data.values?.[key]) || '').slice(5, 7) === String(MONTH_NAMES.indexOf(value) + 1).padStart(2, '0'),
})
const describe: Field = { key: 'Description', label: 'Description', type: 'textarea', required: true }
const attach: Field = { key: 'Attachment', label: 'Upload Attachment', type: 'file' }
const today = (key = 'Date', label = 'Date'): Field => ({ key, label, type: 'date', initial: 'today' })
const basics = (title: string, extra: Filter[] = []): Filter[] => scopeFilters({ ...employeeFilter }, titleFilter(title), ...extra)

SPECS.push(
  {
    id: 'AdvanceSalary', screen: 'advance-salary', title: 'Advance Salary Request', addLabel: 'Apply for Advance Salary', addTitle: 'Add Advance Salary', reportHref: '/reports/advancesalaryreport',
    filters: basics('Advance Salary Title', [
      { key: 'ayear', label: 'Year', type: 'select', options: YEARS, all: 'ALL', match: (row, value) => (toIso(row.data.values?.Date) || '').startsWith(value) },
      { key: 'amonth', label: 'Month', type: 'select', options: MONTH_NAMES, all: 'ALL', match: (row, value) => (toIso(row.data.values?.Date) || '').slice(5, 7) === String(MONTH_NAMES.indexOf(value) + 1).padStart(2, '0') },
      { ...statusOf(...REQUEST_STATUSES), label: 'Action', all: 'ALL' }, { ...requestType }, { ...flag }]),
    columns: [{ label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Title', text: v('Title') }, { label: 'Date', text: vDate('Date') }, { label: 'Amount', text: amountOf(), late: true }],
    withEmployee: true, side: 'payroll',
    form: [{ key: 'Title', label: 'Title', required: true }, today(), { key: 'Amount', label: 'Amount', type: 'number', required: true }, describe, attach],
    upload: uploadSpec('advance-salary', 'Upload Employee Advance Salary Excel', (r) => ({ Title: r.Title, Date: toIso(r.Date), Amount: num(r.Amount), Description: r.Description })),
  },
  {
    id: 'leaveEncashment', screen: 'leave-encashment', title: 'Leave Encashment Request', addLabel: 'Create Encashment', addTitle: 'Leave Encashment Request',
    filters: scopeFilters(
      { key: 'leaveType', label: 'Leave Type', type: 'select', options: leaveTypes, all: '--ALL--', match: equals('LeaveType') }, { ...employeeFilter },
      { key: 'from', label: 'Effected From Date', type: 'date', match: onOrAfter('Date') }, { key: 'to', label: 'Effected To Date', type: 'date', match: onOrBefore('Date') },
      statusOf(...REQUEST_STATUSES), { ...requestType }, { ...flag }),
    columns: [
      { label: 'Employee', text: who }, { label: 'Employee Details', kv: details },
      { label: 'Detail', kv: (d) => [['Leave Type', d.values?.LeaveType || '--'], ['Days', d.values?.Days || '--'], ['Effected Date', displayDate(d.values?.Date) || '--'], ['Include in Payslip', d.values?.IncludeInPayslip || 'No']] },
    ],
    withEmployee: true, side: 'payroll',
    form: [
      { key: 'LeaveType', label: 'Leave Type', type: 'select', options: leaveTypes, required: true },
      { key: 'Days', label: 'Days To Encash', type: 'number', required: true },
      today('Date', 'Encashment (Effected Date)'),
      { key: 'IncludeInPayslip', label: 'Include in Payslip', type: 'select', options: YES_NO_FIRST_NO, initial: 'No' },
      { key: 'Description', label: 'Description', type: 'textarea' },
    ],
  },
  {
    id: 'OvertimeRequest', screen: 'overtime-request', title: 'Overtime Request', addLabel: 'Apply for Overtime', addTitle: 'Add Overtime Request', reportHref: '/reports/OverTimeRequestForAllEmployeesReport', multipleOvertime: true,
    filters: scopeFilters(
      { key: 'division', label: 'Division', type: 'select', options: { employees: 'division' }, all: '--ALL--' }, { ...employeeFilter },
      statusOf(...REQUEST_STATUSES), { ...requestType },
      { key: 'otType', label: 'Overtime Type', type: 'select', options: ['WeekDay Overtime', 'Holiday Overtime', 'Gazetted Holiday Overtime', 'Special Holiday Overtime'], all: '--ALL--', match: equals('OvertimeType') },
      { ...flag }, { key: 'from', label: 'Start Date', type: 'date', match: onOrAfter('Date') }, { key: 'to', label: 'End Date', type: 'date', match: onOrBefore('Date') }),
    columns: [
      { label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Title', text: v('Title') }, { label: 'Date', text: vDate('Date') },
      { label: 'Hours Details', kv: (d) => [['Weekday', d.values?.WeekdayHours || '0'], ['Holiday', d.values?.HolidayHours || '0'], ['Gazetted', d.values?.GazettedHours || '0'], ['Special', d.values?.SpecialHours || '0']] },
    ],
    withEmployee: true,
    form: [
      { key: 'Title', label: 'Title', required: true }, today(),
      { key: 'OvertimeType', label: 'Overtime Type', type: 'select', options: ['WeekDay Overtime', 'Holiday Overtime', 'Gazetted Holiday Overtime', 'Special Holiday Overtime'], initial: 'WeekDay Overtime' },
      { key: 'WeekdayHours', label: 'Weekday Overtime Hours', type: 'number', initial: '0' },
      { key: 'HolidayHours', label: 'Holiday Overtime Hours', type: 'number', initial: '0' },
      { key: 'GazettedHours', label: 'Gazetted Holiday Overtime Hours', type: 'number', initial: '0' },
      { key: 'SpecialHours', label: 'Special Holiday Overtime Hours', type: 'number', initial: '0' },
      describe,
    ],
    upload: uploadSpec('overtime-request', 'Upload Employee Overtime Request Excel', (r) => {
      const hours = { WeekdayHours: num(r.WeekDayOverTimeHours), HolidayHours: num(r.HolidayOverTimeHours), GazettedHours: num(r.GazettedHolidayOverTimeHours), SpecialHours: num(r.SpecialHolidayOverTimeHours) }
      const kind = hours.HolidayHours !== '0' ? 'Holiday Overtime' : hours.GazettedHours !== '0' ? 'Gazetted Holiday Overtime' : hours.SpecialHours !== '0' ? 'Special Holiday Overtime' : 'WeekDay Overtime'
      return { Title: r.Title, Date: toIso(r.Date), OvertimeType: kind, ...hours, Description: r.Description }
    }),
  },
  {
    id: 'Allowance', screen: 'allowance', title: 'Allowance Request', addLabel: 'Apply for Allowance', addTitle: 'Add Allowance', reportHref: '/reports/allowancereport',
    filters: basics('Allowance Title', [yearOf('Date'), monthOf('Date'), statusOf(...REQUEST_STATUSES),
      { key: 'type', label: 'Allowance Type', type: 'select', options: ALLOWANCE_TITLES, all: '--ALL--', match: equals('AllowanceType') },
      { ...requestType }, { ...flag }, { key: 'taxable', label: 'Taxable', type: 'select', options: ['Yes', 'No'], all: '--ALL--', match: (row, value) => (row.data.values?.IsTaxable ?? 'No') === value }]),
    columns: [
      { label: 'Employee', text: who }, { label: 'Employee Details', kv: details },
      { label: 'Allowance Detail', kv: (d) => [['Title', d.values?.Title || '--'], ['Type', d.values?.AllowanceType || '--'], ['Amount', amountOf()(d)], ['Date', displayDate(d.values?.Date) || '--']] },
      { label: 'Tax Details', kv: (d) => [['Is Taxable', d.values?.IsTaxable || 'No']] },
    ],
    withEmployee: true,
    form: [{ key: 'Title', label: 'Title', required: true }, { key: 'AllowanceType', label: 'Allowance Type', type: 'select', options: ALLOWANCE_TITLES },
      { key: 'Amount', label: 'Amount', type: 'number', required: true }, today(), { key: 'IsTaxable', label: 'Is Taxable', type: 'select', options: YES_NO_FIRST_NO, initial: 'No' }, describe],
    upload: uploadSpec('allowance', 'Upload Employee Allowance Excel', (r) => ({
      Title: r.Title, Date: toIso(r.Date), Amount: num(r.Amount), Description: r.Description, IsTaxable: yesNo(r.IsTaxable), TaxDeductionMethod: r.TaxDeductionMethod, AllowanceType: r.AllowanceType,
      TaxPercent: num(r.TaxPercent), DaysCount: num(r.DaysCount), UnitsCount: num(r.UnitsCount),
    })),
  },
  {
    id: 'taxAdjustment', screen: 'tax-adjustment', title: 'Tax Adjustment Request', addLabel: 'Apply for Tax Adjustment', addTitle: 'Add Tax Adjustment',
    filters: scopeFilters({ ...employeeFilter },
      { key: 'tyear', label: 'Year', type: 'select', options: YEARS, all: '--ALL--', match: equals('Year') },
      { key: 'tmonth', label: 'Month', type: 'select', options: MONTH_NAMES, all: '--ALL--', match: equals('Month') },
      statusOf(...REQUEST_STATUSES), { key: 'category', label: 'Type', type: 'select', options: ['Withholding Tax', 'Tax Adjustment', 'Opening Tax'], all: '--ALL--', match: equals('Category') },
      { ...requestType }, { ...flag }),
    columns: [
      { label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Time Period', text: (d) => `${d.values?.Month ?? '--'} ${d.values?.Year ?? ''}` },
      { label: 'Type', kv: (d) => [['Category', d.values?.Category || '--'], ['Type', d.values?.Type || '--']] }, { label: 'Amount', text: amountOf() },
    ],
    withEmployee: true,
    variants: [{ label: 'Apply for Opening Tax', title: 'Add Opening Tax', values: { Category: 'Opening Tax', Type: 'Opening Tax' }, form: [
      { key: 'Category', label: 'Category', type: 'select', options: ['Opening Tax'], initial: 'Opening Tax' },
      { key: 'Year', label: 'Year', type: 'select', options: YEARS, initial: String(new Date().getFullYear()) },
      { key: 'Month', label: 'Month', type: 'select', options: MONTH_NAMES, initial: MONTH_NAMES[new Date().getMonth()] },
      today(), { key: 'Type', label: 'Type', type: 'select', options: ['Opening Tax'], initial: 'Opening Tax' },
      { key: 'Amount', label: 'Amount', type: 'number', required: true }, { key: 'Description', label: 'Description', type: 'textarea' }, attach,
    ] }],
    form: [
      { key: 'Category', label: 'Category', type: 'select', options: ['Withholding Tax', 'Tax Adjustment'], initial: 'Withholding Tax' },
      { key: 'Year', label: 'Year', type: 'select', options: YEARS, initial: String(new Date().getFullYear()) },
      { key: 'Month', label: 'Month', type: 'select', options: MONTH_NAMES, initial: MONTH_NAMES[new Date().getMonth()] },
      { key: 'Lines', label: 'Tax Adjustment Lines', type: 'lines', required: true, sumKey: 'Amount', copyFirst: { Date: 'date', Type: 'type', Description: 'note' }, lineColumns: [
        { key: 'date', label: 'Date', type: 'date', initial: 'today' }, { key: 'type', label: 'Type', type: 'select', options: ['Car', 'Takaful', 'Investment', 'Others'] },
        { key: 'amount', label: 'Amount', type: 'number' }, { key: 'note', label: 'Description', placeholder: 'Description' }] },
      { key: 'Description', label: 'Description', type: 'textarea' },
    ],
  },
  {
    id: 'Deduction', screen: 'deduction', title: 'Deduction Request', addLabel: 'Apply for Deduction', addTitle: 'Add Deduction', reportHref: '/reports/deduction',
    filters: basics('Deduction Title', [yearOf('Date'), monthOf('Date'), statusOf(...REQUEST_STATUSES),
      { key: 'type', label: 'Deduction Type', type: 'select', options: DEDUCTION_TITLES, all: '--ALL--', match: equals('DeductionType') }, { ...requestType }, { ...flag }]),
    columns: [
      { label: 'Employee', text: who }, { label: 'Employee Details', kv: details },
      { label: 'Deduction Detail', kv: (d) => [['Title', d.values?.Title || '--'], ['Type', d.values?.DeductionType || '--'], ['Date', displayDate(d.values?.Date) || '--'], ...(Number(d.values?.Count) > 0 ? [['Days', String(d.values?.Count)] as [string, string]] : [])] },
      { label: 'Tax Details', kv: (d) => [['Is Taxable', d.values?.IsTaxable || 'No']] }, { label: 'Amount', text: amountOf() },
    ],
    withEmployee: true,
    form: [{ key: 'Title', label: 'Title', required: true }, today(), { key: 'Amount', label: 'Amount', type: 'number' }, { key: 'Count', label: 'Count', type: 'number', placeholder: 'Days (used when there is no Amount)' },
      { key: 'DeductionType', label: 'Deduction Type', type: 'select', options: DEDUCTION_TITLES }, { key: 'IsTaxable', label: 'Is Taxable', type: 'select', options: YES_NO_FIRST_NO, initial: 'No' }, describe, attach],
    upload: uploadSpec('deduction', 'Upload Employee Deduction Excel', (r) => ({
      Title: r.Title, Date: toIso(r.Date), Amount: num(r.Amount), Count: num(r.Count), Description: r.Description, IsTaxable: yesNo(r.IsTaxable), TaxPercentage: num(r.TaxPercentage), DeductionType: r.DeductionType,
    })),
  },
  {
    id: 'Bonus', screen: 'bonus', title: 'Bonus Request', addLabel: 'Apply for Bonus', addTitle: 'Add Bonus',
    filters: basics('Bonus Title', [yearOf('Date'), monthOf('Date'), statusOf(...REQUEST_STATUSES),
      { key: 'type', label: 'Bonus Type', type: 'select', options: ['Fixed Amount', 'Percentage of Monthly Gross Salary', 'Percentage of Monthly Basic Salary', 'WAO Bonus'], all: '--ALL--', match: equals('BonusType') },
      { ...requestType }, { ...flag }, { key: 'taxable', label: 'Taxable', type: 'select', options: ['Yes', 'No'], all: '--ALL--', match: (row, value) => (row.data.values?.IsTaxable ?? 'No') === value }]),
    columns: [
      { label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Bonus Detail', kv: (d) => [['Type', d.values?.BonusType || '--'], ['Is Taxable', d.values?.IsTaxable || 'No']] },
      { label: 'Title', text: v('Title') }, { label: 'Date', text: vDate('Date') },
      { label: 'Amount', text: (d) => (d.values?.BonusType?.startsWith('Percentage') ? '--' : amountOf()(d)) },
      { label: 'Percentage', text: (d) => (d.values?.BonusType?.startsWith('Percentage') ? `${d.values?.Amount ?? 0}%` : '--') },
    ],
    withEmployee: true,
    form: [{ key: 'Title', label: 'Title', required: true }, today(),
      { key: 'BonusType', label: 'Bonus Type', type: 'select', options: ['Fixed Amount', 'Percentage of Monthly Gross Salary', 'Percentage of Monthly Basic Salary', 'WAO Bonus'], initial: 'Fixed Amount' },
      { key: 'Amount', label: 'Amount :', type: 'number', required: true }, { key: 'IsTaxable', label: 'Is Taxable', type: 'select', options: YES_NO_FIRST_NO, initial: 'No' }, describe],
    upload: uploadSpec('bonus', 'Upload Employee Bonus Excel', (r) => {
      const kind = r.BonusType || 'Fixed Amount'
      return {
        Title: r.Title, Date: toIso(r.Date), BonusType: kind, Amount: kind === 'Fixed Amount' ? num(r.Amount) : num(r.Percentage, num(r.Amount)), IsTaxable: yesNo(r.IsTaxable),
        AdjustmentMethod: r.AdjustmentMethod, TaxPercentage: num(r.TaxPercentage), Description: r.Description,
      }
    }),
  },
  {
    id: 'Reimbursement', screen: 'reimbursement', title: 'Reimbursement Request', addLabel: 'Apply for Reimbursement', addTitle: 'Reimbursement',
    filters: basics('Title', [yearOf('Date'), monthOf('Date'), statusOf(...REQUEST_STATUSES), { ...requestType }, { ...flag }]),
    columns: [{ label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Title', text: v('Title') }, { label: 'Date', text: vDate('Date') }, { label: 'Amount', text: amountOf() }],
    withEmployee: true,
    form: [
      { key: 'Title', label: 'Title', required: true }, today(), { key: 'IncludeInPayslip', label: 'Include in Payslip', type: 'select', options: YES_NO_FIRST_NO, initial: 'No', required: true },
      { key: 'Lines', label: 'Reimbursement Lines', type: 'lines', required: true, sumKey: 'Amount', copyFirst: { Category: 'category', Item: 'item', ReceiptNo: 'receipt' }, lineColumns: [
        { key: 'date', label: 'Date', type: 'date', initial: 'today' }, { key: 'category', label: 'Category', type: 'select', options: ['Medical', 'Travel', 'Fuel', 'Meals', 'Others'] },
        { key: 'item', label: 'Item' }, { key: 'receipt', label: 'Receipt No' }, { key: 'amount', label: 'Amount', type: 'number' }] },
      describe,
    ],
    upload: uploadSpec('reimbursement', 'Upload Reimbursement Excel', (r) => ({
      Title: r.Title, Date: toIso(r.RequestDate), IncludeInPayslip: yesNo(r.IncludeInPayslip), ItemDate: toIso(r.ItemDate), Category: r.Category, Item: r.Item, ReceiptNo: r.RecieptNo, Amount: num(r.Amount), Description: r.Description,
    })),
  },
  {
    id: 'Commission', screen: 'commission', title: 'Commission', addLabel: 'Apply for Commission', addTitle: 'Add Commission',
    filters: basics('Commission Title', [yearOf('Date'), monthOf('Date'), statusOf(...REQUEST_STATUSES), { ...requestType }, { ...flag }]),
    columns: [{ label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Title', text: v('Title') }, { label: 'Date', text: vDate('Date') }, { label: 'Amount', text: amountOf() }],
    withEmployee: true,
    form: [{ key: 'Title', label: 'Title', required: true }, today(), { key: 'Amount', label: 'Amount', type: 'number', required: true }, describe],
  },
  {
    id: 'loanRequest', screen: 'loan-request', title: 'Loan Request', addLabel: 'Apply for Loan (General)', addTitle: 'Add Loan Request General',
    filters: basics('Loan Request Title', [yearOf('LoanDate'), monthOf('LoanDate'), statusOf(...REQUEST_STATUSES),
      { key: 'loanType', label: 'Loan Type', type: 'select', options: { records: 'catalog-loan-type' }, all: '--ALL--', match: equals('LoanType') }, { ...requestType }, { ...flag }]),
    columns: [
      { label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Title', text: v('Title') },
      { label: 'Loan Details', kv: (d) => [['Type', d.values?.LoanType || '--'], ['Loan Date', displayDate(d.values?.LoanDate) || '--'], ['Amount', amountOf('LoanAmount')(d)], ['Monthly Repayment', amountOf('MonthlyRepaymentAmount')(d)], ['Repayment Start', displayDate(d.values?.RepaymentStartDate) || '--']] },
    ],
    withEmployee: true, side: 'payroll',
    form: [
      { key: 'LoanType', label: 'Loan Type', type: 'select', options: { records: 'catalog-loan-type' }, required: true }, today('LoanDate', 'Loan Date'),
      { key: 'Title', label: 'Title', required: true }, { key: 'LoanAmount', label: 'Loan Amount', type: 'number', required: true },
      { key: 'MonthlyRepaymentAmount', label: 'Monthly Repayment Amount', type: 'number', required: true }, today('RepaymentStartDate', 'Repayment Start Date'),
      { key: 'LoanReasonType', label: 'Loan Reason Type', type: 'select', options: ['Other', 'Personal Reason'], initial: 'Other' }, describe, attach,
    ],
    upload: uploadSpec('loan-request', 'Upload Loan Request Excel', (r) => ({
      LoanType: r.LoanType, LoanDate: toIso(r.LoanDate), Title: r.Title, LoanAmount: num(r.LoanAmount), MonthlyRepaymentAmount: num(r.MonthlyRepaymentAmount), RepaymentStartDate: toIso(r.RepaymentStartDate),
      LoanReasonType: r.LoanReasonType || 'Other', Description: r.Description,
    })),
  },
  {
    id: 'loanAdjustment', screen: 'loan-adjustment', title: 'Loan Adjustment Request', addLabel: 'Apply for Loan Adjustment', addTitle: 'Add Loan Adjustment',
    filters: basics('Payment Exemption Title', [yearOf('Date'), monthOf('Date'), statusOf(...REQUEST_STATUSES),
      { key: 'operation', label: 'Operation', type: 'select', options: ['Increment', 'Decrement'], all: '--ALL--', match: equals('Operation') },
      { key: 'adjType', label: 'Adjustment Type', type: 'select', options: ['Temporary Change In Loan Repayment Amount', 'Permanent Change In Loan Amount', 'Permanent Change In Loan Repayment Amount', 'Permanent Change In Loan Amount And Repayment Amount'], all: '--ALL--', match: equals('AdjustmentType') },
      { key: 'loanKind', label: 'Loan Type', type: 'select', options: ['General Loan', 'Loan From PF', 'Loan From Gratuity'], all: '--ALL--', match: equals('LoanKind') }, { ...requestType }, { ...flag }]),
    columns: [
      { label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Title', text: v('Title') },
      { label: 'Adjustment Details', kv: (d) => [['Loan', d.values?.Loan || '--'], ['Operation', d.values?.Operation || '--'], ['Type', d.values?.AdjustmentType || '--']] },
      { label: 'Amount Details', kv: (d) => [['Amount', amountOf()(d)], ['Date', displayDate(d.values?.Date) || '--']] },
    ],
    withEmployee: true, side: 'payroll',
    form: [
      { key: 'Title', label: 'Title', required: true }, { key: 'Loan', label: 'Loan Title', required: true }, today(),
      { key: 'LoanKind', label: 'Loan Type', type: 'select', options: ['General Loan', 'Loan From PF', 'Loan From Gratuity'], initial: 'General Loan' },
      { key: 'Operation', label: 'Operation', type: 'select', options: ['Increment', 'Decrement'], initial: 'Decrement' },
      { key: 'AdjustmentType', label: 'Adjustment Type', type: 'select', options: ['Temporary Change In Loan Repayment Amount', 'Permanent Change In Loan Amount', 'Permanent Change In Loan Repayment Amount', 'Permanent Change In Loan Amount And Repayment Amount'], required: true },
      { key: 'Amount', label: 'Amount', type: 'number', required: true }, describe,
    ],
  },
  {
    id: 'ProfitFund', screen: 'profit-fund', title: 'Profit Fund', addLabel: 'Add Profit Fund', addTitle: 'Add Profit Fund',
    filters: scopeFilters({ ...employeeFilter }, { ...requestType },
      { key: 'pyear', label: 'Year', type: 'select', options: YEARS, all: 'ALL', match: equals('Year') }, { key: 'pmonth', label: 'Month', type: 'select', options: MONTH_NAMES, all: 'ALL', match: equals('Month') }, { ...flag }),
    columns: [{ label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Title', text: v('Title') }, { label: 'Month', text: v('Month') }, { label: 'Year', text: v('Year') }, { label: 'Amount', text: amountOf() }],
    withEmployee: true, side: 'payroll',
    form: [{ key: 'Title', label: 'Title', required: true, initial: 'Profit Fund' }, { key: 'Amount', label: 'Profit Fund (Amount) :', type: 'number', required: true },
      { key: 'Year', label: 'Year', type: 'select', options: YEARS, initial: String(new Date().getFullYear()) }, { key: 'Month', label: 'Month', type: 'select', options: MONTH_NAMES, initial: MONTH_NAMES[new Date().getMonth()] }, describe],
    upload: uploadSpec('profit-fund', 'Upload Employee Profit Fund Excel', (r) => ({ Title: r.Title || 'Profit Fund', Month: r.Month, Year: r.Year, Amount: num(r.Amount), Description: r.Description })),
  },
  {
    id: 'salaryChanges', screen: 'salary-changes', title: 'Salary Changes Request', addLabel: 'Apply for Salary Change', addTitle: 'Add Salary Changes',
    filters: basics('Salary Change Title', [yearOf('Date'), monthOf('Date'), { ...statusOf(...REQUEST_STATUSES), label: 'Action', all: 'ALL' }, { ...requestType }, { ...flag },
      { key: 'kind', label: 'Type', type: 'select', options: ['Incremented', 'Decremented'], all: '--ALL--', match: equals('AmountType') }]),
    columns: [
      { label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Type', text: (d) => d.values?.AmountType || '--' }, { label: 'Title', text: v('Title') }, { label: 'Date', text: vDate('Date') }, { label: 'Effective Date', text: (d) => displayDate(d.values?.EffectiveDate || d.values?.Date) || '--' },
      { label: 'Incremented Amount', text: (d) => `${d.values?.AmountType === 'Decremented' ? '-' : ''}${amountOf()(d)}`, late: true },  // after Approvals, as FlowHCM lists it
    ],
    withEmployee: true, side: 'salary-change', exports: [{ label: 'Export Allowance Change Excel', path: '/payroll/allowance-change-export', file: 'AllowanceChange.csv' }],
    form: [{ key: 'Title', label: 'Title', required: true }, today(), { ...today('EffectiveDate', 'Effective Date'), required: true }, { key: 'ChangeType', label: 'Change Type', type: 'select', options: ['Amount'], initial: 'Amount' },
      { key: 'AmountType', label: 'Amount Type', type: 'select', options: ['Incremented', 'Decremented'], initial: 'Incremented' },
      { key: 'Amount', label: 'Amount', type: 'number', required: true }, describe, attach],
    upload: uploadSpec('salary-changes', 'Upload Employee Salary Changes Excel', (r) => {
      const decrease = Number(num(r.Decremented)) > 0
      return { Title: r.Title, Date: toIso(r.Date), EffectiveDate: toIso(r['Effective Date'] || r.EffectiveDate || r.Date), ChangeType: r.ChangeType || 'Amount', AmountType: decrease ? 'Decremented' : 'Incremented', Amount: decrease ? num(r.Decremented) : num(r.Incremented), Description: r.Description }
    }),
  },
  {
    id: 'pfWithdrawal', screen: 'pf-withdrawal', title: 'PF Withdrawal', addLabel: 'Apply for PF Withdrawal', addTitle: 'Add PF Withdrawal', reportHref: '/reports/pfledger',
    filters: basics('PF Withdrawal Title', [yearOf('Date'), monthOf('Date'), statusOf(...REQUEST_STATUSES), { ...requestType }, { ...flag }]),
    columns: [{ label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Title', text: v('Title') }, { label: 'Date', text: vDate('Date') }, { label: 'Amount', text: amountOf() }],
    withEmployee: true, side: 'payroll',
    form: [{ key: 'Title', label: 'Title', required: true }, today(), { key: 'Amount', label: 'Amount', type: 'number', required: true }, describe],
  },
  {
    id: 'HoldSalary', screen: 'hold-salary', title: 'Hold Salary Request', addLabel: 'Add New Request', addTitle: 'Add Hold Salary Request', reportHref: '/reports/payrollsummary',
    filters: scopeFilters({ ...employeeFilter }, statusOf(...REQUEST_STATUSES), { ...requestType }, { ...flag }, monthOf('FromDate'), yearOf('FromDate')),
    columns: [{ label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Date', text: vDate('FromDate') }, { label: 'Salary Status', text: () => 'Hold' }],
    withEmployee: true,
    form: [today('FromDate', 'From Date'), describe],
  },
  {
    id: 'gratuitywithdrawal', screen: 'gratuity-withdrawal', title: 'Gratuity Withdrawal', addLabel: 'Apply for Gratuity Withdrawal', addTitle: 'Add Gratuity Withdrawal', reportHref: '/reports/graduityledger',
    filters: basics('Gratuity Withdrawal Title', [yearOf('Date'), monthOf('Date'), statusOf(...REQUEST_STATUSES), { ...requestType }, { ...flag }]),
    columns: [{ label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Title', text: v('Title') }, { label: 'Date', text: vDate('Date') }, { label: 'Amount', text: amountOf() }],
    withEmployee: true, side: 'payroll',
    form: [{ key: 'Title', label: 'Title', required: true }, today(), { key: 'Amount', label: 'Amount', type: 'number', required: true }, describe],
  },
)

/** Screens shown in Payroll Approvals (Request Type filter). */
export const PAYROLL_REQUESTS: [string, string][] = [
  ['AdvanceSalary', 'Advance Salary'], ['OvertimeRequest', 'Overtime'], ['Allowance', 'Allowance'], ['Deduction', 'Deduction'], ['Reimbursement', 'Reimbursement'],
  ['Bonus', 'Bonus'], ['Commission', 'Commission'], ['salaryChanges', 'Salary Changes'], ['loanRequest', 'Loan'], ['loanAdjustment', 'Loan Adjustment'],
  ['leaveEncashment', 'Leave Encashment'], ['taxAdjustment', 'Tax Adjustment'], ['pfWithdrawal', 'PF Withdrawal'], ['HoldSalary', 'Hold Salary'], ['gratuitywithdrawal', 'Gratuity Withdrawal'],
]

// ---- Employee Separation (screenshots 1305-1315) --------------------------------------------------------------------

const EXIT_TYPES = ['Resignation', 'Termination', 'Employee Did Not Join']
const stateOf = (key: string) => (d: RequestData) => String(d[key] ?? '--')

SPECS.push(
  {
    id: 'EmployeeExit', screen: 'employee-exit', title: 'Employee Exit', addLabel: 'Apply for Employee Exit', addTitle: 'Add Employee Exit', noStatus: true, reportHref: '/reports/employeeClearance',
    filters: scopeFilters({ ...employeeFilter }, codeFilter,
      { key: 'exitType', label: 'Exit Type', type: 'select', options: EXIT_TYPES, all: 'ALL', match: equals('ExitType') },
      { key: 'eyear', label: 'Year', type: 'select', options: YEARS, all: 'ALL', match: (row, value) => (toIso(row.data.values?.LeavingDate) || '').startsWith(value) },
      { key: 'emonth', label: 'Month', type: 'select', options: MONTH_NAMES, all: 'ALL', match: (row, value) => (toIso(row.data.values?.LeavingDate) || '').slice(5, 7) === String(MONTH_NAMES.indexOf(value) + 1).padStart(2, '0') },
      { ...statusOf(...REQUEST_STATUSES), all: 'ALL' }, { ...requestType }, { ...flag }),
    columns: [
      { label: 'Employee', text: who }, { label: 'Employee Details', kv: details },
      { label: 'Exit Details', kv: (d) => [['Exit Type', d.values?.ExitType || '--'], ['Separation Reason', d.values?.ResignReason || d.values?.TerminationReason || '--'], ['Leaving Date', displayDate(d.values?.LeavingDate) || '--'], ['Reason', d.values?.Reason || '--']] },
      { label: 'Rehire', kv: (d) => { const policy = d.policy as { rehire?: string; cooling?: string; rehireAfter?: string; noticeDeduction?: boolean } | undefined; return policy ? [['Eligible for Rehire', policy.rehire || '--'], ['Cooling Off', policy.cooling || '--'], ['Can Rejoin From', policy.rehireAfter ? displayDate(policy.rehireAfter) : policy.rehire === 'No' ? 'Never' : '--'], ['Notice Deduction', policy.noticeDeduction ? 'Yes' : 'No']] : [['Eligible for Rehire', d.values?.RehireEligible || '--']] } },
      { label: 'Clearance', text: stateOf('clearance') }, { label: 'Exit Interview', text: stateOf('interview') },
      { label: 'Inactivate Employee After Fnf', text: (d) => d.values?.InactivateAfterFnf ?? '--' },
    ],
    withEmployee: true,
    form: [
      { key: 'ExitType', label: 'Exit Type', type: 'select', options: EXIT_TYPES, required: true },
      { key: 'ResignReason', label: 'Separation Reason (Voluntary)', type: 'select', options: { constant: 'resign-type', category: 'Voluntary' }, required: true, showWhen: { key: 'ExitType', values: ['Resignation'] } },
      { key: 'TerminationReason', label: 'Separation Reason (Involuntary)', type: 'select', options: { constant: 'resign-type', category: 'Involuntary' }, required: true, showWhen: { key: 'ExitType', values: ['Termination'] } },
      { key: 'NoticeStatus', label: 'Notice Period', type: 'select', options: ['Served', 'Waived Off', 'Not Served'], initial: 'Served', required: true, showWhen: { key: 'ExitType', values: ['Resignation'] } },
      { key: 'ResignationDate', label: 'Resignation / Notice Date', type: 'date', initial: 'today', showWhen: { key: 'ExitType', values: ['Resignation'] } },
      { key: 'LeavingDate', label: 'Leaving Date (Last Working Date)', type: 'date', initial: 'today', required: true },
      { key: 'IsClearance', label: 'IsClearance', type: 'select', options: ['No', 'Yes'], initial: 'No' },
      { key: 'ClearanceTemplate', label: 'Clearance Template', type: 'select', options: { records: 'catalog-clearance-template' }, required: true, showWhen: { key: 'IsClearance', values: ['Yes'] } },
      { key: 'ExitInterview', label: 'Exit Interview', type: 'select', options: ['No', 'Yes'], initial: 'No' },
      { key: 'InactivateAfterFnf', label: 'Inactivate Employee After Fnf', type: 'select', options: ['Yes', 'No'], initial: 'Yes' },
      { key: 'RestrictUserOnLogin', label: 'Restrict User On Login', type: 'select', options: ['No', 'Yes'], initial: 'No' },
      { key: 'RehireEligible', label: 'Eligible for Rehire', type: 'select', options: ['Yes', 'No', 'Needs HR Approval'], initial: 'Yes', showWhen: { key: 'ExitType', values: ['Employee Did Not Join'] } },
      { key: 'Policy', label: 'What this reason means', type: 'policy' },
      { key: 'Reason', label: 'Reason', type: 'textarea', required: true },
      { key: 'Attachment', label: 'Upload Attachment', type: 'file' },
    ],
    upload: uploadSpec('employee-exit', 'Upload Employee Exit Excel', (r) => ({
      ExitType: r.ExitType || 'Resignation', ResignReason: r.ResignReason, TerminationReason: r.TerminationReason || r.ResignReason, NoticeStatus: r.NoticeStatus || 'Served', ResignationDate: toIso(r.ResignationDate), LeavingDate: toIso(r.LeavingDate), IsClearance: 'No', ExitInterview: 'No',
      InactivateAfterFnf: yesNo(r.InactiveEmployeeAfterFnf, 'Yes'), RestrictUserOnLogin: yesNo(r.RestrictUseronLogin), Reason: r.Reason,
    })),
  },
  {
    id: 'ClearanceApproval', screen: 'clearance', title: 'Employee Clearance', addLabel: '', addTitle: '',
    filters: scopeFilters({ ...employeeFilter }, codeFilter, nameFilter, { ...action, all: 'ALL' }, { ...flag }),
    columns: [{ label: 'Employee', text: who }, { label: 'Employee Details', kv: details }],
  },
)

/** Extra columns of the Clearance inbox. */
export const clearanceColumns = [
  { label: 'Exit Details', cell: (row: RequestRow) => `${row.data.values?.ExitType ?? '--'} · ${displayDate(row.data.values?.LeavingDate) || '--'}` },
  { label: 'Clearance', cell: (row: RequestRow) => String(row.data.template || '--') },
]

export const specFor = (id: string) => SPECS.find((spec) => spec.id === id)

export const approvalLabel = (data: RequestData) => {
  if (!data.approvals.length) return data.status === 'Pending' ? 'Level 1: Pending' : data.status
  return data.approvals.map((step) => `${step.by}: ${step.status}${step.remark ? ` (${step.remark})` : ''}`).join(' | ')
}

// ---- Letters ---------------------------------------------------------------------------------------------------------

export const REQUESTABLE_LETTERS = ['Letter of Employment', 'Bank Letter', 'Salary Certificate', 'Visa Letter']

SPECS.push({
  id: 'LetterRequest', screen: 'letter-request', title: 'Letter Request', addLabel: 'Request a Letter', addTitle: 'Request a Letter',
  filters: scopeFilters({ ...employeeFilter },
    { key: 'letterType', label: 'Letter', type: 'select', options: REQUESTABLE_LETTERS, all: '--ALL--', match: equals('LetterType') },
    statusOf(...REQUEST_STATUSES), { ...requestType }, { ...flag }),
  columns: [
    { label: 'Employee', text: who }, { label: 'Employee Details', kv: details }, { label: 'Letter', text: v('LetterType') },
    { label: 'Details', kv: (d) => [['Addressed To', d.values?.AddressedTo || '--'], ['Purpose', d.values?.Purpose || '--']] },
  ],
  withEmployee: true,
  form: [
    { key: 'LetterType', label: 'Letter', type: 'select', options: REQUESTABLE_LETTERS, required: true },
    { key: 'AddressedTo', label: 'Addressed To (bank, embassy, organisation)', type: 'text' },
    { key: 'Purpose', label: 'Purpose', type: 'textarea', required: true },
  ],
})
