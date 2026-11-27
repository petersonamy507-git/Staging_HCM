import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { canOpen, canOpenDashboard, type Account } from '../../lib/access'
import {
  cancelChat, confirmChat, failureText, loadChat, newChat, newClientId, outcomeUnknown, sendChat,
  type AiStatus, type Block, type ChatMessage, type ChatTurn, type NavigationBlock, type ResultBlock, type SummaryBlock,
} from '../../lib/chat'
import { useApp } from '../../state/AppProvider'
import { Icon } from '../ui/Icon'

const NARROW = '(max-width: 640px)'
const SUMMARY_STATE: Record<SummaryBlock['state'], string> = {
  awaiting_confirmation: 'Waiting for your confirmation', submitted: 'Submitted', cancelled: 'Cancelled', expired: 'Expired', superseded: 'Replaced by a newer summary', failed: 'Not submitted', unknown: 'Outcome not confirmed',
}
const WELCOME_FALLBACK = "Hello! I'm your HR Assistant. I can help you navigate HRCM, check your attendance, apply for leave, submit missing attendance requests, and complete other employee tasks. What would you like to do today?"

/** Whether the signed-in person could open this page (the same rule the menus use). The server only offers such pages; this checks once more before a button is drawn. */
function mayOpen(account: Account | null, path: string): boolean {
  const parts = path.split('/').filter(Boolean)
  if (!parts.length) return true
  if (parts[0] === 'dashboard') return canOpenDashboard(account, parts[1] ?? 'ess')
  if (parts[0] === 'reports') return false
  return canOpen(account, parts[0], parts[1] ?? '')
}

function NavButton({ block, account, onGo }: { block: NavigationBlock; account: Account | null; onGo: () => void }) {
  const here = useLocation().pathname
  if (!block.path.startsWith('/') || block.path.startsWith('//') || !mayOpen(account, block.path)) return null
  if (here === block.path) return <span className="chat-here">You are already on this page.</span>
  return <Link className="btn ghost chat-nav" to={block.path} onClick={onGo}>{block.label}<Icon name="chevron-right" /></Link>
}

function BlockView({ block, active, busy, account, onSend, onConfirm, onCancel, onGo, onCheck }: {
  block: Block; active: boolean; busy: boolean; account: Account | null
  onSend: (text: string) => void; onConfirm: (block: SummaryBlock | ResultBlock) => void; onCancel: (block: SummaryBlock) => void; onGo: () => void; onCheck: () => void
}) {
  const [picked, setPicked] = useState('')
  switch (block.type) {
    case 'navigation':
      return <NavButton block={block} account={account} onGo={onGo} />
    case 'quick_replies':
      return (
        <div className="chat-chips">
          {block.options.map((option) => (
            <button key={option.label + option.text} type="button" className="chat-chip" disabled={!active || busy} onClick={() => onSend(option.text)}>{option.label}</button>
          ))}
        </div>
      )
    case 'date_picker':
      return (
        <div className="chat-date">
          <label>{block.label}<input className="input" type="date" value={picked} min={block.min ?? undefined} max={block.max ?? undefined} disabled={!active || busy} onChange={(event) => setPicked(event.target.value)} /></label>
          <button type="button" className="btn" disabled={!active || busy || !picked} onClick={() => onSend(picked)}>Use this date</button>
        </div>
      )
    case 'details':
      return (
        <dl className="chat-details">
          {block.title ? <dt className="chat-block-title">{block.title}</dt> : null}
          {block.rows.map((row) => <div key={row.label}><dt>{row.label}</dt><dd>{row.value}</dd></div>)}
        </dl>
      )
    case 'table':
      return (
        <div className="chat-table">
          {block.title ? <div className="chat-block-title">{block.title}</div> : null}
          <div className="chat-table-scroll">
            <table>
              <thead><tr>{block.columns.map((column) => <th key={column}>{column}</th>)}</tr></thead>
              <tbody>{block.rows.map((row, at) => <tr key={at}>{row.map((cell, index) => <td key={index}>{cell}</td>)}</tr>)}</tbody>
            </table>
          </div>
        </div>
      )
    case 'summary': {
      const waiting = block.state === 'awaiting_confirmation'
      return (
        <div className={`chat-card${waiting ? ' waiting' : ''}`}>
          <div className="chat-card-head"><b>{block.title}</b><span className={`chat-state ${block.state}`}>{SUMMARY_STATE[block.state]}</span></div>
          <dl className="chat-details">{block.rows.map((row) => <div key={row.label}><dt>{row.label}</dt><dd>{row.value}</dd></div>)}</dl>
          {block.warnings.map((warning) => <p key={warning} className="chat-warn">{warning}</p>)}
          {waiting && active ? (
            <div className="chat-actions">
              <button type="button" className="btn" disabled={busy} onClick={() => onConfirm(block)}>{block.confirm_label}</button>
              <button type="button" className="btn ghost" disabled={busy} onClick={() => onCancel(block)}>{block.cancel_label}</button>
            </div>
          ) : null}
        </div>
      )
    }
    case 'result': {
      const retry = (block.status === 'failed' || block.status === 'unknown') && block.action_id && block.digest
      return (
        <div className={`chat-card result ${block.status}`}>
          <div className="chat-card-head"><b>{block.title}</b></div>
          {block.rows.length ? <dl className="chat-details">{block.rows.map((row) => <div key={row.label}><dt>{row.label}</dt><dd>{row.value}</dd></div>)}</dl> : null}
          <div className="chat-actions">
            {block.navigation ? <NavButton block={block.navigation} account={account} onGo={onGo} /> : null}
            {retry && active ? <button type="button" className="btn" disabled={busy} onClick={() => onConfirm(block)}>Try again</button> : null}
            {block.status === 'unknown' && active ? <button type="button" className="btn ghost" disabled={busy} onClick={onCheck}>Check status</button> : null}
          </div>
        </div>
      )
    }
    case 'notice':
      return <p className={`chat-notice ${block.level}`}>{block.text}</p>
    default:
      return null
  }
}

export function ChatAssistant() {
  const app = useApp()
  const [open, setOpen] = useState(false)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [welcome, setWelcome] = useState(WELCOME_FALLBACK)
  const [quick, setQuick] = useState<{ label: string; text: string }[]>([])
  const [ai, setAi] = useState<AiStatus | null>(null)
  const [retention, setRetention] = useState(24)
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [text, setText] = useState('')
  const [loadError, setLoadError] = useState('')
  const busyRef = useRef(false)
  const logRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const launcherRef = useRef<HTMLButtonElement>(null)

  const apply = useCallback((session: { messages: ChatMessage[]; welcome: string; quick_actions: { label: string; text: string }[]; ai: AiStatus; retention_hours: number }) => {
    setMessages(session.messages)
    setWelcome(session.welcome || WELCOME_FALLBACK)
    setQuick(session.quick_actions)
    setAi(session.ai)
    setRetention(session.retention_hours)
    setLoaded(true)
    setLoadError('')
  }, [])

  const refresh = useCallback(async () => {
    try { apply(await loadChat()) } catch (error) { setLoadError(failureText(error)); setLoaded(true) }
  }, [apply])

  useEffect(() => { if (open && !loaded) void refresh() }, [open, loaded, refresh])
  // A new conversation starts at the welcome; once there are messages the newest stays in view.
  useLayoutEffect(() => { const log = logRef.current; if (log) log.scrollTop = messages.length || busy ? log.scrollHeight : 0 }, [messages, busy, open, loaded])
  useEffect(() => { if (open && !window.matchMedia(NARROW).matches) inputRef.current?.focus() }, [open, loaded])

  const local = (message: Partial<ChatMessage> & { text: string; role: ChatMessage['role'] }): ChatMessage => ({ id: `local-${newClientId()}`, blocks: [], at: '', local: true, ...message })

  /** Run one call to the assistant; show its reply, then reload the conversation so older cards show their real state. */
  const run = useCallback(async (work: () => Promise<ChatTurn>, userText?: string, retryText?: string) => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    if (userText) setMessages((current) => [...current, local({ role: 'user', text: userText })])
    try {
      const turn = await work()
      setAi(turn.ai)
      setMessages((current) => [...current, turn.message])
      void loadChat().then(apply).catch(() => undefined)
    } catch (error) {
      const unknown = outcomeUnknown(error)
      const blocks: Block[] = unknown ? [{ type: 'notice', level: 'warn', text: 'I did not get an answer, so I am not sure what happened. I have not sent anything again. Press Check status to see the real state.' }] : []
      setMessages((current) => [...current, local({ role: 'assistant', text: failureText(error), blocks, retry: !unknown ? retryText : undefined })])
      if (unknown) void loadChat().then(apply).catch(() => undefined)
    } finally {
      busyRef.current = false
      setBusy(false)
    }
  }, [apply])

  const send = useCallback((value: string) => {
    const clean = value.trim()
    if (!clean || busyRef.current) return
    setText('')
    if (inputRef.current) inputRef.current.style.height = ''
    const id = newClientId()
    void run(() => sendChat(clean, id), clean, clean)
  }, [run])

  const onConfirm = (block: SummaryBlock | ResultBlock) => {
    if (!block.action_id || !block.digest) return
    const actionId = block.action_id
    const digest = block.digest
    void run(() => confirmChat(actionId, digest))
  }
  const onCancel = (block: SummaryBlock) => { void run(() => cancelChat(block.action_id)) }
  const onCheck = () => { void refresh() }
  const onGo = () => { if (window.matchMedia(NARROW).matches) setOpen(false) }

  const reset = async () => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    try { apply(await newChat()) } catch (error) { setLoadError(failureText(error)) } finally { busyRef.current = false; setBusy(false) }
  }

  const close = () => { setOpen(false); launcherRef.current?.focus() }
  const lastAssistant = (() => { for (let at = messages.length - 1; at >= 0; at -= 1) if (messages[at].role === 'assistant') return messages[at].id; return '' })()

  return (
    <>
      {open ? (
        <section className="chat-pop" role="dialog" aria-label="HR Assistant" onKeyDown={(event) => { if (event.key === 'Escape') { event.stopPropagation(); close() } }}>
          <header className="chat-head">
            <span className="chat-avatar"><Icon name="chat" /></span>
            <div className="chat-title">
              <b>HR Assistant</b>
              <span className="chat-status"><i className={ai?.mode === 'rules' ? 'dot basic' : 'dot'} />{ai?.mode === 'rules' ? 'Ready · basic understanding' : 'Ready'}</span>
            </div>
            <button type="button" className="chat-icon" aria-label="Start a new chat" title="New chat" disabled={busy} onClick={reset}><Icon name="refresh" /></button>
            <button type="button" className="chat-icon" aria-label="Close HR Assistant" title="Close" onClick={close}><Icon name="x" /></button>
          </header>
          {ai?.mode === 'rules' && ai.note ? <div className="chat-banner">{ai.note}</div> : null}
          <div className="chat-log" ref={logRef} role="log" aria-live="polite">
            {!loaded ? <p className="chat-muted">Loading…</p> : null}
            {loadError ? <p className="chat-notice error">{loadError} <button type="button" className="chat-link" onClick={() => void refresh()}>Try again</button></p> : null}
            {loaded && !messages.length ? (
              <>
                <div className="chat-row assistant"><div className="chat-bubble">{welcome}</div></div>
                {quick.length ? <div className="chat-chips">{quick.map((action) => <button key={action.text} type="button" className="chat-chip" disabled={busy} onClick={() => send(action.text)}>{action.label}</button>)}</div> : null}
              </>
            ) : null}
            {messages.map((message) => (
              <div key={message.id} className={`chat-row ${message.role}`}>
                <div className="chat-bubble">{message.text}</div>
                {message.blocks.map((block, at) => (
                  <BlockView key={at} block={block} active={message.id === lastAssistant} busy={busy} account={app.account} onSend={send} onConfirm={onConfirm} onCancel={onCancel} onGo={onGo} onCheck={onCheck} />
                ))}
                {message.retry ? <button type="button" className="chat-link" disabled={busy} onClick={() => send(message.retry ?? '')}>Try again</button> : null}
              </div>
            ))}
            {busy ? <div className="chat-row assistant" aria-label="The assistant is typing"><div className="chat-bubble typing"><i /><i /><i /></div></div> : null}
          </div>
          <form className="chat-form" onSubmit={(event) => { event.preventDefault(); send(text) }}>
            <textarea
              ref={inputRef} className="input chat-input" rows={1} value={text} maxLength={1000} placeholder="Type a message…" aria-label="Message to the HR Assistant"
              onChange={(event) => { setText(event.target.value); event.target.style.height = 'auto'; event.target.style.height = `${Math.min(event.target.scrollHeight, 96)}px` }}
              onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); send(text) } }}
            />
            <button type="submit" className="btn chat-send" aria-label="Send message" disabled={busy || !text.trim()}><Icon name="send" /></button>
          </form>
          <p className="chat-foot">Chats are kept for {retention} hours. Nothing is sent to HR until you confirm.</p>
        </section>
      ) : null}
      <button ref={launcherRef} type="button" className={`chat-launcher${open ? ' open' : ''}`} aria-label={open ? 'Close HR Assistant' : 'Open HR Assistant'} aria-expanded={open} onClick={() => (open ? close() : setOpen(true))}>
        <Icon name={open ? 'x' : 'chat'} />
      </button>
    </>
  )
}
