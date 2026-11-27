import type { Employee } from '../types'
import { api } from './api'

export type Step = { by: string; status: string; at: string; remark?: string; level?: number }

/** One level of the approval chain resolved when the request was filed. */
export type RouteLevel = { level: number; title: string; employeeId: number | null; name: string }

/** One request. `snap` is the employee's details at the time of the request, `values` the submitted form. */
export type RequestData = {
  employeeId?: string
  employee?: string
  code?: string
  snap?: Record<string, string>
  values?: Record<string, string>
  payload?: Record<string, unknown>
  flag?: string
  status: string
  addedOn: string
  addedBy: string
  approvals: Step[]
  route?: RouteLevel[]
  level?: number
  [key: string]: unknown
}

/** `can_decide`, `final_on_approve`, `awaiting_me`, `can_edit`, `can_delete` and `can_cancel` are computed by the server for the signed-in user. */
export type RequestRow = {
  id: number; screen: string; data: RequestData; status: string; mine: boolean
  can_decide: boolean; final_on_approve: boolean; awaiting_me: boolean; can_delete: boolean; can_edit: boolean; can_cancel?: boolean
  /** "November 2026": the saved payroll that keeps an approved request from being deleted or cancelled. */
  held_by?: string
}

type Page = { items: RequestRow[]; total: number }

async function fetchRequests(screen: string, state: string): Promise<RequestRow[]> {
  const url = (page: number) => `/requests/${screen}?page=${page}&size=200${state ? `&state=${encodeURIComponent(state)}` : ''}`
  const first = await api<Page>(url(1))
  const rest = Math.ceil(first.total / 200) - 1
  const others = rest > 0 ? await Promise.all(Array.from({ length: rest }, (_, at) => api<Page>(url(at + 2)))) : []  // the other pages together, not one after the other
  return [...first.items, ...others.flatMap((page) => page.items)]
}

const running = new Map<string, Promise<RequestRow[]>>()

/** Every request of a screen (only those in `state` when given: the server filters). Callers asking for the same list while it is still loading share one load. */
export function listRequests(screen: string, state = ''): Promise<RequestRow[]> {
  const key = `${screen}|${state}`
  let load = running.get(key)
  if (!load) {
    load = fetchRequests(screen, state).finally(() => running.delete(key))
    running.set(key, load)
  }
  return load.then((rows) => [...rows])
}

/** File a request. `uploaded` marks a row of an Upload Excel sheet: the server approves it at once when the login may approve requests. */
export const submitRequest = (screen: string, data: Partial<RequestData> & Record<string, unknown>, options: { uploaded?: boolean } = {}) =>
  api<RequestRow>(`/requests/${screen}`, { method: 'POST', body: { data, uploaded: Boolean(options.uploaded) } })

export const updateRequest = (screen: string, id: number, data: Partial<RequestData> & Record<string, unknown>) =>
  api<RequestRow>(`/requests/${screen}/${id}`, { method: 'PUT', body: { data } })

export const decideRequest = (screen: string, id: number, decision: 'Approved' | 'Rejected' | 'Cancelled', remark = '') =>
  api<RequestRow>(`/requests/${screen}/${id}/decision`, { method: 'PATCH', body: { decision, remark } })

export const deleteRequest = (screen: string, id: number) =>
  api<void>(`/requests/${screen}/${id}`, { method: 'DELETE' })

export const flagRequest = (screen: string, id: number, flag: boolean) =>
  api<RequestRow>(`/requests/${screen}/${id}/flag`, { method: 'PATCH', body: { flag } })

/** The employee's organisational details, used for filters and the Details column. */
export function snapshot(employee: Employee): Record<string, string> {
  return {
    code: employee.code, punch: employee.punch, name: employee.name, username: employee.username, cnic: employee.cnic, emirates: employee.emirates === '--' ? '' : employee.emirates, country: employee.country, province: employee.province, city: employee.city,
    area: employee.area, vendor: employee.vendor, station: employee.station, department: employee.department, sub: employee.sub,
    group: employee.group, designation: employee.designation, division: employee.division, grade: employee.grade, reportsTo: employee.reportsTo,
    role: employee.role, accountStatus: employee.accountStatus, mAtt: employee.mAtt ? 'Yes' : 'No', wAtt: employee.wAtt ? 'Yes' : 'No', docs: employee.docs, joining: employee.joining,
  }
}

type EmployeeDetail = Record<string, unknown> & { id: number; profile?: Record<string, unknown> | null }

const BODY_KEYS = [
  'code', 'name', 'punch', 'cnic', 'emirates_id', 'username', 'account_status', 'employment_status', 'country', 'province', 'city', 'area', 'station',
  'department_id', 'sub_department', 'employee_group', 'designation', 'division', 'grade', 'joining_date', 'vendor', 'role_name', 'manual_attendance',
  'web_attendance', 'reports_to', 'birthday', 'anniversary',
]

/** Reads the employee, applies the changes and saves it. Profile keys given here are merged into the stored profile by the API. */
export async function patchEmployee(id: string | number, changes: Record<string, unknown>, profile?: Record<string, unknown>): Promise<void> {
  const current = await api<EmployeeDetail>(`/employees/${id}`)
  const body: Record<string, unknown> = {}
  BODY_KEYS.forEach((key) => { body[key] = current[key] })
  Object.entries(changes).forEach(([key, value]) => { body[key] = value })
  if (profile && Object.keys(profile).length) body.profile = profile
  await api(`/employees/${id}`, { method: 'PUT', body })
}

export async function departmentId(name: string): Promise<number | null> {
  if (!name) return null
  const list = await api<{ id: number; name: string }[]>('/departments')
  const found = list.find((item) => item.name === name)
  if (!found) throw new Error(`Department "${name}" does not exist.`)
  return found.id
}

const clean = (value: string | undefined) => (value ?? '').trim()

/** What approving a request changes in the system. Throws when it cannot be applied, so the request stays pending. */
export const EFFECTS: Record<string, (data: RequestData) => Promise<void>> = {
  'employee-transfer': async (data) => {
    const v = data.values ?? {}
    if (!data.employeeId) throw new Error('The request has no employee.')
    const changes: Record<string, unknown> = {}
    const map: [string, string][] = [['country', 'Country'], ['province', 'Province'], ['city', 'City'], ['area', 'Area'], ['station', 'Station'], ['sub_department', 'SubDepartment'],
      ['employee_group', 'EmployeeGroup'], ['division', 'Division'], ['grade', 'Grade'], ['vendor', 'Vendor'], ['reports_to', 'EmployeeReportsTo']]
    map.forEach(([field, key]) => { if (clean(v[key])) changes[field] = clean(v[key]) })
    if (v.Type === 'Transition') {  // a promotion, demotion or correction may also change the codes and the designation
      if (clean(v.EmployeeCode)) changes.code = clean(v.EmployeeCode)
      if (clean(v.PunchCode)) changes.punch = clean(v.PunchCode)
      if (clean(v.Designation)) changes.designation = clean(v.Designation)
    }
    if (clean(v.Department)) changes.department_id = await departmentId(clean(v.Department))
    await patchEmployee(data.employeeId, changes, clean(v.CostCenter) ? { CostCenter: clean(v.CostCenter) } : undefined)
  },
  'employee-resignation': async (data) => {
    const v = data.values ?? {}
    if (!data.employeeId) throw new Error('The request has no employee.')
    await patchEmployee(data.employeeId, { employment_status: 'Notice Period' }, {
      ResignDate: clean(v.ResignationDate), ResignReason: clean(v.ResignReason), LastWorkingDate: clean(v.LastWorkingDate),
    })
  },
  'employee-profile-request': async (data) => {
    if (!data.payload) throw new Error('The request has no employee details.')
    await api('/employees', { method: 'POST', body: data.payload })
  },
  'employee-info-request': async (data) => {
    const payload = data.payload as { changes?: Record<string, unknown>; profile?: Record<string, unknown> } | undefined
    if (!payload || !data.employeeId) throw new Error('The request has no employee details.')
    await patchEmployee(data.employeeId, payload.changes ?? {}, payload.profile)
  },
}
