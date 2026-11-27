/** What each kind of user may open. The server enforces all of it; this only keeps the app from offering what it would refuse. */

export type Account = { role: string; permissions: string[]; employeeId?: string | null; allEntities?: boolean }

export const can = (account: Account | null, permission: string) => Boolean(account && (account.permissions.includes('*') || account.permissions.includes(permission)))

/** Deleting an employee: the Delete permission on employee records, and All Entities (the system administrator, or HR whose entities were not limited). */
export const canDeleteEmployee = (account: Account | null) => can(account, 'delete:employee') && account?.allEntities !== false

/** HR administrators and super admins decide requests of anyone and run the HR screens. */
export const isHr = (account: Account | null) => can(account, 'approve:request')

/** Finance: salary data and payslip approval without the rest of HR. */
export const isFinance = (account: Account | null) => !isHr(account) && can(account, 'approve:payroll')

/** The payroll screens Finance works in, besides the request forms every employee has. */
const FINANCE_PAYROLL = new Set(['PayslipApprovals', 'processSalaryDistribution', 'FundManagement'])

/** Screens an ordinary signed-in person (an employee, who may also be somebody's approver) can use, per module. */
const STAFF: Record<string, string[] | 'requests'> = {
  organization: ['announcement'],
  employee: ['employeeChange', 'EmployeeResignation', 'AdditionalInfoRequest', 'Suggestions', 'EmployeeApproval'],
  attendance: ['request', 'ExemptionRequest', 'worksheet', 'ShiftRequest', 'timeSheetApproval', 'shiftTransferApproval', 'ShiftTransferRequest'],
  leave: ['request', 'CompensationLeave', 'leaveApproval'],
  // separation: none. Employee Separation is not offered to the User role (2026-11-05); HR and logins given the permission keep it.
  letters: ['my', 'LetterRequest'], // the letter screens for HR (issue, register, approvals, templates) stay with HR
  helpdesk: ['raise', 'mine'],
  // payroll: none. The Payroll menu is not offered to the User role (2026-11-05); HR, Finance and logins given payroll permissions keep it.
}

const PAYROLL_REQUEST_IDS = new Set([
  'AdvanceSalary', 'leaveEncashment', 'OvertimeRequest', 'Allowance', 'taxAdjustment', 'Deduction', 'Bonus', 'Reimbursement', 'Commission', 'loanRequest',
  'loanAdjustment', 'salaryChanges', 'pfWithdrawal', 'HoldSalary', 'gratuitywithdrawal', 'PayrollApprovals',
])

/** The part of the system each menu works on (see the permission table on Employee > Employee Role). */
const MODULE_RESOURCE: Record<string, string> = {
  organization: 'record', employee: 'employee', recruitment: 'employee', attendance: 'attendance', leave: 'leave', payroll: 'payroll', reports: 'staffing',
  separation: 'request', letters: 'letter', helpdesk: 'ticket',
}

/** Somebody given a permission of their own (through their Role Template or on their own) for the HR side of a menu. Employees already read and write their own attendance, leave, requests and tickets, so there the HR side is Approve. */
const manages = (account: Account, module: string) => {
  const resource = MODULE_RESOURCE[module]
  if (!resource) return false
  const own = ['attendance', 'leave', 'request', 'ticket'].includes(resource)
  return can(account, `approve:${resource}`) && resource !== 'payroll' ? true : !own && can(account, `write:${resource}`)
}

/** The hidden developer login (every permission, and the Database screen that nobody else is offered). */
export const isDeveloper = (account: Account | null) => account?.role === 'system_developer'

export function canOpen(account: Account | null, module: string, section: string): boolean {
  if (!account) return false
  if (module === 'organization' && section === 'database') return isDeveloper(account)
  if (isHr(account)) return true
  if (module === 'employee' && section === 'EmployeeRole' && (can(account, 'read:access') || can(account, 'write:access'))) return true
  if (module !== 'reports' && manages(account, module)) return true
  if (module === 'reports') return isFinance(account)
  if (module === 'payroll' && isFinance(account) && FINANCE_PAYROLL.has(section)) return true
  const allowed = STAFF[module]
  if (!allowed) return false
  return allowed === 'requests' ? PAYROLL_REQUEST_IDS.has(section) : allowed.includes(section)
}

/** The System dashboard (RAM, CPU, the website): full access, or the hidden developer. */
export const canSeeSystem = (account: Account | null) => Boolean(account && (isDeveloper(account) || account.permissions.includes('*')))

/** Dashboard tabs: everyone has the ESS dashboard and the organogram; the rest are HR views; System is full access only. */
export const canOpenDashboard = (account: Account | null, tab: string) => tab === 'system' ? canSeeSystem(account) : tab === 'ess' || tab === 'organogram' || isHr(account) || (tab === 'payroll' && isFinance(account))

/** Finance reads the payroll reports; HR reads them all. */
export const canOpenReport = (account: Account | null, group: string) => isHr(account) || (isFinance(account) && group === 'payroll')

/** The first screen of a module the user may open, or null when the whole module is HR's. */
export function firstOpen(account: Account | null, module: string, ids: string[]): string | null {
  return ids.find((id) => canOpen(account, module, id)) ?? null
}
