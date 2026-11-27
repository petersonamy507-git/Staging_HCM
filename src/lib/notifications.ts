import { moduleMenus } from '../data/catalog'
import { PAYROLL_REQUESTS, SPECS } from '../data/requests'
import { formatStamp } from './dates'

/** One row of GET /notifications. */
export type ApiNotification = {
  id: number; title: string; body: string; kind: string; screen: string; ref_id: number | null; audience: 'approver' | 'requester'; is_read: boolean; created_at: string
}

export type AppNotification = { id: string; title: string; body: string; href: string; unread: boolean; when: string; kind: string }

// The approval pages (see CatalogPage): which request specs each one lists.
const ATTENDANCE_APPROVALS = new Set(['request', 'ExemptionRequest', 'worksheet', 'ShiftRequest', 'attendanceClose'])
const LEAVE_APPROVALS = new Set(['leave-request', 'CompensationLeave'])
const PAYROLL_APPROVALS = new Set(PAYROLL_REQUESTS.map(([id]) => id))

// Request specs whose id is not the id of their menu entry.
const OWN_ROUTE: Record<string, string> = { 'leave-request': '/leave/request' }

function ownRoute(specId: string): string {
  if (OWN_ROUTE[specId]) return OWN_ROUTE[specId]
  for (const [module, menu] of Object.entries(moduleMenus)) {
    if (menu.some((item) => item.id === specId)) return `/${module}/${specId}`
  }
  return '/'
}

function approverRoute(specId: string): string {
  if (ATTENDANCE_APPROVALS.has(specId)) return '/attendance/timeSheetApproval'
  if (specId === 'ShiftTransferRequest') return '/attendance/shiftTransferApproval'
  if (LEAVE_APPROVALS.has(specId)) return '/leave/leaveApproval'
  if (specId === 'ClearanceApproval') return '/separation/ClearanceApproval'
  if (specId === 'LetterRequest') return '/letters/approval'
  if (PAYROLL_APPROVALS.has(specId)) return '/payroll/PayrollApprovals'
  return '/employee/EmployeeApproval'
}

/** The page a notification opens: the approver's queue, the requester's own list, or the thing announced. */
export function hrefFor(item: ApiNotification): string {
  if (item.kind === 'announcement') return '/organization/announcement'
  if (item.kind === 'payslip') return '/'
  if (item.kind === 'letter') return item.title.includes('ready for') ? '/letters/register' : '/letters/my'
  if (item.kind === 'ticket') return item.title.startsWith('New issue') ? '/helpdesk/all' : '/helpdesk/mine'
  const spec = SPECS.find((candidate) => candidate.screen === item.screen)
  if (!spec) return '/'
  return item.audience === 'approver' ? approverRoute(spec.id) : ownRoute(spec.id)
}

export const toNotification = (item: ApiNotification): AppNotification => ({
  id: String(item.id), title: item.title, body: item.body, href: hrefFor(item), unread: !item.is_read, when: formatStamp(item.created_at), kind: item.kind,
})
