import { useEffect, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Loading } from '../ui/Loading'
import { PasswordInput } from '../ui/PasswordInput'

type Shown = { host: string; port: number; user: string; sender: string; starttls: boolean; app_url: string; password_set: boolean; source: 'app' | 'env' | 'none'; enabled: boolean; saved: boolean; env_host: string }
type Form = { host: string; port: string; user: string; password: string; sender: string; starttls: boolean; app_url: string }

const PROVIDERS: Record<string, { host: string; port: string; starttls: boolean }> = {
  'Gmail': { host: 'smtp.gmail.com', port: '587', starttls: true },
  'Microsoft 365 / Outlook': { host: 'smtp.office365.com', port: '587', starttls: true },
  'Other': { host: '', port: '587', starttls: true },
}

const toForm = (shown: Shown): Form => ({ host: shown.host, port: String(shown.port), user: shown.user, password: '', sender: shown.sender, starttls: shown.starttls, app_url: shown.app_url || window.location.origin })

/** Organization Settings > Email Settings: the mail server every email of the application is sent through (credentials, notifications, polls). */
export function EmailSettingsPage() {
  const app = useApp()
  const [shown, setShown] = useState<Shown | null>(null)
  const [form, setForm] = useState<Form | null>(null)
  const [testTo, setTestTo] = useState(app.account?.email ?? '')
  const [busy, setBusy] = useState<'' | 'save' | 'test'>('')
  const [error, setError] = useState('')
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null)

  useEffect(() => {
    api<Shown>('/mail/settings').then((found) => { setShown(found); setForm(toForm(found)) }).catch((failure) => setError(failure instanceof ApiError ? failure.message : 'Could not load the email settings.'))
  }, [])

  if (!form || !shown) return error ? <p className="form-error" role="alert">{error}</p> : <Loading />
  const set = (changes: Partial<Form>) => { setForm({ ...form, ...changes }); setResult(null) }
  const body = () => ({ host: form.host.trim(), port: Number(form.port) || 0, user: form.user.trim(), password: form.password === '' ? null : form.password, sender: form.sender.trim(), starttls: form.starttls, app_url: form.app_url.trim() })
  const check = () => {
    if (!form.host.trim()) return 'Mail Server: enter the host name of your mail server, for example smtp.gmail.com.'
    if (!(Number(form.port) >= 1 && Number(form.port) <= 65535)) return 'Port: enter a port number, usually 587.'
    return ''
  }

  const save = async () => {
    const problem = check()
    if (problem) return setError(problem)
    setBusy('save'); setError('')
    try {
      const found = await api<Shown>('/mail/settings', { method: 'PUT', body: body() })
      setShown(found); setForm(toForm(found))
      app.notify('Email settings saved.')
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not save the email settings.')
    } finally { setBusy('') }
  }
  const test = async () => {
    const problem = check()
    if (problem) return setError(problem)
    setBusy('test'); setError(''); setResult(null)
    try {
      setResult(await api<{ ok: boolean; message: string }>('/mail/test', { method: 'POST', body: { ...body(), to: testTo.trim() } }))
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not send the test email.')
    } finally { setBusy('') }
  }
  const clear = async () => {
    setBusy('save'); setError('')
    try {
      const found = await api<Shown>('/mail/settings', { method: 'PUT', body: { host: '', port: 587, user: '', password: '', sender: '', starttls: true, app_url: '' } })
      setShown(found); setForm(toForm(found))
      app.notify('Email settings removed.')
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not remove the email settings.')
    } finally { setBusy('') }
  }

  const status = shown.enabled
    ? `Email is on, sent through ${shown.host}${shown.source === 'env' ? ' (set in backend/.env; saving here replaces it)' : ''}.`
    : 'Email is off. Nothing is emailed until a mail server is set up here.'
  return (
    <div className="company-settings">
      <p className={shown.enabled ? 'ok' : 'muted'} role="status">{status}</p>
      <div className="log-section"><span>Mail Server</span></div>
      <div className="form-grid company-grid">
        <label className="field"><span>Mail Provider</span>
          <select className="input company-input" value={Object.entries(PROVIDERS).find(([, item]) => item.host && item.host === form.host)?.[0] ?? 'Other'} onChange={(event) => { const item = PROVIDERS[event.target.value]; set(item.host ? { host: item.host, port: item.port, starttls: item.starttls } : {}) }}>
            {Object.keys(PROVIDERS).map((name) => <option key={name}>{name}</option>)}
          </select>
        </label>
        <label className="field"><span>Mail Server (Host)<b className="req"> *</b></span><input className="input company-input" value={form.host} placeholder="smtp.gmail.com" onChange={(event) => set({ host: event.target.value })} /></label>
        <label className="field"><span>Port<b className="req"> *</b></span><input className="input company-input" inputMode="numeric" value={form.port} onChange={(event) => set({ port: event.target.value.replace(/\D/g, '') })} /></label>
        <label className="field"><span>Secure Connection (STARTTLS)</span>
          <select className="input company-input" value={form.starttls ? 'Yes' : 'No'} onChange={(event) => set({ starttls: event.target.value === 'Yes' })}><option>Yes</option><option>No</option></select>
        </label>
        <label className="field"><span>User Name</span><input className="input company-input" value={form.user} autoComplete="off" placeholder="hr@yourcompany.com" onChange={(event) => set({ user: event.target.value })} /></label>
        <label className="field"><span>Password</span><PasswordInput className="input company-input" value={form.password} autoComplete="new-password" placeholder={shown.password_set ? 'Saved. Leave empty to keep it' : 'App password'} onChange={(event) => set({ password: event.target.value })} /></label>
        <label className="field"><span>From Address</span><input className="input company-input" value={form.sender} placeholder="hr@yourcompany.com" onChange={(event) => set({ sender: event.target.value })} /></label>
        <label className="field"><span>Application Address</span><input className="input company-input" value={form.app_url} placeholder="http://hr.yourcompany.com" onChange={(event) => set({ app_url: event.target.value })} /></label>
      </div>
      <p className="muted">Gmail and Microsoft 365 need an app password (created in the account's security settings), not the account password. The Application Address is added to each email so people can open InovioHCM.</p>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="filter-actions">
        <Button disabled={busy !== ''} onClick={() => void save()}>{busy === 'save' ? 'Saving…' : 'Save'}</Button>
        {shown.saved ? <Button variant="ghost" disabled={busy !== ''} onClick={() => void clear()}>Remove Settings</Button> : null}
      </div>
      <div className="log-section"><span>Send a Test Email</span></div>
      <div className="form-grid company-grid">
        <label className="field"><span>Send Test To</span><input className="input company-input" type="email" value={testTo} onChange={(event) => { setTestTo(event.target.value); setResult(null) }} /></label>
      </div>
      {result ? <p className={result.ok ? 'ok' : 'form-error'} role={result.ok ? 'status' : 'alert'}>{result.message}</p> : null}
      <div className="filter-actions"><Button variant="ghost" disabled={busy !== '' || !testTo.trim()} onClick={() => void test()}>{busy === 'test' ? 'Sending…' : 'Send Test Email'}</Button></div>
    </div>
  )
}
