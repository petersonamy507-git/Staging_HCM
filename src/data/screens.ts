import type { ListItem, MenuItem, ReportGroup, SettingField, SettingsItem } from '../types'
import { reportDefs, reportGroupLabels } from './reports'
import workScreens from './workScreens.json'

type WorkSpec = {
  kind: 'list' | 'settings'
  actions?: string[]
  columns?: string[]
  rows?: string[][]
  tabs?: string[]
  reportHref?: string
  fields?: [string, string, string | string[]][]
}

const work = workScreens as unknown as Record<string, WorkSpec>

const RAW = `
Organization	System Logs	/systemLogs
Organization	Database	/database
Organization	Department	/department
Organization	Announcement	/announcement
Organization	Poll	/Poll
Organization	Gazetted Holidays	/gazettedHolidays
Organization	Geo-Location Restriction	/ipRestriction
Organization	Project	/project
Organization	Task	/Task
Organization	Month Close	/MonthClose
Organization	Day Close	/dayClose
Organization	Constant	/constant
Organization	Organization Settings	/OrganizationSetting
Organization	Custom Fields	/customFields
Organization	Company Settings	/companySettings
Organization	Positions and Headcount	/positions
Organization	Biometric Device Settings	/biometricDeviceSettings
Organization	Document Management	/documentManagement
Organization	Card Template	/IdCardTemplate
Organization	Email Domain Setting	/emailDomainSetting
Organization	Email Settings	/emailSettings
Employee	Employee List	/employee
Employee	Employee Profile Request	/EmployeeProfileRequest
Employee	Employee Transfer	/employeeTransfer
Employee	Employee Role	/EmployeeRole
Employee	Employee Info Request	/EmployeeInfoRequest
Employee	Employee Detail Change	/employeeChange
Employee	Employee Resignation	/EmployeeResignation
Employee	Additional Info Request	/AdditionalInfoRequest
Employee	Suggestions	/Suggestions
Employee	Employee Approvals	/EmployeeApproval
Employee	Data Quality	/DataQuality
Employee	Amend Employee Department	/AmmendEmployeeDepartment
Employee	Employee Info Approval Settings	/EmployeeInfoApprovalSettings
Employee	Employee Field Mandatory Settings	/EmployeeFieldMandatorySettings
Employee	Suggestion Category	/SuggestionCategory
Employee	General Employee Setting	/EmployeeSetting
Employee	Additional Info Settings	/AdditionalInfoSettings
Attendance	Attendance Request	/attendanceRequest
Attendance	Exemption Request	/ExemptionRequest
Attendance	Work Sheet	/worksheet
Attendance	Shift Request	/ShiftRequest
Attendance	Attendance Close	/attendanceClose
Attendance	Amend Attendance	/ammendAttendance
Attendance	Amend Employee Shift	/ammendEmployeeShift
Attendance	Attendance Approvals	/timeSheetApproval
Attendance	Shift Transfer Approval	/shiftTransferApproval
Attendance	Schedule	/schedule
Attendance	Shift Transfer Request	/ShiftTransferRequest
Attendance	Attendance Settings	/AttendanceSettings
Leave	Leave Request	/leaveRequest
Leave	Compensation Request	/CompensationLeave
Leave	Leave Approvals	/leaveApproval
Leave	Leave Settings	/LeaveSettings
Payroll	Payroll Setup	/PayrollSetup
Payroll	Salary Setup	/SalarySetup
Payroll	Process Payroll	/generatePayroll
Payroll	Payroll Approvals	/PayrollApprovals
Payroll	Payslip Approvals	/PayslipApprovals
Payroll	Advance Salary Request	/AdvanceSalary
Payroll	Leave Encashment Request	/leaveEncashment
Payroll	Overtime Request	/OvertimeRequest
Payroll	Allowance Request	/Allowance
Payroll	Tax Adjustment Request	/taxAdjustment
Payroll	Deduction Request	/Deduction
Payroll	Bonus Request	/Bonus
Payroll	Reimbursement Request	/Reimbursement
Payroll	Process Salary Distribution	/processSalaryDistribution
Payroll	Commission Request	/Commission
Payroll	Loan Request	/loanRequest
Payroll	Loan Adjustment Request	/loanAdjustment
Payroll	Profit Fund	/ProfitFund
Payroll	Fund Management	/FundManagement
Payroll	Salary Changes Request	/salaryChanges
Payroll	PF Withdrawal Request	/pfWithdrawal
Payroll	Hold Salary Request	/HoldSalary
Payroll	Gratuity Withdrawal	/gratuitywithdrawal
Payroll	Payroll Settings	/PayrollSettings
EmployeeSeparation	Employee Exit	/EmployeeExit
EmployeeSeparation	Final Settlement	/FinalSettlement
EmployeeSeparation	Employee Clearance	/ClearanceApproval
EmployeeSeparation	Exit Interview	/ExitInterview
EmployeeSeparation	E Separation Approvals	/EmpSeparationApprovals
EmployeeSeparation	E. Separation Settings	/EmployeeSeprationSettings
`.trim()

const MODULE_ICON: Record<string, string> = {
  Organization: 'settings',
  Employee: 'users',
  EmployeeSeparation: 'logout',
  Attendance: 'clock',
  Leave: 'calendar',
  Payroll: 'calc',
  Reports: 'chart',
}

const ID_ALIAS: Record<string, string> = {
  systemLogs: 'system-logs',
  employee: 'list',
  attendanceRequest: 'request',
  leaveRequest: 'request',
  PayrollSetup: 'setup',
}

type Row = { module: string; label: string; path: string; id: string }

function screenId(path: string) {
  const [route, query = ''] = path.split('?')
  const report = query.match(/reportType=([^&]+)/)
  if (report) return report[1]
  const name = route.replace(/^\//, '')
  return ID_ALIAS[name] ?? name
}

function isSettings(label: string) {
  return /setting|configuration|template|rule|close|constant|fiscal|quota|reason type|custom field|device|domain|exchange rate|loan type|opening|card template|mandatory|category/i.test(label)
}

const EMPLOYEE_CUSTOM = ['EmployeeProfileRequest', 'employeeTransfer', 'employeeChange', 'EmployeeRole', 'EmployeeInfoRequest', 'EmployeeResignation', 'AdditionalInfoRequest', 'Suggestions', 'EmployeeApproval', 'AmmendEmployeeDepartment', 'EmployeeInfoApprovalSettings', 'EmployeeFieldMandatorySettings', 'SuggestionCategory', 'EmployeeSetting', 'AdditionalInfoSettings', 'DataQuality']

const ATTENDANCE_CUSTOM = ['request', 'ExemptionRequest', 'worksheet', 'ShiftRequest', 'attendanceClose', 'ammendAttendance', 'ammendEmployeeShift', 'timeSheetApproval', 'shiftTransferApproval', 'schedule', 'ShiftTransferRequest', 'AttendanceSettings']
const LEAVE_CUSTOM = ['request', 'CompensationLeave', 'leaveApproval', 'LeaveSettings']

function isCustom(module: string, id: string) {
  return (module === 'Organization' && (id === 'system-logs' || id === 'database' || id === 'department' || id === 'announcement' || id === 'constant' || id === 'biometricDeviceSettings' || id === 'positions' || id === 'Poll' || id === 'gazettedHolidays' || id === 'OrganizationSetting' || id === 'customFields' || id === 'companySettings' || id === 'documentManagement' || id === 'IdCardTemplate' || id === 'emailDomainSetting' || id === 'emailSettings' || id === 'project' || id === 'Task' || id === 'MonthClose' || id === 'dayClose' || id === 'ipRestriction'))
    || (module === 'Employee' && (id === 'list' || EMPLOYEE_CUSTOM.includes(id)))
    || (module === 'Attendance' && ATTENDANCE_CUSTOM.includes(id))
    || (module === 'Leave' && LEAVE_CUSTOM.includes(id))
    || (module === 'Payroll')
    || (module === 'EmployeeSeparation')
}

function asFields(fields: WorkSpec['fields']): SettingField[] {
  return (fields ?? []).map(([label, type, seed]) => [label, type === 'select' ? 'select' : 'text', seed])
}

function listScreen(id: string, label: string, icon: string, spec?: WorkSpec): ListItem {
  const columns = spec?.columns ?? ['Name', 'Reference', 'Status', 'Updated']
  return {
    id,
    label,
    icon,
    kind: 'list',
    columns,
    fields: columns,
    seed: spec?.rows ?? [
      [label, '001', 'Active', '19-Oct-2026'],
      [`${label} draft`, '002', 'Pending', '01-Oct-2026'],
    ],
    actions: spec?.actions ?? ['Add'],
    tabs: spec?.tabs,
    reportHref: spec?.reportHref,
  }
}

function settingsScreen(id: string, label: string, icon: string, spec?: WorkSpec): SettingsItem {
  return {
    id,
    label,
    icon,
    kind: 'settings',
    blurb: '',
    fields: spec?.fields ? asFields(spec.fields) : [
      ['Name', 'text', label],
      ['Status', 'select', ['Active', 'Inactive']],
      ['Effective from', 'text', '01-Oct-2026'],
    ],
    actions: spec?.actions,
    tabs: spec?.tabs,
  }
}

const rows: Row[] = RAW.split('\n').map((line) => {
  const [module, label, path] = line.split('\t')
  return { module, label, path, id: screenId(path) }
})

function buildMenu(modules: string[], icon: string): MenuItem[] {
  const seen = new Set<string>()
  const items: MenuItem[] = []
  for (const row of rows) {
    if (!modules.includes(row.module) || row.path.includes('reportType=')) continue
    let id = row.id
    while (seen.has(id)) id = `${id}-2`
    seen.add(id)
    const rowIcon = MODULE_ICON[row.module] ?? icon
    const spec = work[row.path]
    if (isCustom(row.module, row.id)) items.push({ id, label: row.label, icon: rowIcon, kind: 'custom' })
    else if (spec?.kind === 'settings' || (!spec && isSettings(row.label))) items.push(settingsScreen(id, row.label, rowIcon, spec))
    else items.push(listScreen(id, row.label, rowIcon, spec))
  }
  return items
}

export const orgMenu = buildMenu(['Organization'], 'settings')
export const employeeMenu = buildMenu(['Employee'], 'users')
export const separationMenu = buildMenu(['EmployeeSeparation'], 'logout')
export const attendanceMenu = buildMenu(['Attendance'], 'clock')
export const leaveMenu = buildMenu(['Leave'], 'calendar')
export const payrollMenu = buildMenu(['Payroll'], 'calc')

export const lettersMenu: MenuItem[] = [
  { id: 'my', label: 'My Letters', icon: 'file', kind: 'custom' },
  { id: 'LetterRequest', label: 'Letter Request', icon: 'file', kind: 'custom' },
  { id: 'issue', label: 'Issue Letter', icon: 'file', kind: 'custom' },
  { id: 'register', label: 'Letters Register', icon: 'file', kind: 'custom' },
  { id: 'approval', label: 'Letter Approvals', icon: 'file', kind: 'custom' },
  { id: 'templates', label: 'Letter Templates', icon: 'file', kind: 'custom' },
]

export const helpdeskMenu: MenuItem[] = [
  { id: 'raise', label: 'Raise an Issue', icon: 'help', kind: 'custom' },
  { id: 'mine', label: 'My Issues', icon: 'help', kind: 'custom' },
  { id: 'all', label: 'All Issues', icon: 'help', kind: 'custom' },
]

export const recruitmentMenu: MenuItem[] = [
  { id: 'off', label: 'Recruitment', icon: 'factory', kind: 'custom' },
]

export const othersMenu: MenuItem[] = [
  { id: 'off', label: 'Others', icon: 'grid', kind: 'custom' },
]

const groupIcons = { hr: 'users', attendance: 'clock', leave: 'calendar', payroll: 'calc', separation: 'logout' } as const

export const reportGroups: ReportGroup[] = (Object.keys(groupIcons) as (keyof typeof groupIcons)[]).map((group) => ({
  id: group,
  label: reportGroupLabels[group],
  icon: groupIcons[group],
  children: reportDefs.filter((item) => item.group === group).map((item) => ({ id: item.id, label: item.label, hidden: item.hidden })),
}))
