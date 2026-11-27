import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import {
  db,
  defaultAttendanceFilters,
  defaultEmployeeFilters,
  defaultLeaveFilters,
} from '../data/catalog'
import { ApiError, api as request, apiAll, endSession, hasSession, sessionRemembered, startSession, trackLoading } from '../lib/api'
import { toNotification, type ApiNotification, type AppNotification } from '../lib/notifications'
import { todayIso } from '../lib/dates'
import { formatStamp } from '../lib/dates'
import type {
  AttendanceFilters,
  AttendanceRequest,
  Employee,
  EmployeeFilters,
  LeaveFilters,
  LeaveRequest,
  ModalState,
  ToastState,
} from '../types'


export type AppModel = {
  employees: Employee[]
  attendance: AttendanceRequest[]
  leaves: LeaveRequest[]
  lists: Record<string, string[][]>
  /** Server ids for each list's rows, in the same order as `lists`. */
  listIds: Record<string, number[]>
  chartEmployee: string
  viewerId: string
  sizes: Record<string, number>
  openFilters: Record<string, boolean>
  filters: {
    employee: EmployeeFilters
    attendance: AttendanceFilters
    leave: LeaveFilters
    logs: { employee: string; module: string; from: string; to: string }
  }
  logsApplied: boolean
  logsTab: 'data' | 'login' | 'exception'
  companies: string[]
  company: string
  schedule: { frequency: string; start: string; end: string }
  payslipItems: string[][]
  taxSlabs: string[][]
  selected: Record<string, Record<string, boolean>>
  bookmarks: Record<string, boolean>
  reportOpen: Record<string, boolean>
  listQuery: Record<string, string>
  settings: Record<string, Record<string, string>>
  notifications: AppNotification[]
  /** Unread count from the server (the list below holds only the latest few). */
  unreadCount: number
  /** A question waiting for an answer (see `confirm` and `promptText`). */
  ask: AskState | null
  modal: ModalState
  toast: ToastState | null
  search: string
  searchOpen: boolean
  userMenu: boolean
  notifOpen: boolean
  rowMenu: string | null
  /** `employeeId` is the employee record linked to the login (as the string id used in `employees`), if any. */
  account: { email: string; name: string; role: string; employeeId: string | null; permissions: string[]; allEntities: boolean } | null
  /** False while a saved sign-in token is being checked with the server. */
  ready: boolean
}

export type AskState = { kind: 'confirm' | 'prompt'; title: string; message: string; label?: string; confirmLabel?: string }

type ApiUser = { email: string; full_name: string; role: string; employee_id?: number | null; permissions?: string[]; all_entities?: boolean }
const toAccount = (user: ApiUser) => ({ email: user.email, name: user.full_name, role: user.role, employeeId: user.employee_id ? String(user.employee_id) : null, permissions: user.permissions ?? [], allEntities: user.all_entities !== false })

const initialState = (): AppModel => ({
  employees: db.employees.map((employee) => ({ ...employee })),
  attendance: db.attendance.map((row) => ({ ...row })),
  leaves: [],
  lists: {},
  listIds: {},
  chartEmployee: 'Hafeez Ur Rehman',
  viewerId: 'e-hafeez',
  sizes: { logs: 25 },
  openFilters: { employee: true, attendance: true, leave: true, logs: false },
  filters: {
    employee: { ...defaultEmployeeFilters },
    attendance: { ...defaultAttendanceFilters },
    leave: { ...defaultLeaveFilters },
    logs: { employee: '--ALL--', module: '--ALL--', from: '', to: '' },
  },
  logsApplied: false,
  logsTab: 'data',
  companies: ['The Apex Solutions'],
  company: 'The Apex Solutions',
  schedule: { frequency: 'Monthly', start: '26', end: '25' },
  payslipItems: [
    ['Basic Salary', 'Earning', '85,000'],
    ['House Rent', 'Earning', '34,000'],
    ['Medical', 'Earning', '8,500'],
    ['Income Tax', 'Deduction', 'Slab'],
    ['Provident Fund', 'Deduction', '8%'],
  ],
  taxSlabs: [
    ['0', '600,000', '0%'],
    ['600,001', '1,200,000', '1%'],
    ['1,200,001', '2,200,000', '11%'],
    ['2,200,001', '3,200,000', '23%'],
    ['3,200,001', '4,100,000', '30%'],
  ],
  selected: {},
  bookmarks: {},
  reportOpen: { attendance: true },
  listQuery: {},
  settings: {},
  notifications: [],
  unreadCount: 0,
  ask: null,
  modal: null,
  toast: null,
  search: '',
  searchOpen: false,
  userMenu: false,
  notifOpen: false,
  rowMenu: null,
  account: null,
  ready: !hasSession(),
})

type AppContextValue = AppModel & {
  patch: (partial: Partial<AppModel>) => void
  notify: (message: string, kind?: ToastState['kind']) => void
  closeMenus: () => void
  /** null = signed in; a string = the error; `mfa` = the password was right and a second step follows (the 6-digit code, or setting two-factor up first). */
  login: (email: string, password: string, remember?: boolean) => Promise<string | null | { mfa: 'code' | 'setup'; token: string }>
  /** Finishes a sign-in that went through the second step. */
  completeLogin: (token: string, remember: boolean) => Promise<string | null>
  changePassword: (current: string, next: string) => Promise<string | null>
  logout: () => void
  toggleFilters: (key: string) => void
  setPageSize: (key: string, size: number) => void
  applyEmployeeFilters: (values: Record<string, string>) => void
  applyAttendanceFilters: (values: Record<string, string>) => void
  applyLeaveFilters: (values: Record<string, string>) => void
  clearEmployeeFilters: () => void
  clearAttendanceFilters: () => void
  clearLeaveFilters: () => void
  applyLogFilters: (values: Record<string, string>) => void
  clearLogFilters: () => void
  setListQuery: (key: string, query: string) => void
  toggleBookmark: (id: string) => void
  toggleRow: (kind: string, id: string, on: boolean) => void
  toggleAll: (kind: string, ids: string[], on: boolean) => void
  openModal: (modal: ModalState) => void
  /** Asks yes/no in the app's own dialog (never the browser's); resolves true when confirmed. */
  confirm: (options: { title: string; message: string; confirmLabel?: string }) => Promise<boolean>
  /** Asks for one line of text; resolves to it, or null when cancelled. */
  promptText: (options: { title: string; label: string; confirmLabel?: string }) => Promise<string | null>
  answerAsk: (value: boolean | string | null) => void
  closeModal: () => void
  /** Re-reads every employee from the server (after the profile form, an import, ...). */
  reloadEmployees: () => Promise<void>
  /** Active/Inactive and Whitelist/Blacklist from the Employee List action menu. */
  setEmployeeFlags: (id: string, flags: { account_status?: 'Active' | 'Inactive'; watch?: 'Whitelist' | 'Blacklist' }) => Promise<void>
  /** Delete in the Employee List action menu (hidden everywhere, the rows stay); returns a message when the server refuses. */
  deleteEmployee: (id: string) => Promise<string | void>
  saveAttendance: (data: Record<string, string>) => void
  saveLeave: (data: Record<string, string>) => void
  removeRequest: (kind: 'attendance' | 'leave', id: string) => void
  /** `statusAt` is the index of the list's Status column (or -1) so the server can index it. */
  loadList: (key: string, statusAt?: number) => void
  addListRow: (key: string, cells: string[]) => void
  setListCell: (key: string, index: number, column: number, value: string) => void
  /** Saves every cell of an existing row (the Edit action). */
  replaceListRow: (key: string, index: number, cells: string[]) => void
  removeListRow: (key: string, index: number) => void
  loadSettings: (id: string) => void
  saveSettings: (id: string, values: Record<string, string>) => void
  saveSchedule: (frequency: string, start: string) => void
  setCompany: (name: string) => void
  saveCompany: (mode: string, name: string) => void
  removeCompany: () => void
  addPayslipItem: (row: string[]) => void
  removePayslipItem: (index: number) => void
  addTaxSlab: (row: string[]) => void
  toggleReportGroup: (id: string, shown?: boolean) => void
  markRead: (id: string) => void
  markAllRead: () => void
  refreshNotifications: () => Promise<void>
  download: (filename: string, rows: string[][]) => void
}

const AppContext = createContext<AppContextValue | null>(null)

export function useApp() {
  const value = useContext(AppContext)
  if (!value) throw new Error('useApp must be used inside AppProvider')
  return value
}

function endDay(start: string) {
  const day = Number(start)
  return String(day <= 1 ? 31 : day - 1)
}

function stamp() {
  return new Date().toLocaleString('en-GB', { hour12: true })
}

type ApiEmployee = {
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
  created_at: string
  updated_at: string
  created_by?: string
  modified_by?: string
  watch: string
  has_documents: boolean
  has_assets: boolean
}

const dash = (value: string) => value || '--'

const toEmployee = (row: ApiEmployee): Employee => ({
  id: String(row.id),
  code: row.code,
  punch: row.punch || row.code,
  name: row.name,
  cnic: dash(row.cnic),
  emirates: dash(row.emirates_id),
  username: row.username,
  accountStatus: row.account_status as Employee['accountStatus'],
  employmentStatus: row.employment_status,
  country: dash(row.country),
  province: dash(row.province),
  city: dash(row.city),
  area: dash(row.area),
  station: dash(row.station),
  department: row.department_name ?? '--',
  sub: dash(row.sub_department),
  group: dash(row.employee_group),
  designation: dash(row.designation),
  division: dash(row.division),
  grade: dash(row.grade),
  joining: dash(row.joining_date),
  vendor: dash(row.vendor),
  role: row.role_name,
  mAtt: row.manual_attendance,
  wAtt: row.web_attendance,
  addedOn: formatStamp(row.created_at),
  addedBy: row.created_by || '--',
  modified: row.updated_at !== row.created_at ? formatStamp(row.updated_at) : '--',
  modifiedBy: row.modified_by || '--',
  reportsTo: dash(row.reports_to),
  watch: row.watch,
  docs: row.has_documents ? 'Yes' : 'No',
  assets: row.has_assets ? 'Yes' : 'No',
  region: '--',
  flag: '--',
  birthday: row.birthday,
  anniversary: row.anniversary,
})

type ApiPage<T> = { items: T[]; total: number }

/** List keys look like "organization:gazettedHolidays"; the server stores rows under the screen part. */
const screenOf = (key: string) => key.split(':').slice(1).join(':')

export function AppProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AppModel>(initialState)
  const stateRef = useRef(state)
  stateRef.current = state
  const askResolve = useRef<((value: boolean | string | null) => void) | null>(null)
  const loadedLists = useRef(new Set<string>())
  const loadedSettings = useRef(new Set<string>())
  const statusColumns = useRef<Record<string, number>>({})
  const statusOf = (key: string, row: string[]) => {
    const at = statusColumns.current[key] ?? -1
    return at >= 0 ? String(row[at] ?? '') : ''
  }
  const patch = (partial: Partial<AppModel>) => setState((current) => ({ ...current, ...partial }))
  // Stable on purpose: screens load data in effects that list it as a dependency, and a new function each render made a failed load retry forever.
  const notify = useCallback((message: string, kind: ToastState['kind'] = 'ok') => setState((current) => ({ ...current, toast: { message, kind } })), [])

  useEffect(() => {
    if (!state.toast) return
    const timer = window.setTimeout(() => setState((current) => ({ ...current, toast: null })), 2600)
    return () => window.clearTimeout(timer)
  }, [state.toast])

  useEffect(() => {
    // Restore a sign-in by asking the server who the session cookie belongs to.
    if (hasSession()) {
      request<ApiUser>('/auth/me')
        .then((user) => setState((current) => ({ ...current, account: toAccount(user), ready: true })))
        .catch(() => { endSession(); setState((current) => ({ ...current, account: null, ready: true })) })
    }
    const expired = () => {
      loadedLists.current.clear()
      loadedSettings.current.clear()
      setState((current) => ({ ...current, account: null, lists: {}, listIds: {}, settings: {}, ready: true, modal: null, notifications: [], unreadCount: 0 }))
    }
    window.addEventListener('inoviohcm:unauthorized', expired)
    return () => window.removeEventListener('inoviohcm:unauthorized', expired)
  }, [])

  const loadEmployees = () => trackLoading((async () => {  // loading until the last page is in: a drop-down of employees says Loading meanwhile
    const all: Employee[] = []
    for (let page = 1; ; page += 1) {
      const result = await request<ApiPage<ApiEmployee>>(`/employees?page=${page}&size=200`)
      all.push(...result.items.map(toEmployee))
      if (all.length >= result.total || !result.items.length) break
    }
    setState((current) => ({ ...current, employees: all }))
  })())
  const accountEmail = state.account?.email
  const refreshNotifications = useCallback(async () => {
    try {
      const inbox = await request<{ items: ApiNotification[]; unread: number }>('/notifications?limit=30')
      const before = stateRef.current.unreadCount
      setState((current) => ({
        ...current, notifications: inbox.items.map(toNotification), unreadCount: inbox.unread,
        toast: inbox.unread > before && before >= 0 && current.notifications.length ? { message: `You have ${inbox.unread - before} new notification(s).`, kind: 'ok' } : current.toast,
      }))
    } catch {
      // The bell is a convenience; a failed refresh keeps what it already shows.
    }
  }, [])
  useEffect(() => {
    // The bell: fetch on sign-in, then every minute and whenever the tab comes back to the front.
    if (!accountEmail) return
    void refreshNotifications()
    // A fresh token every 20 minutes while the app is open, so the hour-long token never expires mid-work and signs the person out.
    let renewedAt = Date.now()
    const renew = () => { if (!hasSession()) return; renewedAt = Date.now(); request('/auth/refresh', { method: 'POST', body: { remember: sessionRemembered() } }).catch(() => undefined) }  // the answer sets a fresh session cookie
    const session = window.setInterval(() => { if (!document.hidden) renew() }, 20 * 60_000)
    const timer = window.setInterval(() => { if (!document.hidden) void refreshNotifications() }, 60_000)
    // A tab left in the background has its timers slowed down, so it renews the moment it is back in front if the last renewal is old.
    const onShow = () => { if (document.hidden) return; if (Date.now() - renewedAt > 10 * 60_000) renew(); void refreshNotifications() }
    document.addEventListener('visibilitychange', onShow)
    return () => { window.clearInterval(timer); window.clearInterval(session); document.removeEventListener('visibilitychange', onShow) }
  }, [accountEmail, refreshNotifications])
  useEffect(() => {
    // Once signed in, replace the built-in sample people with the employees stored in MySQL.
    if (!accountEmail) return
    loadEmployees().catch((error) => {
      setState((current) => ({ ...current, toast: { message: error instanceof ApiError ? error.message : 'Could not load employees.', kind: 'bad' } }))
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accountEmail])

  const api = useMemo<AppContextValue>(() => {
    const closeMenus = () => patch({ userMenu: false, notifOpen: false, searchOpen: false, rowMenu: null })
    return {
      ...state,
      patch,
      notify,
      closeMenus,
      login: async (email, password, remember = false) => {
        try {
          const result = await request<{ access_token: string; mfa_required?: boolean; mfa_setup_required?: boolean; mfa_token?: string }>('/auth/login', {
            method: 'POST',
            body: { email: email.trim().toLowerCase(), password, remember },
          })
          if (result.mfa_required || result.mfa_setup_required) return { mfa: result.mfa_required ? 'code' as const : 'setup' as const, token: result.mfa_token ?? '' }
          startSession(result.access_token, remember)
          const user = await request<ApiUser>('/auth/me')
          patch({ account: toAccount(user), userMenu: false, ready: true })
          return null
        } catch (error) {
          endSession()
          return error instanceof ApiError ? error.message : 'Sign in failed.'
        }
      },
      completeLogin: async (token, remember) => {
        try {
          startSession(token, remember)
          const user = await request<ApiUser>('/auth/me')
          patch({ account: toAccount(user), userMenu: false, ready: true })
          return null
        } catch (error) {
          endSession()
          return error instanceof ApiError ? error.message : 'Sign in failed.'
        }
      },
      changePassword: async (current, next) => {
        try {
          await request('/auth/change-password', { method: 'POST', body: { current_password: current, new_password: next } })
          return null
        } catch (error) {
          return error instanceof ApiError ? error.message : 'Password change failed.'
        }
      },
      logout: () => {
        if (hasSession()) request('/auth/logout', { method: 'POST' }).catch(() => undefined) // ends the session on the server (every token of the login stops working), clears the cookie and writes the Logout line of System Logs
        endSession()
        loadedLists.current.clear()
        loadedSettings.current.clear()
        patch({ account: null, lists: {}, listIds: {}, settings: {}, userMenu: false, modal: null, searchOpen: false, notifOpen: false, notifications: [], unreadCount: 0 })
      },
      toggleFilters: (key) => patch({ openFilters: { ...state.openFilters, [key]: state.openFilters[key] === false } }),
      setPageSize: (key, size) => patch({ sizes: { ...state.sizes, [key]: size } }),
      applyEmployeeFilters: (values) => patch({ filters: { ...state.filters, employee: { ...defaultEmployeeFilters, ...values } as EmployeeFilters } }),
      applyAttendanceFilters: (values) => patch({ filters: { ...state.filters, attendance: { ...defaultAttendanceFilters, ...values } as AttendanceFilters } }),
      applyLeaveFilters: (values) => patch({ filters: { ...state.filters, leave: { ...defaultLeaveFilters, ...values } as LeaveFilters } }),
      clearEmployeeFilters: () => patch({ filters: { ...state.filters, employee: { ...defaultEmployeeFilters } } }),
      clearAttendanceFilters: () => patch({ filters: { ...state.filters, attendance: { ...defaultAttendanceFilters } } }),
      clearLeaveFilters: () => patch({ filters: { ...state.filters, leave: { ...defaultLeaveFilters } } }),
      applyLogFilters: (values) => patch({
        logsApplied: true,
        filters: { ...state.filters, logs: { ...state.filters.logs, ...values } },
      }),
      clearLogFilters: () => patch({
        logsApplied: false,
        filters: { ...state.filters, logs: { employee: '--ALL--', module: '--ALL--', from: '', to: '' } },
      }),
      setListQuery: (key, query) => patch({ listQuery: { ...state.listQuery, [key]: query } }),
      toggleBookmark: (id) => patch({ bookmarks: { ...state.bookmarks, [id]: !state.bookmarks[id] } }),
      toggleRow: (kind, id, on) => patch({ selected: { ...state.selected, [kind]: { ...state.selected[kind], [id]: on } } }),
      toggleAll: (kind, ids, on) => {
        const next = { ...state.selected[kind] }
        ids.forEach((id) => { next[id] = on })
        patch({ selected: { ...state.selected, [kind]: next } })
      },
      openModal: (modal) => patch({ modal, rowMenu: null }),
      closeModal: () => patch({ modal: null }),
      reloadEmployees: loadEmployees,
      setEmployeeFlags: async (id, flags) => {
        patch({ rowMenu: null })
        try {
          const saved = await request<ApiEmployee>(`/employees/${id}/flags`, { method: 'PATCH', body: flags })
          const employee = toEmployee(saved)
          setState((latest) => ({ ...latest, employees: latest.employees.map((item) => (item.id === id ? { ...item, ...employee } : item)) }))
          notify(flags.watch ? `Employee ${flags.watch === 'Blacklist' ? 'blacklisted' : 'whitelisted'}.` : `Employee marked ${flags.account_status}.`)
        } catch (error) {
          notify(error instanceof ApiError ? error.message : 'Could not update the employee.', 'bad')
        }
      },
      deleteEmployee: async (id) => {
        try {
          await request<void>(`/employees/${id}`, { method: 'DELETE' })
          setState((latest) => ({ ...latest, employees: latest.employees.filter((item) => item.id !== id) }))
          notify('Employee deleted.')
        } catch (error) {
          return error instanceof ApiError ? error.message : 'Could not delete the employee.'
        }
      },
      saveAttendance: (data) => {
        const employee = state.employees.find((item) => item.name === data.employee) ?? state.employees[1]
        const date = data.date || todayIso()
        const row: AttendanceRequest = {
          id: `a-${Date.now()}`,
          code: employee.code,
          name: employee.name,
          dateLabel: date,
          iso: date,
          changeType: data.changeType,
          status: 'Pending',
          addedOn: stamp(),
          addedBy: 'Hafeez Ur Rehman',
          country: employee.country,
          province: employee.province,
          city: employee.city,
          area: employee.area,
          station: employee.station,
          vendor: employee.vendor,
          sub: employee.sub,
          department: employee.department,
          group: employee.group,
          owner: employee.id === 'e-hafeez' ? 'me' : 'team',
          attendanceType: data.mode === 'irregular' ? 'Irregular' : 'Manual',
          flag: '--',
          dashboard: 'No',
        }
        patch({
          modal: null,
          attendance: [row, ...state.attendance],
          filters: { ...state.filters, attendance: { ...state.filters.attendance, requestType: row.owner === 'me' ? 'My Requests' : 'All Requests' } },
        })
        notify('Attendance request submitted.')
      },
      saveLeave: (data) => {
        if (!data.from || !data.to) return notify('Choose both dates.', 'bad')
        const employee = state.employees.find((item) => item.name === data.employee) ?? state.employees[1]
        const row: LeaveRequest = {
          id: `l-${Date.now()}`,
          code: employee.code,
          name: employee.name,
          department: employee.department,
          designation: employee.designation,
          leaveType: data.leaveType,
          from: data.from,
          to: data.to,
          reason: data.reason || '—',
          status: 'Pending',
          addedOn: stamp(),
          owner: employee.id === 'e-hafeez' ? 'me' : 'team',
        }
        patch({
          modal: null,
          leaves: [row, ...state.leaves],
          filters: { ...state.filters, leave: { ...state.filters.leave, requestType: 'My Requests' } },
        })
        notify('Leave request submitted.')
      },
      removeRequest: (kind, id) => {
        if (kind === 'attendance') patch({ attendance: state.attendance.filter((row) => row.id !== id), rowMenu: null })
        else patch({ leaves: state.leaves.filter((row) => row.id !== id), rowMenu: null })
        notify('Request removed.')
      },
      loadList: (key, statusAt = -1) => {
        statusColumns.current[key] = statusAt
        if (loadedLists.current.has(key)) return
        loadedLists.current.add(key)
        apiAll<{ id: number; cells: unknown[] }>(`/records/${encodeURIComponent(screenOf(key))}`)
          .then((items) => setState((current) => ({
            ...current,
            lists: { ...current.lists, [key]: items.map((item) => item.cells.map(String)) },
            listIds: { ...current.listIds, [key]: items.map((item) => item.id) },
          })))
          .catch((error: unknown) => {
            loadedLists.current.delete(key)
            notify(error instanceof ApiError ? error.message : 'Could not load this list.', 'bad')
          })
      },
      addListRow: (key, cells) => {
        if (cells.every((cell) => !cell.trim())) return notify('Enter at least one value.', 'bad')
        const row = cells.map((cell) => cell.trim() || '--')
        request<{ id: number }>(`/records/${encodeURIComponent(screenOf(key))}`, { method: 'POST', body: { cells: row, status: statusOf(key, row) } })
          .then((saved) => {
            setState((current) => ({
              ...current,
              modal: null,
              lists: { ...current.lists, [key]: [...(current.lists[key] ?? []), row] },
              listIds: { ...current.listIds, [key]: [...(current.listIds[key] ?? []), saved.id] },
            }))
            notify('Saved.')
          })
          .catch((error: unknown) => notify(error instanceof ApiError ? error.message : 'Could not save.', 'bad'))
      },
      setListCell: (key, index, column, value) => {
        const rows = (stateRef.current.lists[key] ?? []).map((row, rowIndex) => (
          rowIndex === index ? row.map((cell, cellIndex) => (cellIndex === column ? value : cell)) : row
        ))
        const id = stateRef.current.listIds[key]?.[index]
        stateRef.current = { ...stateRef.current, lists: { ...stateRef.current.lists, [key]: rows } }
        setState((current) => ({ ...current, lists: { ...current.lists, [key]: rows }, rowMenu: null }))
        if (id === undefined) return
        request(`/records/${encodeURIComponent(screenOf(key))}/${id}`, { method: 'PUT', body: { cells: rows[index], status: statusOf(key, rows[index]) } })
          .catch((error: unknown) => {
            loadedLists.current.delete(key)
            notify(error instanceof ApiError ? error.message : 'Could not save the change.', 'bad')
          })
      },
      replaceListRow: (key, index, cells) => {
        if (cells.every((cell) => !cell.trim())) return notify('Enter at least one value.', 'bad')
        const id = stateRef.current.listIds[key]?.[index]
        if (id === undefined) return notify('This row is not saved yet.', 'bad')
        const row = cells.map((cell) => cell.trim() || '--')
        request(`/records/${encodeURIComponent(screenOf(key))}/${id}`, { method: 'PUT', body: { cells: row, status: statusOf(key, row) } })
          .then(() => {
            const rows = (stateRef.current.lists[key] ?? []).map((existing, rowIndex) => (rowIndex === index ? row : existing))
            stateRef.current = { ...stateRef.current, lists: { ...stateRef.current.lists, [key]: rows } }
            setState((current) => ({ ...current, modal: null, rowMenu: null, lists: { ...current.lists, [key]: rows } }))
            notify('Saved.')
          })
          .catch((error: unknown) => notify(error instanceof ApiError ? error.message : 'Could not save the change.', 'bad'))
      },
      removeListRow: (key, index) => {
        const id = stateRef.current.listIds[key]?.[index]
        if (id === undefined) return
        request(`/records/${encodeURIComponent(screenOf(key))}/${id}`, { method: 'DELETE' })
          .then(() => {
            setState((current) => ({
              ...current,
              rowMenu: null,
              lists: { ...current.lists, [key]: (current.lists[key] ?? []).filter((_, rowIndex) => rowIndex !== index) },
              listIds: { ...current.listIds, [key]: (current.listIds[key] ?? []).filter((_, rowIndex) => rowIndex !== index) },
            }))
            notify('Row removed.')
          })
          .catch((error: unknown) => notify(error instanceof ApiError ? error.message : 'Could not remove the row.', 'bad'))
      },
      loadSettings: (id) => {
        if (loadedSettings.current.has(id)) return
        loadedSettings.current.add(id)
        request<Record<string, string>>(`/settings/${encodeURIComponent(id)}`)
          .then((values) => setState((current) => ({ ...current, settings: { ...current.settings, [id]: values } })))
          .catch(() => setState((current) => ({ ...current, settings: { ...current.settings, [id]: {} } })))
      },
      saveSettings: (id, values) => {
        request<Record<string, string>>(`/settings/${encodeURIComponent(id)}`, { method: 'PUT', body: { values } })
          .then((saved) => {
            setState((current) => ({ ...current, settings: { ...current.settings, [id]: saved } }))
            notify('Saved.')
          })
          .catch((error: unknown) => notify(error instanceof ApiError ? error.message : 'Could not save the settings.', 'bad'))
      },
      saveSchedule: (frequency, start) => {
        patch({ schedule: { frequency, start, end: endDay(start) } })
        notify('Pay schedule saved.')
      },
      setCompany: (name) => patch({ company: name }),
      saveCompany: (mode, name) => {
        const trimmed = name.trim()
        if (!trimmed) return notify('Company name is required.', 'bad')
        if (mode === 'rename') {
          patch({
            modal: null,
            company: trimmed,
            companies: state.companies.map((company) => company === state.company ? trimmed : company),
          })
        } else {
          if (state.companies.includes(trimmed)) return notify('That company already exists.', 'bad')
          patch({ modal: null, company: trimmed, companies: [...state.companies, trimmed] })
        }
        notify('Company list updated.')
      },
      removeCompany: () => {
        if (state.companies.length === 1) return notify('Keep at least one company.', 'warn')
        const companies = state.companies.filter((name) => name !== state.company)
        patch({ companies, company: companies[0] })
        notify('Company removed.')
      },
      addPayslipItem: (row) => patch({ payslipItems: [...state.payslipItems, row], modal: null }),
      removePayslipItem: (index) => patch({ payslipItems: state.payslipItems.filter((_, itemIndex) => itemIndex !== index) }),
      addTaxSlab: (row) => patch({ taxSlabs: [...state.taxSlabs, row], modal: null }),
      toggleReportGroup: (id, shown) => patch({ reportOpen: { ...state.reportOpen, [id]: !(id in state.reportOpen ? state.reportOpen[id] : shown) } }),
      markRead: (id) => {
        const wasUnread = stateRef.current.notifications.find((item) => item.id === id)?.unread
        setState((current) => ({
          ...current,
          notifications: current.notifications.map((item) => (item.id === id ? { ...item, unread: false } : item)),
          unreadCount: wasUnread ? Math.max(0, current.unreadCount - 1) : current.unreadCount,
        }))
        request(`/notifications/${id}/read`, { method: 'POST' }).catch(() => undefined)
      },
      confirm: (options) => new Promise<boolean>((resolve) => {
        askResolve.current?.(false)
        askResolve.current = (value) => resolve(value === true)
        setState((current) => ({ ...current, ask: { kind: 'confirm', message: options.message, title: options.title, confirmLabel: options.confirmLabel } }))
      }),
      promptText: (options) => new Promise<string | null>((resolve) => {
        askResolve.current?.(null)
        askResolve.current = (value) => resolve(typeof value === 'string' ? value : null)
        setState((current) => ({ ...current, ask: { kind: 'prompt', message: '', title: options.title, label: options.label, confirmLabel: options.confirmLabel } }))
      }),
      answerAsk: (value) => {
        const done = askResolve.current
        askResolve.current = null
        setState((current) => ({ ...current, ask: null }))
        done?.(value)
      },
      markAllRead: () => {
        setState((current) => ({ ...current, notifications: current.notifications.map((item) => ({ ...item, unread: false })), unreadCount: 0 }))
        request('/notifications/read-all', { method: 'POST' }).catch(() => undefined)
      },
      refreshNotifications,
      download: (filename, rows) => {
        // A template is just its header row; any other export needs at least one data row.
        if (rows.length < 2 && !/template/i.test(filename)) return notify('Nothing to export for the current view.', 'warn')
        // Prefix values a spreadsheet would run as a formula; plain numbers, "-5" and "--" are left alone.
        const safe = (cell: unknown) => { const text = String(cell ?? ''); return /^[=+@\t\r]/.test(text) || /^-(?![\d.,]+$|-*$)/.test(text) ? `'${text}` : text }
        const csv = rows.map((row) => row.map((cell) => `"${safe(cell).replaceAll('"', '""')}"`).join(',')).join('\n')
        const link = document.createElement('a')
        link.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
        link.download = filename
        link.click()
        URL.revokeObjectURL(link.href)
        notify('CSV downloaded.')
      },
    }
  }, [state])

  return <AppContext.Provider value={api}>{children}</AppContext.Provider>
}
