export type IconName = string

export interface Employee {
  id: string
  code: string
  punch: string
  name: string
  cnic: string
  emirates: string
  username: string
  accountStatus: string
  employmentStatus: string
  country: string
  province: string
  city: string
  area: string
  station: string
  department: string
  sub: string
  group: string
  designation: string
  division: string
  grade: string
  joining: string
  vendor: string
  role: string
  mAtt: boolean
  wAtt: boolean
  addedOn: string
  addedBy: string
  modified: string
  modifiedBy?: string
  reportsTo: string
  watch: string
  docs: string
  assets: string
  region: string
  flag: string
  birthday: string
  anniversary: string
}

export interface AttendanceRequest {
  id: string
  code: string
  name: string
  dateLabel: string
  iso: string
  changeType: string
  status: string
  addedOn: string
  addedBy: string
  country: string
  province: string
  city: string
  area: string
  station: string
  vendor: string
  sub: string
  department: string
  group: string
  owner: 'me' | 'team' | string
  attendanceType: string
  flag: string
  dashboard: string
}

export interface LeaveRequest {
  id: string
  code: string
  name: string
  department: string
  designation: string
  leaveType: string
  from: string
  to: string
  reason: string
  status: string
  addedOn: string
  owner: 'me' | 'team' | string
}

export interface EmployeeFilters {
  country: string
  province: string
  city: string
  area: string
  vendor: string
  station: string
  department: string
  sub: string
  group: string
  designation: string
  division: string
  code: string
  name: string
  username: string
  status: string
  empStatus: string
  region: string
  docs: string
  assets: string
  role: string
  cnic: string
  emirates: string
  flag: string
  reportsTo: string
  watch: string
}

export interface AttendanceFilters {
  country: string
  province: string
  city: string
  area: string
  vendor: string
  station: string
  department: string
  sub: string
  group: string
  employee: string
  from: string
  to: string
  status: string
  code: string
  name: string
  requestType: string
  flag: string
  dashboard: string
  attendanceType: string
}

export interface LeaveFilters {
  country: string
  province: string
  city: string
  area: string
  vendor: string
  station: string
  department: string
  sub: string
  group: string
  employee: string
  leaveType: string
  status: string
  from: string
  to: string
  requestType: string
  flag: string
}

export type SettingField = [label: string, type: 'text' | 'select', seed: string | string[]]

export interface ListItem {
  id: string
  label: string
  icon: IconName
  kind: 'list'
  columns: string[]
  fields: string[]
  seed: string[][]
  actions: string[]
  tabs?: string[]
  reportHref?: string
}

export interface SettingsItem {
  id: string
  label: string
  icon: IconName
  kind: 'settings'
  blurb: string
  fields: SettingField[]
  actions?: string[]
  tabs?: string[]
}

export interface CustomItem {
  id: string
  label: string
  icon: IconName
  kind: 'custom'
}

export type MenuItem = ListItem | SettingsItem | CustomItem

export interface ReportGroup {
  id: string
  label: string
  icon: IconName
  children: { id: string; label: string; hidden?: boolean }[]
}


export interface Database {
  employees: Employee[]
  attendance: AttendanceRequest[]
  leaves: LeaveRequest[]
  logs: string[][]
  lastLogins: string[][]
  lists: Record<string, string[][]>
}

export type ModalState =
  | { type: 'attendance'; mode: 'request' | 'irregular' }
  | { type: 'leave' }
  | { type: 'payslip'; period: string; employeeId: string }
  | { type: 'choice' }
  | { type: 'company'; mode: 'add' | 'rename' }
  | { type: 'master'; listKey: string; title: string; fields: string[]; edit?: { index: number; cells: string[] } }
  | { type: 'view'; title: string; rows: [string, string][] }
  | { type: 'payslip-item' }
  | { type: 'tax' }
  | null

export interface ToastState {
  message: string
  kind: 'ok' | 'warn' | 'bad'
}

