import {
  attendanceMenu,
  employeeMenu,
  helpdeskMenu,
  leaveMenu,
  lettersMenu,
  orgMenu,
  othersMenu,
  payrollMenu,
  recruitmentMenu,
  reportGroups,
  separationMenu,
} from './screens'

export { reportGroups }

export const payrollInner = [
  { id: 'pay-schedule', label: 'Pay Schedule' },
  { id: 'payroll-option', label: 'Payroll Option' },
  { id: 'payslip-items', label: 'Payslip Items' },
  { id: 'tax-rules', label: 'Tax Rules' },
  { id: 'salary-setting', label: 'Salary Setting' },
  { id: 'overtime', label: 'Overtime' },
  { id: 'auto-deductions', label: 'Auto Deductions' },
  { id: 'final-settlement', label: 'Final Settlement' },
  { id: 'vps', label: 'VPS Policy' },
  { id: 'pf', label: 'PF Policy' },
  { id: 'cash-bank', label: 'Cash & Bank Settings' },
]
import type {
  AttendanceFilters,
  AttendanceRequest,
  Database,
  Employee,
  EmployeeFilters,
  LeaveFilters,
  LeaveRequest,
  MenuItem,
} from '../types'

export const nav = [
  { id: 'dashboard', href: '/', label: 'DASHBOARD', icon: 'home', disabled: false },
  { id: 'organization', href: '/organization/system-logs', label: 'ORGANIZATION', icon: 'settings', disabled: false },
  { id: 'recruitment', href: '/recruitment/off', label: 'RECRUITMENT', icon: 'factory', disabled: true },
  { id: 'employee', href: '/employee/list', label: 'EMPLOYEE', icon: 'users', disabled: false },
  { id: 'attendance', href: '/attendance/request', label: 'ATTENDANCE', icon: 'clock', disabled: false },
  { id: 'leave', href: '/leave/request', label: 'LEAVE', icon: 'calendar', disabled: false },
  { id: 'payroll', href: '/payroll/setup', label: 'PAYROLL', icon: 'calc', disabled: false },
  { id: 'reports', href: '/reports/attendancedetail', label: 'REPORTS', icon: 'chart', disabled: false },
]

export const othersNav = [
  { id: 'performance', label: 'PERFORMANCE', disabled: true, href: '' },
  { id: 'letters', label: 'LETTERS', disabled: false, href: '/letters/my' },
  { id: 'expense', label: 'EXPENSE', disabled: true, href: '' },
  { id: 'scheduled-report', label: 'SCHEDULED REPORT', disabled: true, href: '' },
  { id: 'scheduled-alerts', label: 'SCHEDULED ALERTS', disabled: true, href: '' },
  { id: 'separation', label: 'EMPLOYEE SEPARATION', disabled: false, href: '/separation/EmployeeExit' },
  { id: 'help-desk', label: 'HELP DESK', disabled: false, href: '/helpdesk/raise' },
  { id: 'integrations', label: 'INTEGRATIONS', disabled: true, href: '' },
  { id: 'piece-work', label: 'PIECE WORK', disabled: true, href: '' },
  { id: 'budgeting', label: 'MAN POWER BUDGETING', disabled: true, href: '' },
  { id: 'travelling', label: 'EMPLOYEE TRAVELLING', disabled: true, href: '' },
  { id: 'desk', label: 'DESK MANAGEMENT', disabled: true, href: '' },
  { id: 'onboarding', label: 'EMPLOYEE ONBOARDING', disabled: true, href: '' },
  { id: 'training', label: 'TRAINING MANAGEMENT', disabled: true, href: '' },
  { id: 'email', label: 'EMAIL MANAGEMENT', disabled: true, href: '' },
  { id: 'assets', label: 'EMPLOYEE ASSETS', disabled: true, href: '' },
]

export const quickAccess = [
  { label: 'Resignation', href: '/employee/EmployeeResignation' },
  { label: 'Employee Transfer', href: '/employee/employeeTransfer' },
  { label: 'Overtime', href: '/payroll/OvertimeRequest' },
  { label: 'Loan', href: '/payroll/loanRequest' },
  { label: 'Advance Salary', href: '/payroll/AdvanceSalary' },
  { label: 'Salary Changes', href: '/payroll/salaryChanges' },
]

const ALL = '--ALL--'

export const defaultEmployeeFilters: EmployeeFilters = {
  country: ALL,
  province: ALL,
  city: ALL,
  area: ALL,
  vendor: ALL,
  station: ALL,
  department: ALL,
  sub: ALL,
  group: ALL,
  designation: ALL,
  division: ALL,
  code: '',
  name: '',
  username: '',
  status: 'Active',
  empStatus: 'ALL',
  region: ALL,
  docs: 'ALL',
  assets: 'ALL',
  role: ALL,
  cnic: '',
  emirates: '',
  flag: ALL,
  reportsTo: ALL,
  watch: 'Whitelist',
}

export const defaultAttendanceFilters: AttendanceFilters = {
  country: ALL,
  province: ALL,
  city: ALL,
  area: ALL,
  vendor: ALL,
  station: ALL,
  department: ALL,
  sub: ALL,
  group: ALL,
  employee: ALL,
  from: '',
  to: '',
  status: ALL,
  code: '',
  name: '',
  requestType: 'My Requests',
  flag: ALL,
  dashboard: ALL,
  attendanceType: ALL,
}

export const defaultLeaveFilters: LeaveFilters = {
  country: ALL,
  province: ALL,
  city: ALL,
  area: ALL,
  vendor: ALL,
  station: ALL,
  department: ALL,
  sub: ALL,
  group: ALL,
  employee: ALL,
  leaveType: ALL,
  status: ALL,
  from: '',
  to: '',
  requestType: 'My Requests',
  flag: ALL,
}

/** Empty until the server answers: no sample people or records ship with the app. */
export const db: Database = {
  employees: [],
  attendance: [],
  leaves: [] as LeaveRequest[],
  logs: [],
  lastLogins: [],
  lists: {},
}

function isAll(value?: string) {
  return !value || value === '--ALL--' || value === 'ALL' || value === 'All'
}

function hasText(haystack: string, needle?: string) {
  if (!needle) return true
  return haystack.toLowerCase().includes(needle.trim().toLowerCase())
}

export function filterEmployees(list: Employee[], filters: EmployeeFilters) {
  return list.filter((employee) => {
    const checks: [keyof EmployeeFilters, string][] = [
      ['country', employee.country],
      ['province', employee.province],
      ['city', employee.city],
      ['area', employee.area],
      ['vendor', employee.vendor],
      ['station', employee.station],
      ['department', employee.department],
      ['sub', employee.sub],
      ['group', employee.group],
      ['designation', employee.designation],
      ['division', employee.division],
      ['region', employee.region],
      ['role', employee.role],
      ['reportsTo', employee.reportsTo],
      ['flag', employee.flag],
    ]
    for (const [key, value] of checks) {
      if (!isAll(filters[key]) && !String(filters[key]).split('|').includes(String(value))) return false  // several values can be picked: any of them
    }
    if (!isAll(filters.status) && employee.accountStatus !== filters.status) return false
    if (!isAll(filters.empStatus) && !String(filters.empStatus).split('|').includes(employee.employmentStatus)) return false
    if (!isAll(filters.docs) && employee.docs !== filters.docs) return false
    if (!isAll(filters.assets) && employee.assets !== filters.assets) return false
    if (filters.watch && filters.watch !== 'All' && employee.watch !== filters.watch) return false
    if (!hasText(employee.code, filters.code)) return false
    if (!hasText(employee.name, filters.name)) return false
    if (!hasText(employee.username, filters.username)) return false
    if (!hasText(employee.cnic, filters.cnic)) return false
    if (!hasText(employee.emirates, filters.emirates)) return false
    return true
  })
}

export function filterAttendance(list: AttendanceRequest[], filters: AttendanceFilters) {
  return list.filter((row) => {
    if (filters.requestType === 'My Requests' && row.owner !== 'me') return false
    if (filters.requestType === 'Team Requests' && row.owner !== 'team') return false
    const checks: (keyof AttendanceFilters & keyof AttendanceRequest)[] = ['country', 'province', 'city', 'area', 'vendor', 'station', 'department', 'sub', 'group', 'status', 'flag', 'dashboard', 'attendanceType']
    for (const key of checks) {
      if (!isAll(filters[key]) && row[key] !== filters[key]) return false
    }
    if (!isAll(filters.employee) && row.name !== filters.employee) return false
    if (!hasText(row.code, filters.code)) return false
    if (!hasText(row.name, filters.name)) return false
    if (filters.from && row.iso < filters.from) return false
    if (filters.to && row.iso > filters.to) return false
    return true
  })
}

export function filterLeaves(list: LeaveRequest[], filters: LeaveFilters) {
  return list.filter((row) => {
    if (filters.requestType === 'My Requests' && row.owner !== 'me') return false
    if (filters.requestType === 'Team Requests' && row.owner !== 'team') return false
    if (!isAll(filters.leaveType) && row.leaveType !== filters.leaveType) return false
    if (!isAll(filters.status) && row.status !== filters.status) return false
    if (!isAll(filters.employee) && row.name !== filters.employee) return false
    if (!isAll(filters.department) && row.department !== filters.department) return false
    if (filters.from && row.from < filters.from) return false
    if (filters.to && row.to > filters.to) return false
    return true
  })
}

export function distinct<T extends object>(list: T[], key: keyof T) {
  return [...new Set(list.map((item) => String(item[key] ?? '')).filter((value) => value && value !== '--'))]
}

export const moduleMenus = {
  organization: orgMenu,
  recruitment: recruitmentMenu,
  employee: employeeMenu,
  attendance: attendanceMenu,
  leave: leaveMenu,
  payroll: payrollMenu,
  others: othersMenu,
  separation: separationMenu,
  letters: lettersMenu,
  helpdesk: helpdeskMenu,
} as const

export type ModuleId = keyof typeof moduleMenus

export function findMenuItem(menu: MenuItem[], section: string) {
  return menu.find((item) => item.id === section) ?? null
}

export function reportById(id: string) {
  for (const group of reportGroups) {
    const child = group.children.find((item) => item.id === id)
    if (child) return { ...child, group: group.id }
  }
  return { id: 'attendancedetail', label: 'Attendance Detail', group: 'attendance' }
}

export function crumbFor(module: string, section: string) {
  const dash: Record<string, string> = {
    '': 'ESS Dashboard',
    ess: 'ESS Dashboard',
    attendance: 'Attendance Dashboard',
    payroll: 'Payroll Dashboard',
    matrix: 'Employee Matrix',
    '360': 'Employee Matrix',
    recruitment: 'Recruitment Dashboard',
    helpdesk: 'Help Desk',
    trend: 'Trend Analysis',
    organogram: 'Organogram',
    system: 'System',
  }
  if (module === 'dashboard') return dash[section] || 'Dashboard'
  if (module === 'reports') return reportById(section || 'attendancedetail').label
  const menu = moduleMenus[module as ModuleId]
  if (!menu) return 'Dashboard'
  return (findMenuItem(menu, section) || menu[0]).label
}

export function allLinks() {
  const links: { label: string; href: string; group: string }[] = [
    { label: 'ESS Dashboard', href: '/', group: 'Dashboard' },
    { label: 'Attendance Dashboard', href: '/dashboard/attendance', group: 'Dashboard' },
    { label: 'Payroll Dashboard', href: '/dashboard/payroll', group: 'Dashboard' },
    { label: 'Employee Matrix', href: '/dashboard/matrix', group: 'Dashboard' },
    { label: 'Recruitment Dashboard', href: '/dashboard/recruitment', group: 'Dashboard' },
    { label: 'Help Desk', href: '/dashboard/helpdesk', group: 'Dashboard' },
    { label: 'Trend Analysis', href: '/dashboard/trend', group: 'Dashboard' },
    { label: 'Organogram', href: '/dashboard/organogram', group: 'Dashboard' },
    { label: 'System Performance', href: '/dashboard/system', group: 'Dashboard' },
  ]
  for (const [module, menu] of Object.entries(moduleMenus)) {
    for (const item of menu) links.push({ label: item.label, href: `/${module}/${item.id}`, group: module })
  }
  for (const group of reportGroups) {
    for (const child of group.children.filter((item) => !item.hidden)) {
      links.push({ label: child.label, href: `/reports/${child.id}`, group: 'Reports' })
    }
  }
  return links
}

export function todayKey(date = new Date()) {
  return `${date.getMonth() + 1}-${date.getDate()}`
}

export function peopleCelebrating(kind: 'birthday' | 'anniversary', date = new Date()) {
  const key = todayKey(date)
  return db.employees.filter((employee) => employee[kind] === key || employee[kind] === 'today')
}

export function initialLists() {
  const lists: Record<string, string[][]> = {}
  for (const [module, menu] of Object.entries(moduleMenus)) {
    for (const item of menu) {
      if (item.kind === 'list') lists[`${module}:${item.id}`] = item.seed.map((row) => [...row])
    }
  }
  return lists
}
