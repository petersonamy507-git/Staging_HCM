import { ApiError, api } from './api'

/** The HR Assistant's reply shapes (backend/app/schemas/chat.py). The page draws each block type itself; nothing from the server is ever treated as HTML. */
export type QuickOption = { label: string; text: string }
export type Row = { label: string; value: string }
export type NavigationBlock = { type: 'navigation'; key: string; label: string; path: string }
export type QuickRepliesBlock = { type: 'quick_replies'; options: QuickOption[] }
export type DatePickerBlock = { type: 'date_picker'; label: string; min?: string | null; max?: string | null }
export type DetailsBlock = { type: 'details'; title: string; rows: Row[] }
export type TableBlock = { type: 'table'; title: string; columns: string[]; rows: string[][] }
export type SummaryBlock = {
  type: 'summary'; title: string; rows: Row[]; warnings: string[]; action_id: string; digest: string
  state: 'awaiting_confirmation' | 'submitted' | 'cancelled' | 'expired' | 'superseded' | 'failed' | 'unknown'
  confirm_label: string; cancel_label: string
}
export type ResultBlock = {
  type: 'result'; status: 'submitted' | 'rejected' | 'failed' | 'unknown' | 'cancelled'; title: string; rows: Row[]
  reference?: string | null; action_id?: string | null; digest?: string | null; navigation?: NavigationBlock | null
}
export type NoticeBlock = { type: 'notice'; level: 'info' | 'warn' | 'error'; text: string }
export type Block = NavigationBlock | QuickRepliesBlock | DatePickerBlock | DetailsBlock | TableBlock | SummaryBlock | ResultBlock | NoticeBlock

export type ChatMessage = { id: string; role: 'user' | 'assistant'; text: string; blocks: Block[]; at: string; local?: boolean; retry?: string }
export type AiStatus = { mode: 'ai' | 'rules'; note: string }
export type ChatSession = { messages: ChatMessage[]; welcome: string; quick_actions: { label: string; text: string }[]; ai: AiStatus; retention_hours: number }
export type ChatTurn = { message: ChatMessage; ai: AiStatus }

/** A call that gets no answer in this time is reported as "not sure", never retried silently: the server remembers what it did. */
const WAIT_MS = 45_000

function withTimeout<T>(work: Promise<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = window.setTimeout(() => reject(new ApiError(0, 'timeout')), WAIT_MS)
    work.then((value) => { window.clearTimeout(timer); resolve(value) }, (error) => { window.clearTimeout(timer); reject(error) })
  })
}

export const loadChat = () => withTimeout(api<ChatSession>('/chat/session'))
export const newChat = () => withTimeout(api<ChatSession>('/chat/session', { method: 'DELETE' }))
export const sendChat = (text: string, clientId: string) => withTimeout(api<ChatTurn>('/chat/messages', { method: 'POST', body: { text, client_id: clientId } }))
export const confirmChat = (actionId: string, digest: string) => withTimeout(api<ChatTurn>('/chat/confirm', { method: 'POST', body: { action_id: actionId, digest } }))
export const cancelChat = (actionId: string) => withTimeout(api<ChatTurn>('/chat/cancel', { method: 'POST', body: { action_id: actionId } }))

export const newClientId = () => (typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID().replace(/-/g, '') : `${Date.now()}${Math.random().toString(36).slice(2, 10)}`)

/** Why a call failed, as a sentence for the chat (the API layer has already turned permission errors into sentences). */
export function failureText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 0 && error.message === 'timeout') return 'The server is taking too long to answer.'
    if (error.status === 0) return 'I could not reach the server. Check your connection and try again.'
    if (error.status === 429) return error.message
    if (error.status === 401) return 'Your session has ended. Please sign in again.'
    if (error.status >= 500) return 'Something went wrong on the server. Nothing was changed by this message.'
    return error.message
  }
  return 'Something went wrong. Please try again.'
}

/** True when the failure leaves it unknown whether the server did the work (no answer at all). */
export const outcomeUnknown = (error: unknown) => error instanceof ApiError && error.status === 0
