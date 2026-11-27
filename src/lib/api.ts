import { gatewayAvailable, gatewayFetch, gatewayWanted, GatewayUnavailable, roleOf } from './gateway'

const LEGACY_TOKEN_KEY = 'inoviohcm.token'
const SESSION_KEY = 'inoviohcm.session'
const BASE = '/api/v1'
/** Sent with every call: the server accepts the session cookie only together with this header, which a page of another site cannot send. */
const APP_HEADERS: Record<string, string> = { 'X-Requested-With': 'InovioHCM' }

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// The sign-in token lives in an HttpOnly cookie the server sets: no script of this page (or one injected into it) can read it. The page keeps only a note that a session
// exists, with the role (it decides plain or encrypted calls) and whether the sign-in asked to be remembered. The note is not a secret and gives no access by itself.
type SessionNote = { role: string; remember: boolean }
let note: SessionNote | null | undefined
const dropLegacyToken = () => { try { sessionStorage.removeItem(LEGACY_TOKEN_KEY); localStorage.removeItem(LEGACY_TOKEN_KEY) } catch { /* nothing stored */ } }
function readNote(): SessionNote | null {
  if (note !== undefined) return note
  dropLegacyToken()  // earlier versions kept the token itself in browser storage
  try {
    const stored = JSON.parse(localStorage.getItem(SESSION_KEY) ?? 'null') as Partial<SessionNote> | null
    note = stored && typeof stored.role === 'string' ? { role: stored.role, remember: Boolean(stored.remember) } : null
  } catch { note = null }
  return note
}
/** True when this browser believes it is signed in (the server decides: a call answers 401 when the cookie is gone or no longer valid). */
export const hasSession = () => readNote() !== null
export const sessionRole = () => readNote()?.role ?? ''
/** True when the sign-in asked to be remembered (the cookie then outlives the browser window). */
export const sessionRemembered = () => readNote()?.remember ?? false
/** After a sign-in: `accessToken` is only read for its role and then dropped; the session itself is the cookie the same answer set. */
export const startSession = (accessToken: string, remember = false) => {
  note = { role: roleOf(accessToken), remember }
  try { localStorage.setItem(SESSION_KEY, JSON.stringify(note)) } catch { /* storage blocked: the note lasts until the page is closed */ }
}
export const endSession = () => {
  note = null
  try { localStorage.removeItem(SESSION_KEY) } catch { /* nothing stored */ }
  dropLegacyToken()
}

type Options = { method?: string; body?: unknown }

/** Every call of the app leaves through here: encrypted through the gateway (the Network tab shows only opaque calls), or plain for the developer login and on the developer's own machine.
 * Where the gateway is wanted but the browser cannot encrypt, the call is refused (`GatewayUnavailable`), never sent in the clear. */
const transport = (url: string, init: { method?: string; headers?: Record<string, string>; body?: string | FormData }): Promise<Response> => {
  const ready = { ...init, headers: { ...APP_HEADERS, ...(init.headers ?? {}) } }
  const plain = () => fetch(url, { ...ready, credentials: 'same-origin' })
  if (!gatewayWanted() || sessionRole() === 'system_developer') return plain()
  // No WebCrypto (plain http on a network address): the development server (npm run dev) still works with readable calls, as it always did; a production build refuses, because
  // the production server accepts only gateway calls anyway.
  if (!gatewayAvailable() && !import.meta.env.PROD) return plain()
  return gatewayFetch(url, ready)
}
const unreachable = (failure: unknown) => new ApiError(0, failure instanceof GatewayUnavailable ? failure.message : 'The server is not reachable. Start the InovioHCM backend and try again.')

/** How many requests are on their way, so a drop-down or the top bar can say "Loading" instead of looking empty. Background polling does not count. */
let pending = 0
const watchers = new Set<() => void>()
const QUIET = ['/notifications', '/auth/refresh']
export const pendingRequests = () => pending
export const watchPending = (watcher: () => void) => { watchers.add(watcher); return () => { watchers.delete(watcher) } }
/** Counts `work` as loading until it finishes (a list that is read in several requests keeps the count up between them). */
export function trackLoading<T>(work: Promise<T>): Promise<T> {
  pending += 1
  watchers.forEach((watcher) => watcher())
  return work.finally(() => { pending -= 1; watchers.forEach((watcher) => watcher()) })
}

/** "new_password" -> "New password". */
const label = (field: string) => { const text = field.split('.').pop()!.replace(/_/g, ' '); return text.charAt(0).toUpperCase() + text.slice(1) }

const PERMISSION_VERBS: Record<string, string> = { read: 'view', write: 'add or change', approve: 'approve', delete: 'delete' }
const PERMISSION_THINGS: Record<string, string> = {
  employee: 'employee records', sensitive: "the CNIC, bank and other personal details of employees", payroll: 'payroll data', attendance: 'attendance', leave: 'leave', request: 'requests',
  record: 'these lists', access: 'roles and permissions', ticket: 'help desk tickets', letter: 'letters', department: 'departments', announcement: 'announcements', poll: 'polls', staffing: 'headcount',
}
/** "Missing permission write:employee" as a sentence for the person who hit it; any other message is kept. */
const permissionText = (message: string) => {
  const found = /^Missing permission (\w+):([\w-]+)$/.exec(message)
  if (!found) return message
  return `You do not have permission to ${PERMISSION_VERBS[found[1]] ?? found[1]} ${PERMISSION_THINGS[found[2]] ?? found[2]}. Ask your HR administrator if you need it.`
}

function describe(payload: unknown, fallback: string): string {
  if (payload && typeof payload === 'object') {
    const { detail, errors } = payload as { detail?: unknown; errors?: { field?: string; message?: string }[] }
    if (Array.isArray(errors) && errors.length) {
      return errors.map((item) => (item.field ? `${label(item.field)}: ${item.message}` : item.message)).join('; ')
    }
    if (typeof detail === 'string') return permissionText(detail)
  }
  return fallback
}

/** Reads (GET) that are already on their way, by address and sign-in: the same read asked for again while it is in flight (React's development double mount, two components that
 * want the same list) shares one network call. Nothing is cached after the answer arrives, so data never goes stale. */
const inFlight = new Map<string, Promise<unknown>>()

/** JSON request to the InovioHCM FastAPI backend. Throws ApiError with a readable message. */
export function api<T = unknown>(path: string, options: Options = {}): Promise<T> {
  if (options.body !== undefined || (options.method ?? 'GET') !== 'GET') return send<T>(path, options)
  const key = `${sessionRole()}|${path}`
  const running = inFlight.get(key)
  if (running) return running.then((data) => (data === undefined ? data : structuredClone(data))) as Promise<T>
  const call = send<T>(path, options).finally(() => inFlight.delete(key))
  inFlight.set(key, call)
  return call
}

function send<T>(path: string, options: Options): Promise<T> {
  const call = sendNow<T>(path, options)
  return QUIET.some((prefix) => path.startsWith(prefix)) ? call : trackLoading(call)
}

/** The short tokens earned by retyping the password to open one's own payslip, by payslip id; sent with the reads of that payslip only. */
const payslipTokens = new Map<number, string>()
export const setPayslipToken = (id: number, token: string) => { payslipTokens.set(id, token) }

async function sendNow<T>(path: string, options: Options): Promise<T> {
  const headers: Record<string, string> = {}
  const signedIn = hasSession()
  const slipId = /^\/payroll\/payslips\/(\d+)(\/document)?$/.exec(path.split('?')[0])?.[1]
  if (slipId && payslipTokens.has(Number(slipId))) headers['X-Payslip-Token'] = payslipTokens.get(Number(slipId)) as string
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (typeof window !== 'undefined') headers['X-Screen-Resolution'] = `${window.screen.width}x${window.screen.height}` // shown in Organization > System Logs
  let response: Response
  try {
    response = await transport(`${BASE}${path}`, {
      method: options.method ?? 'GET',
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    })
  } catch (failure) {
    throw unreachable(failure)
  }
  if (response.status === 204) return undefined as T
  const text = await response.text()
  let payload: unknown = null
  try { payload = text ? JSON.parse(text) : null } catch { payload = null }
  if (!response.ok) {
    if (response.status === 401 && signedIn && hasSession()) {
      endSession()
      window.dispatchEvent(new Event('inoviohcm:unauthorized'))
    }
    throw new ApiError(response.status, describe(payload, `Request failed (${response.status}).`))
  }
  return payload as T
}

/** Every item of a paged list endpoint (`/records/x`, `/employees`): follows the pages instead of stopping at the first 200. */
export async function apiAll<T>(path: string): Promise<T[]> {
  const joiner = path.includes('?') ? '&' : '?'
  const items: T[] = []
  for (let page = 1; page <= 100; page += 1) {
    const result = await api<{ items: T[]; total: number }>(`${path}${joiner}size=200&page=${page}`)
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) break
  }
  return items
}

async function failure(response: Response): Promise<ApiError> {
  const text = await response.text()
  let payload: unknown = null
  try { payload = text ? JSON.parse(text) : null } catch { payload = null }
  if (response.status === 401 && hasSession()) {
    endSession()
    window.dispatchEvent(new Event('inoviohcm:unauthorized'))
  }
  return new ApiError(response.status, describe(payload, `Request failed (${response.status}).`))
}

/** Fetches a file with the session and saves it through the browser. */
export async function downloadFile(path: string, filename: string, post?: unknown): Promise<void> {  // an empty filename takes the one the server names
  let response: Response
  try {
    response = await transport(`${BASE}${path}`, post === undefined
      ? {}
      : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(post) })
  } catch (failure) {
    throw unreachable(failure)
  }
  if (!response.ok) throw await failure(response)
  const blob = await response.blob()
  const fromHeader = /filename\*?=(?:UTF-8''|")?([^\";]+)"?/i.exec(response.headers.get('Content-Disposition') ?? '')?.[1]
  const name = filename || (fromHeader ? decodeURIComponent(fromHeader) : '') || 'download.xlsx'
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.rel = 'noopener'
  document.body.appendChild(link)
  link.click()
  link.remove()
  // Chrome still reads the blob after click(); revoking at once leaves "Unconfirmed ….crdownload" instead of a finished .xlsx.
  window.setTimeout(() => URL.revokeObjectURL(url), Math.min(120_000, Math.max(2_000, blob.size / 50)))
}

/** Multipart upload of one file under the field name `file`. */
export async function uploadFile<T = unknown>(path: string, file: File): Promise<T> {
  const form = new FormData()
  form.append('file', file)
  let response: Response
  try {
    response = await transport(`${BASE}${path}`, { method: 'POST', body: form })
  } catch (failure) {
    throw unreachable(failure)
  }
  if (!response.ok) throw await failure(response)
  return (await response.json()) as T
}
