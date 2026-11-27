// Organization > Project, Task, Month Close, Day Close and Geo-Location Restriction, shaped like the original screens:
// a filter card above a list whose rows can be added, edited and deleted (see CatalogTable).
import { todayIso } from '../lib/dates'
import type { ConstantDef, ConstFilter } from './constants'

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const thisYear = new Date().getFullYear()
const YEARS = Array.from({ length: 7 }, (_, index) => String(thisYear - 3 + index))
const PAYSLIP_PERIODS = ['Monthly Payslip', 'Weekly Payslip', 'Bi-Weekly Payslip', 'Daily Payslip']
const MODES = ['Open', 'Closed']

/** The employee-scope boxes the original shows on every employee-bound list. */
const scope = (...keys: string[]): ConstFilter[] => keys.map((key) => ({
  country: { key: 'country', label: 'Country' }, province: { key: 'province', label: 'Province' }, city: { key: 'city', label: 'City' }, area: { key: 'area', label: 'Area' },
  vendor: { key: 'vendor', label: 'Vendor' }, station: { key: 'station', label: 'Station' }, department: { key: 'department', label: 'Department' }, sub: { key: 'sub', label: 'Sub Department' },
  group: { key: 'group', label: 'Employee Group' }, employee: { key: 'employee', label: 'Employee' }, code: { key: 'code', label: 'Employee Code' }, inactive: { key: 'inactive', label: 'In-Active Employees' },
}[key] as ConstFilter))
const SCOPE_ALL = scope('country', 'province', 'city', 'area', 'vendor', 'station', 'department', 'sub', 'group')

const BULK = ['country', 'province', 'city', 'area', 'vendor', 'station', 'department', 'sub', 'group']
const TASK_MODES = ['Open', 'Close']

export const projectCatalog: ConstantDef = {
  id: 'project', screen: 'project', label: 'Project', title: 'Project', modalTitle: 'Project Details', add: 'Add New Project', active: true, actionLabel: 'Action', dateField: 'startDate', page: true,
  fields: [
    { key: 'name', label: 'Project Name', required: true, placeholder: 'Project Name' },
    { key: 'budget', label: 'Budget', type: 'number', defaultValue: '0.00' },
    { key: 'startDate', label: 'Start Date', type: 'date', required: true },
    { key: 'endDate', label: 'End Date', type: 'date' },
    { key: 'manager', label: 'Project Manager', type: 'select', employees: true },
    { key: 'coordinator', label: 'Project Coordinator', type: 'select', employees: true },
    { key: 'station', label: 'Station', type: 'select', scope: 'station', defaultValue: '--ALL--' },
    { key: 'department', label: 'Department', type: 'select', scope: 'department', defaultValue: '--ALL--' },
    { key: 'customer', label: 'Customer', type: 'select', from: 'client-customer' },
    { key: 'worksite', label: 'Worksite', placeholder: 'Worksite' },
    { key: 'description', label: 'Description', type: 'textarea', placeholder: 'Description' },
    { key: 'mode', label: 'Project Mode', type: 'select', options: MODES, defaultValue: 'Open' },
    { key: 'employees', label: "Project Employee's", type: 'rows', rowColumns: [{ key: 'employee', label: 'Employee', employees: true }, { key: 'rate', label: 'Hourly Rate', type: 'number' }] },
  ],
  columns: [
    { label: 'Project', field: 'name' }, { label: 'Customer', field: 'customer' }, { label: 'TimePeriod', detail: ['startDate', 'endDate'] }, { label: 'Budget', field: 'budget' },
    { label: 'Employee Count', count: 'employees' }, { label: 'Manager', field: 'manager' }, { label: 'Coordinator', field: 'coordinator' }, { label: 'Project Mode', field: 'mode' }, { label: 'Details', details: true },
  ],
  filters: [
    ...SCOPE_ALL, ...scope('employee'), { key: 'customer', label: 'Customer' }, { key: 'name', label: 'Project Name', kind: 'text' },
    { key: 'year', label: 'Year', kind: 'year' }, { key: 'month', label: 'Month', kind: 'month' }, { key: 'status', label: 'Status', kind: 'status', defaultValue: 'Active' },
    { key: 'manager', label: 'Project Manager' }, { key: 'coordinator', label: 'Project Coordinator' }, { key: 'mode', label: 'Project Mode', options: MODES, defaultValue: 'Open' }, { key: 'flag', label: 'Flag', kind: 'flag' },
  ],
}

export const taskCatalog: ConstantDef = {
  id: 'task', screen: 'Task', label: 'Task', title: 'Task', modalTitle: 'Task Details', add: 'Add New Task', active: true, actionLabel: 'Action', page: true,
  fields: [
    { key: 'name', label: 'Task Name', required: true, placeholder: 'Task Name' },
    { key: 'project', label: 'Project', type: 'select', from: 'project', required: true },
    { key: 'station', label: 'Station', type: 'select', scope: 'station', defaultValue: '--ALL--' },
    { key: 'department', label: 'Department', type: 'select', scope: 'department', defaultValue: '--ALL--' },
    { key: 'description', label: 'Description', type: 'textarea', placeholder: 'Description' },
    { key: 'mode', label: 'Task Mode', type: 'select', options: TASK_MODES, defaultValue: 'Open' },
    { key: 'employees', label: "Employee's Task Role", type: 'rows', rowColumns: [{ key: 'employee', label: 'Employee', employees: true }, { key: 'role', label: 'Include/Exclude', options: ['Include', 'Exclude'], defaultValue: 'Include' }, { key: 'lead', label: 'Task Lead', options: ['No', 'Yes'], defaultValue: 'No' }] },
  ],
  columns: [{ label: 'Task', field: 'name' }, { label: 'Project', field: 'project' }, { label: 'Team Leader', leaderOf: 'employees' }, { label: 'Task Mode', field: 'mode' }, { label: 'Details', details: true }],
  filters: [
    { key: 'project', label: 'Project' }, { key: 'name', label: 'Task Name', kind: 'text' }, { key: 'status', label: 'Status', kind: 'status', defaultValue: 'Active' },
    { key: 'mode', label: 'Task Mode', options: TASK_MODES, defaultValue: 'Open' }, { key: 'flag', label: 'Flag', kind: 'flag' },
  ],
}

export const monthCloseCatalog: ConstantDef = {
  id: 'month-close', screen: 'org-month-close', label: 'Month Close', title: 'Month Close', modalTitle: 'Month Close', add: 'Add Month Close', actionLabel: 'Action', page: true, bulk: BULK,
  fields: [
    { key: 'employee', label: 'Employee', type: 'select', employees: true, required: true },
    { key: 'period', label: 'Payslip Period', type: 'select', options: PAYSLIP_PERIODS, defaultValue: 'Monthly Payslip', required: true },
    { key: 'setup', label: 'Payroll Setup', type: 'select', from: 'payroll-setup' },
    { key: 'month', label: 'Payslip Month', type: 'select', options: MONTHS, defaultValue: MONTHS[new Date().getMonth()], required: true },
    { key: 'year', label: 'Year', type: 'select', options: YEARS, defaultValue: String(thisYear), required: true },
    { key: 'startDate', label: 'Start Date', type: 'date' },
    { key: 'endDate', label: 'End Date', type: 'date' },
  ],
  columns: [
    { label: 'Employee', field: 'employee' }, { label: 'Employee Details', person: true }, { label: 'Payslip Period', field: 'period' }, { label: 'Payroll Setup', field: 'setup' },
    { label: 'Payslip Dates', detail: ['startDate', 'endDate'] },
  ],
  filters: [
    ...SCOPE_ALL, { key: 'setup', label: 'Payroll Setup' }, ...scope('employee', 'inactive'),
    { key: 'period', label: 'Payslip Period', options: PAYSLIP_PERIODS, defaultValue: 'Monthly Payslip' }, { key: 'month', label: 'Payslip Month', options: MONTHS }, { key: 'year', label: 'Year', options: YEARS }, { key: 'flag', label: 'Flag', kind: 'flag' },
  ],
}

export const dayCloseCatalog: ConstantDef = {
  id: 'day-close', screen: 'org-day-close', label: 'Day Close', title: 'Day Close', modalTitle: 'Add Day Close', add: 'Add Day Close', actionLabel: 'Action', page: true, bulk: BULK,
  fields: [
    { key: 'employee', label: 'Employee', type: 'select', employees: true, required: true },
    { key: 'date', label: 'Day Close Date', type: 'date', required: true, defaultValue: todayIso() },
  ],
  columns: [{ label: 'Employee', field: 'employee' }, { label: 'Employee Details', person: true }, { label: 'Day Close Date', field: 'date' }],
  dateField: 'date',
  filters: [
    ...SCOPE_ALL, ...scope('employee'), { key: 'flag', label: 'Flag', kind: 'flag' },
    { key: 'from', label: 'Day Close Date From', field: 'date', kind: 'from' }, { key: 'to', label: 'Day Close Date To', field: 'date', kind: 'to' },
  ],
}

export const employeeGeoCatalog: ConstantDef = {
  id: 'employee-geo', screen: 'org-employee-geo', label: 'Geo-Location Restriction', title: 'Employee Geo-Location Restriction', add: 'Add Geo-Location', active: true, actionLabel: 'Action',
  fields: [
    { key: 'employee', label: 'Employee', type: 'select', employees: true, required: true },
    { key: 'login', label: 'Restrict For Login', type: 'select', options: ['No', 'Yes'], defaultValue: 'No' },
    { key: 'attendance', label: 'Restrict For Attendance', type: 'select', options: ['No', 'Yes'], defaultValue: 'No' },
    { key: 'ip', label: 'IP Address', placeholder: 'IP Address' },
    { key: 'mobile', label: 'Mobile Id For Attendance', placeholder: 'Mobile Id' },
    { key: 'location', label: 'Location', type: 'select', from: 'ip-location' },
  ],
  columns: [
    { label: 'Employee', field: 'employee' }, { label: 'Employee Details', person: true }, { label: 'Restriction', detail: ['login', 'attendance', 'ip'] },
    { label: 'Mobile Id For Attendance', field: 'mobile' }, { label: 'Location', field: 'location' },
  ],
  filters: [
    ...SCOPE_ALL, ...scope('employee', 'code'), { key: 'ip', label: 'IP Address', kind: 'text' }, { key: 'login', label: 'Restricted For Login', options: ['No', 'Yes'] },
    { key: 'attendance', label: 'Restricted For Attendance', options: ['No', 'Yes'] }, { key: 'flag', label: 'Flag', kind: 'flag' },
  ],
}

/** The places an employee can be restricted to (latitude, longitude and radius around a station). */
export const locationCatalog: ConstantDef = {
  id: 'ip-location', screen: 'ipRestriction', label: 'Locations', title: 'Locations', add: 'Add Location', actionLabel: 'Action', noStamps: true,
  fields: [
    { key: 'name', label: 'Location', required: true, placeholder: 'Location name' },
    { key: 'latitude', label: 'Latitude', required: true, placeholder: '24.8607' },
    { key: 'longitude', label: 'Longitude', required: true, placeholder: '67.0011' },
    { key: 'radius', label: 'Radius (meters)', required: true, placeholder: '150 m' },
    { key: 'station', label: 'Station', type: 'select', from: 'employee-station' },
  ],
  columns: [{ label: 'Location', field: 'name' }, { label: 'Latitude', field: 'latitude' }, { label: 'Longitude', field: 'longitude' }, { label: 'Radius', field: 'radius' }, { label: 'Station', field: 'station' }],
  filters: [{ key: 'name', label: 'Location', kind: 'text' }, { key: 'place', label: 'Station', field: 'station' }],
}

export const CUSTOM_FIELD_MODULES = ['Leave -> Leave Request', 'Employee -> Employee List', 'Employee -> Employee Profile Request', 'Recruitment -> Evaluation', 'Expense -> Expense Request', 'Expense -> Advance Expense Request']

export const customFieldCatalog: ConstantDef = {
  id: 'custom-field', screen: 'org-custom-field', label: 'Custom Fields', title: 'Custom Field', modalTitle: 'Custom Field Information', add: 'Add Custom Field', active: true, actionLabel: 'Action',
  fields: [
    { key: 'module', label: 'Module Name', type: 'select', options: CUSTOM_FIELD_MODULES, required: true, full: true },
    { key: 'name', label: 'Field Name', required: true, placeholder: 'Field Name' },
    { key: 'mandatory', label: 'Is Mandatory', type: 'switch', defaultValue: 'No' },
    { key: 'category', label: 'Field Category', type: 'select', options: ['General', 'Personal', 'Job', 'Contact'], required: true },
    { key: 'type', label: 'Field Type', type: 'select', options: ['TextBox', 'TextArea', 'DateTime', 'ListBox'], required: true },
    { key: 'replicate', label: 'Replicated To Profile Request', type: 'select', options: ['No', 'Yes'], defaultValue: 'No', hidden: true, showDefault: true },
  ],
  columns: [
    { label: 'Module', field: 'module' }, { label: 'Category', field: 'category' }, { label: 'Field Detail', detail: ['name', 'type', 'mandatory'] }, { label: 'Replicated To Profile Request', field: 'replicate', tick: true },
  ],
  filters: [
    { key: 'name', label: 'Field Name', kind: 'text' }, { key: 'category', label: 'Category', options: ['General', 'Personal', 'Job', 'Contact'] },
    { key: 'status', label: 'Status', kind: 'status', defaultValue: 'Active' }, { key: 'flag', label: 'Flag', kind: 'flag' }, { key: 'replicate', label: 'Replicate', options: ['Yes', 'No'] },
  ],
}

/** Biometric Device Settings > Manage Devices. */
export const biometricDeviceCatalog: ConstantDef = {
  id: 'biometric-device', screen: 'org-biometric-device', label: 'Manage Devices', title: 'Manage Devices', modalTitle: 'Device', add: 'Add Device', actionLabel: 'Action', noStamps: true, syncPath: '/attendance/devices/sync', statusPath: '/attendance/devices/status', timePath: '/attendance/devices/set-time',
  fields: [
    { key: 'ip', label: 'IP Address', required: true, placeholder: 'IP Address' },
    { key: 'port', label: 'Port #', type: 'number', required: true, placeholder: '4370' },
    { key: 'deviceType', label: 'Device Type', placeholder: '901' },
    { key: 'station', label: 'Station Name', type: 'select', from: 'employee-station' },
    { key: 'password', label: 'Device Password', secret: true },
    { key: 'lastSync', label: 'Last Sync Date', type: 'date' },
    { key: 'name', label: 'Device Name', placeholder: 'Head Office Gate' },
    { key: 'publicAddress', label: 'Public Address (host:port)', placeholder: '203.0.113.10:4370' },
  ],
  columns: [{ label: 'Device Name', field: 'name' }, { label: 'IP Address', field: 'ip' }, { label: 'Port #', field: 'port' }, { label: 'Public Address', field: 'publicAddress' }, { label: 'Device Type', field: 'deviceType' }, { label: 'Station Name', field: 'station' }, { label: 'Device Password', field: 'password' }, { label: 'Last Sync Date', field: 'lastSync' }],
}

/** Organization Settings > Email Domain Setting: the domains employee email addresses may use. */
export const emailDomainCatalog: ConstantDef = {
  id: 'email-domain', screen: 'org-email-domain', label: 'Email Domain Setting', title: 'Email Domain Setting', modalTitle: 'Email Domain', add: 'Add Email Domain', active: true, actionLabel: 'Action',
  fields: [
    { key: 'name', label: 'Email Domain', required: true, placeholder: 'Email Domain' },
    { key: 'numeric', label: 'Is Numeric', type: 'select', options: ['No', 'Yes'], defaultValue: 'No' },
  ],
  columns: [{ label: 'Email Domain', field: 'name' }, { label: 'Numeric', field: 'numeric', tick: true, cross: true }, { label: 'Active', active: true }],
  filters: [{ key: 'name', label: 'Email Domain', kind: 'text' }, { key: 'status', label: 'Status', kind: 'status', defaultValue: 'Active' }, { key: 'flag', label: 'Flag', kind: 'flag' }],
}

export const orgCatalogs = [emailDomainCatalog, biometricDeviceCatalog, customFieldCatalog, projectCatalog, taskCatalog, monthCloseCatalog, dayCloseCatalog, employeeGeoCatalog, locationCatalog]
export const orgCatalogById = (id: string) => orgCatalogs.find((item) => item.id === id)
