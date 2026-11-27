import { api } from './api'
import { isoDate } from './dates'

export type Details = { country: string; province: string; city: string; area: string; vendor: string; station: string; department: string; sub: string; group: string }
export type Page<T> = { items: T[]; total: number; page: number; size: number }

export type DayRow = {
  employee_id: number; code: string; name: string; details: Details; day: string; shift: string; schedule_in: string; schedule_out: string
  date_in: string | null; time_in: string; date_out: string | null; time_out: string; status: string; flags: string[]
}
export type ShiftRow = {
  employee_id: number; code: string; name: string; details: Details; day: string; schedule_shift: string; schedule_in: string; schedule_out: string
  shift: string; overridden: boolean
}
export type CloseRow = {
  employee_id: number; code: string; name: string; details: Details; total_days: number; scheduled_days: number; paid_days: string
  present: number; on_holiday: number; holidays: number; gazetted: number; special: number; absent: number; missing: number; irregular: number
  lwp: string; lwop: string; sandwich: number; club: number; penalties: string[]; total_deduction: string
  ot_weekday: string; ot_holiday: string; ot_gazetted: string; ot_special: string; ot_total: string
}
export type Schedule = {
  id: number | null; name: string; year: number; month: number; days: Record<string, string>; employees: number
  created_by: string; modified_by: string; created_at: string | null; updated_at: string | null
}
export type Repost = { id: number; from_day: string; to_day: string; employees: number; reposted_by: string; created_at: string }

/** Organisation filters shared by the attendance grids, sent as query parameters ("--ALL--" means none). */
export const ORG_KEYS: [key: string, label: string, employeeField: string][] = [
  ['country', 'Country', 'country'], ['province', 'Province', 'province'], ['city', 'City', 'city'], ['area', 'Area', 'area'],
  ['vendor', 'Vendor', 'vendor'], ['station', 'Station', 'station'], ['department', 'Department', 'department'],
  ['sub_department', 'Sub Department', 'sub'], ['employee_group', 'Employee Group', 'group'], ['employee', 'Employee', 'name'],
]

export const query = (params: Record<string, string | number | boolean | undefined>) =>
  Object.entries(params).filter(([, value]) => value !== undefined && value !== '' && value !== '--ALL--').map(([key, value]) => `${key}=${encodeURIComponent(String(value))}`).join('&')

export const DURATIONS = ['Today', 'Yesterday', 'This Week', 'Last Week', 'This Month', 'Last Month']

/** From/To for the Duration presets of the attendance grids (weeks start on Monday). */
export function presetRange(preset: string, today = new Date()): { from: string; to: string } {
  const day = new Date(today.getFullYear(), today.getMonth(), today.getDate())
  const shift = (base: Date, days: number) => { const next = new Date(base); next.setDate(base.getDate() + days); return next }
  const monday = shift(day, -((day.getDay() + 6) % 7))
  switch (preset) {
    case 'Yesterday': { const y = shift(day, -1); return { from: isoDate(y), to: isoDate(y) } }
    case 'This Week': return { from: isoDate(monday), to: isoDate(shift(monday, 6)) }
    case 'Last Week': return { from: isoDate(shift(monday, -7)), to: isoDate(shift(monday, -1)) }
    case 'This Month': return { from: isoDate(new Date(day.getFullYear(), day.getMonth(), 1)), to: isoDate(new Date(day.getFullYear(), day.getMonth() + 1, 0)) }
    case 'Last Month': return { from: isoDate(new Date(day.getFullYear(), day.getMonth() - 1, 1)), to: isoDate(new Date(day.getFullYear(), day.getMonth(), 0)) }
    default: return { from: isoDate(day), to: isoDate(day) }
  }
}

export const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
export const weekdayOf = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString('en-GB', { weekday: 'long' })
export const daysInMonth = (year: number, month: number) => new Date(year, month, 0).getDate()

/** Dates from..to as yyyy-mm-dd. */
export function dateList(from: string, to: string): string[] {
  const out: string[] = []
  const end = new Date(`${to}T00:00:00`)
  for (let at = new Date(`${from}T00:00:00`); at <= end && out.length < 62; at.setDate(at.getDate() + 1)) out.push(isoDate(at))
  return out
}

/** "07-Jun-2026" style header used by the register/shift templates. */
const SHORT_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
/** A header cell such as "01-Mar-26 ", "1-Mar-2026", "2026-03-01" or "01/03/2026" as yyyy-mm-dd ('' when it is not a day). */
export function headerDay(cell: string): string {
  const text = cell.trim()
  let match = /^(\d{4})-(\d{2})-(\d{2})/.exec(text)
  if (match) return `${match[1]}-${match[2]}-${match[3]}`
  match = /^(\d{1,2})[-/ ]([A-Za-z]{3})[A-Za-z]*[-/ ](\d{2,4})$/.exec(text)
  if (match) {
    const month = SHORT_MONTHS.findIndex((name) => name.toLowerCase() === match![2].toLowerCase())
    if (month < 0) return ''
    const year = match[3].length === 2 ? `20${match[3]}` : match[3]
    return `${year}-${String(month + 1).padStart(2, '0')}-${match[1].padStart(2, '0')}`
  }
  match = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(text)
  return match ? `${match[3]}-${match[2].padStart(2, '0')}-${match[1].padStart(2, '0')}` : ''
}

export const columnDate = (iso: string) => { const [year, month, day] = iso.split('-'); return `${day}-${SHORT_MONTHS[Number(month) - 1]}-${year}` }

/** The sign-in and sign-out the system holds for one day of one employee (own day for everybody, anyone's for HR). */
export type DayTimes = { date_in: string; time_in: string; date_out: string; time_out: string }
export const dayTimes = (employeeId: string | number, day: string) => api<DayTimes>(`/attendance/day-times?employee_id=${employeeId}&day=${day}`)
export const listDays = (params: string) => api<Page<DayRow>>(`/attendance/days?${params}`)
export const listShiftDays = (params: string) => api<Page<ShiftRow>>(`/attendance/shifts?${params}`)
export const listClose = (params: string) => api<Page<CloseRow>>(`/attendance/close?${params}`)
export const listReposts = () => api<Repost[]>('/attendance/reposts')
