import { useEffect, useState } from 'react'
import { ApiError, api, uploadFile } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import { biometricDeviceCatalog } from '../../data/orgCatalogs'
import { CatalogTable } from '../lists/CatalogTable'
import { Button } from '../ui/Button'
import { Panel } from '../ui/Panel'
import { PasswordInput } from '../ui/PasswordInput'

const TOKEN_SCREEN = 'org-biometric-token'

/** The account the device cloud service signs in with (Token Settings of the original). */
function TokenSettings() {
  const app = useApp()
  const [values, setValues] = useState<Record<string, string> | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { api<Record<string, string>>(`/settings/${TOKEN_SCREEN}`).then(setValues).catch(() => setValues({})) }, [])
  if (!values) return null
  const set = (key: string, value: string) => setValues({ ...values, [key]: value })
  const save = async () => {
    setBusy(true)
    try { setValues(await api<Record<string, string>>(`/settings/${TOKEN_SCREEN}`, { method: 'PUT', body: { values } })); app.notify('Token settings saved.') } catch (failure) { app.notify(failure instanceof ApiError ? failure.message : 'Could not save.', 'bad') } finally { setBusy(false) }
  }
  return (
    <section className="bio-card">
      <div className="log-section"><span>Token Settings</span></div>
      <div className="form-grid">
        <label className="field"><span>User Name</span><input className="input" value={values.user ?? ''} onChange={(event) => set('user', event.target.value)} /></label>
        <label className="field"><span>Password</span>
          <PasswordInput value={values.password ?? ''} autoComplete="off" onChange={(event) => set('password', event.target.value)} />
        </label>
        <label className="field"><span>Company Token</span><input className="input" value={values.token ?? ''} onChange={(event) => set('token', event.target.value)} /></label>
        <label className="field"><span>Client API</span><input className="input" value={values.api ?? ''} placeholder="https://" onChange={(event) => set('api', event.target.value)} /></label>
      </div>
      <div className="filter-actions" style={{ paddingLeft: 0 }}><Button disabled={busy} onClick={() => void save()}>{busy ? 'Saving…' : 'Save'}</Button></div>
    </section>
  )
}

type Result = { days_saved: number; kept_manual_days: number; unknown_codes: string[]; unknown_code_count: number; employees: number; from: string | null; to: string | null }

/** Organization > Biometric Device Settings: the key a device uses to send punches, and an upload for a device's log file. */
export function BiometricPage() {
  const app = useApp()
  const [key, setKey] = useState('')  // only right after Create / Replace: the server keeps a hash and cannot show the key again
  const [state, setState] = useState<{ exists: boolean; hint: string } | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<Result | null>(null)
  const [error, setError] = useState('')
  const origin = window.location.origin.replace(':5173', ':8000').replace(':5174', ':8001')

  useEffect(() => { api<{ exists: boolean; hint: string }>('/attendance/device-key').then(setState).catch((failure) => setError(failure instanceof ApiError ? failure.message : 'Could not load the key.')) }, [])

  const rotate = async () => {
    if (state?.exists && !await app.confirm({ title: 'Replace device key', message: 'Devices using the current key stop working until they are given the new one. Replace it?', confirmLabel: 'Replace' })) return
    try {
      const made = await api<{ key: string; hint: string }>('/attendance/device-key/rotate', { method: 'POST', body: {} })
      setKey(made.key)
      setState({ exists: true, hint: made.hint })
      app.notify('New device key created. Copy it now: it is not shown again.')
    } catch (failure) { app.notify(failure instanceof ApiError ? failure.message : 'Could not replace the key.', 'bad') }
  }
  const upload = async () => {
    if (!file) { setError('Choose the device log file first.'); return }
    setBusy(true)
    setError('')
    setResult(null)
    try {
      const done = await uploadFile<Result>('/attendance/device-punches/upload', file)
      setResult(done)
      app.notify(`${done.days_saved} attendance day(s) saved.`)
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not read the file.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel title="Biometric Device Settings">
      <TokenSettings />
      <section className="bio-card"><CatalogTable key="devices" def={biometricDeviceCatalog} /></section>
      <section className="bio-card">
        <h4>Device key</h4>
        <p className="muted">A device (or the program that reads it) sends punches to the address below with this key in an <code>X-Device-Key</code> header. Match each employee&apos;s Punch Code to the number the device stores.</p>
        <div className="bio-key">
          <code aria-label="Device key">{key || (state?.exists ? `${'•'.repeat(20)}${state.hint}` : 'No key yet')}</code>
          {key ? <Button variant="ghost" onClick={() => { void navigator.clipboard?.writeText(key).then(() => app.notify('Key copied.')) }}>Copy</Button> : null}
          <Button variant="ghost" onClick={() => void rotate()}>{state?.exists ? 'Replace' : 'Create key'}</Button>
        </div>
        <p className="muted">{key ? 'Copy the key now and put it in the device or its program. It is shown only this once; only its last four characters are kept for reference.' : state?.exists ? 'The key was shown when it was created and cannot be shown again. If it is lost, replace it and give the devices the new one.' : 'Create a key to let a device send its punches.'}</p>
        <p className="muted">POST <code>{origin}/api/v1/attendance/device-punches</code> with <code>{'{ "punches": [ { "punch_code": "123", "timestamp": "2026-03-02 09:01:12" } ] }'}</code></p>
      </section>
      <section className="bio-card">
        <h4>Upload a device log</h4>
        <p className="muted">Export the attendance log from the device (a .txt, .dat or .csv with a punch code and a date and time on each line, or an Excel file with those two columns). The first punch of a day becomes the sign-in and the last the sign-out. Days that were corrected by hand are not changed.</p>
        <label className="field"><span>Log file</span><input className="input" type="file" accept=".txt,.dat,.csv,.xlsx" onChange={(event) => { setFile(event.target.files?.[0] ?? null); setResult(null) }} /></label>
        {error ? <p className="form-error" role="alert">{error}</p> : null}
        <div className="filter-actions" style={{ paddingLeft: 0 }}><Button disabled={busy} onClick={() => void upload()}>{busy ? 'Reading…' : 'Upload'}</Button></div>
        {result ? (
          <ul className="kv" role="status">
            <li><b>Attendance days saved:</b> {result.days_saved} ({result.employees} employees{result.from ? `, ${result.from} to ${result.to}` : ''})</li>
            <li><b>Days left as corrected by hand:</b> {result.kept_manual_days}</li>
            <li><b>Punch codes with no employee:</b> {result.unknown_code_count}{result.unknown_codes.length ? ` (${result.unknown_codes.slice(0, 10).join(', ')}${result.unknown_code_count > 10 ? ', …' : ''})` : ''}</li>
          </ul>
        ) : null}
      </section>
    </Panel>
  )
}
