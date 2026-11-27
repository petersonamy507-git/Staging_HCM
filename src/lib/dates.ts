export function isoDate(date: Date) {
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${date.getFullYear()}-${month}-${day}`
}

/** Today as yyyy-mm-dd in the browser's own time zone (toISOString() would give the UTC day, which is yesterday early in the morning east of UTC). */
export const todayIso = () => isoDate(new Date())

/** yyyy-mm-dd plus (or minus) some days, by the calendar: no UTC conversion, so it never lands a day early. */
export function addDays(iso: string, days: number) {
  const [year, month, day] = iso.split('-').map(Number)
  return isoDate(new Date(year, month - 1, day + days))
}

/** The date a shift or punch ends on: the next day when its end clock time is before its start (a night shift such as 09:00 PM to 06:00 AM), else the same day. */
export const endDateOf = (startDate: string, startTime: string, endTime: string) => (startTime && endTime && endTime < startTime ? addDays(startDate, 1) : startDate)

/** "21:30" as "09:30 PM" (anything that is not a clock time comes back as it is; empty gives "--"). */
export function clock12(value?: string | null) {
  if (!value) return '--'
  const found = /^(\d{1,2}):(\d{2})/.exec(value)
  if (!found) return value
  const hours = Number(found[1])
  return `${String(hours % 12 || 12).padStart(2, '0')}:${found[2]} ${hours >= 12 ? 'PM' : 'AM'}`
}

/** "29-Apr-2026 06:14 AM" from a server timestamp (stored as UTC without a zone marker). */
export function formatStamp(value: string) {
  const date = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`)
  if (Number.isNaN(date.getTime())) return ''
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  const hour = date.getHours()
  const minutes = String(date.getMinutes()).padStart(2, '0')
  return `${String(date.getDate()).padStart(2, '0')}-${months[date.getMonth()]}-${date.getFullYear()} ${String(hour % 12 || 12).padStart(2, '0')}:${minutes} ${hour < 12 ? 'AM' : 'PM'}`
}

export function durationRange(preset: string) {
  const today = new Date()
  const start = new Date(today)
  if (preset === 'Till Yesterday') start.setDate(today.getDate() - 1)
  if (preset === 'This Month') start.setDate(1)
  if (preset === 'Last Month') {
    start.setMonth(start.getMonth() - 1, 1)
    const end = new Date(today.getFullYear(), today.getMonth(), 0)
    return { from: isoDate(start), to: isoDate(end) }
  }
  const from = isoDate(preset === 'Today' || preset === 'Custom' ? today : start)
  const to = preset === 'Till Yesterday' ? isoDate(start) : isoDate(today)
  return { from, to }
}

export function payEndDay(start: string) {
  const day = Number(start)
  return String(day <= 1 ? 31 : day - 1)
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** "21-Oct-2026" from "2026-10-21"; anything else is returned unchanged. */
export function displayDate(value: string | undefined) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value ?? '')
  if (!match) return value || ''
  return `${match[3]}-${MONTHS[Number(match[2]) - 1]}-${match[1]}`
}

/** Sortable yyyy-mm-dd from "21-Oct-2026" or an ISO date; empty when it cannot be read. */
export function toIso(value: string | undefined) {
  const text = (value ?? '').trim()
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return text
  const match = /^(\d{1,2})-([A-Za-z]{3})[A-Za-z]*-(\d{4})/.exec(text)
  if (!match) return ''
  const month = MONTHS.findIndex((name) => name.toLowerCase() === match[2].toLowerCase())
  return month < 0 ? '' : `${match[3]}-${String(month + 1).padStart(2, '0')}-${match[1].padStart(2, '0')}`
}

/** The month an academic or work-history row stores ("Jan-2016", also "Jan/2016" or "2016-01") as yyyy-mm for a native month input; empty when it cannot be read. */
export function monthToIso(value: string | undefined) {
  const text = (value ?? '').trim()
  const numeric = /^(\d{4})-(\d{2})/.exec(text)
  if (numeric) return `${numeric[1]}-${numeric[2]}`
  const named = /^([A-Za-z]{3})[A-Za-z]*[-/ ](\d{4})$/.exec(text)
  const month = named ? MONTHS.findIndex((name) => name.toLowerCase() === named[1].toLowerCase()) : -1
  return named && month >= 0 ? `${named[2]}-${String(month + 1).padStart(2, '0')}` : ''
}

/** "Jan-2016" from the "2016-01" of a month input. */
export function monthLabel(iso: string) {
  const match = /^(\d{4})-(\d{2})$/.exec(iso)
  return match ? `${MONTHS[Number(match[2]) - 1]}-${match[1]}` : ''
}

/** Time worked between two months, both counted: Mar-2026 to Sep-2026 is "7 Months". An open end (still working) runs to this month. */
export function experienceText(start: string | undefined, end: string | undefined, current = false) {
  const from = monthToIso(start)
  const to = current ? todayIso().slice(0, 7) : monthToIso(end)
  if (!from || !to || to < from) return ''
  const total = (Number(to.slice(0, 4)) - Number(from.slice(0, 4))) * 12 + Number(to.slice(5)) - Number(from.slice(5)) + 1
  const years = Math.floor(total / 12)
  const months = total % 12
  return [years ? `${years} Year${years > 1 ? 's' : ''}` : '', months ? `${months} Month${months > 1 ? 's' : ''}` : ''].filter(Boolean).join(' ')
}
