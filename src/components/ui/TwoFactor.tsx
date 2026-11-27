import { useEffect, useState } from 'react'
import { api, ApiError } from '../../lib/api'
import { PasswordInput } from './PasswordInput'

/** Two-factor sign-in with an authenticator app: scan the QR code, confirm one code, keep the recovery codes. Used at sign-in (a role that must use it) and from the user menu. */

type Setup = { secret: string; otpauth_uri: string; qr_svg: string }
type Enabled = { recovery_codes: string[]; access_token?: string }

const failure = (error: unknown, fallback: string) => (error instanceof ApiError ? error.message : fallback)
const started = new Map<string, Promise<Setup>>()  // the set-up request of each sign-in step (see TwoFactorSetup)

const digitsOnly = (value: string) => value.replace(/[^0-9]/g, '').slice(0, 6)

/** `mfaToken` is set during sign-in (no session yet); empty when the person is signed in and turns it on from the menu. */
export function TwoFactorSetup({ mfaToken = '', remember = false, onDone }: { mfaToken?: string; remember?: boolean; onDone: (accessToken?: string) => void }) {
  const [setup, setSetup] = useState<Setup | null>(null)
  const [codes, setCodes] = useState<Enabled | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [code, setCode] = useState('')

  useEffect(() => {
    let stale = false
    // One request per sign-in step, however many times React runs this effect: two requests could leave the QR code on screen and the server on different keys.
    let asked = started.get(mfaToken)
    if (!asked) { asked = api<Setup>('/auth/2fa/setup', { method: 'POST', body: { mfa_token: mfaToken } }); started.set(mfaToken, asked) }
    asked
      .then((result) => { if (!stale) setSetup(result) })
      .catch((problem) => { if (!stale) setError(failure(problem, 'Could not start the set-up.')) })
    return () => { stale = true }
  }, [mfaToken])

  const confirm = async () => {
    setBusy(true)
    setError('')
    try {
      setCodes(await api<Enabled>('/auth/2fa/enable', { method: 'POST', body: { mfa_token: mfaToken, code, remember } }))
    } catch (problem) {
      setError(failure(problem, 'Could not confirm the code.'))
    } finally {
      setBusy(false)
    }
  }

  if (codes) {
    return (
      <div className="tf-box">
        <p className="auth-note"><b>Two-factor sign-in is on.</b> Keep these recovery codes somewhere safe. Each one works once if you lose your phone. They are shown only now.</p>
        <ul className="tf-codes">{codes.recovery_codes.map((item) => <li key={item}>{item}</li>)}</ul>
        <button type="button" className="btn" onClick={() => onDone(codes.access_token)}>I have saved them</button>
      </div>
    )
  }
  return (
    <div className="tf-box">
      <p className="auth-note"><b>1.</b> Open Google Authenticator, Microsoft Authenticator or any authenticator app and scan this QR code.</p>
      {setup ? <img className="tf-qr" alt="QR code for the authenticator app" src={`data:image/svg+xml;base64,${btoa(setup.qr_svg)}`} /> : <p className="auth-note">{error || 'Loading…'}</p>}
      {setup ? <p className="auth-note">Cannot scan? Type this key into the app: <code className="tf-key">{setup.secret}</code></p> : null}
      <p className="auth-note"><b>2.</b> Enter the 6-digit code the app shows.</p>
      <input className="input tf-code" inputMode="numeric" autoComplete="one-time-code" placeholder="000000" value={code} maxLength={6} onChange={(event) => setCode(digitsOnly(event.target.value))} />
      {setup && error ? <p className="auth-error">{error}</p> : null}
      <button type="button" className="btn" disabled={busy || code.length !== 6 || !setup} onClick={() => void confirm()}>{busy ? 'CHECKING…' : 'TURN ON'}</button>
    </div>
  )
}

/** The second step of a sign-in: the code from the app, or a recovery code. */
export function TwoFactorCodeStep({ mfaToken, remember, onOpened, onBack }: { mfaToken: string; remember: boolean; onOpened: (accessToken: string) => void; onBack: () => void }) {
  const [code, setCode] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [recovery, setRecovery] = useState(false)

  const submit = async () => {
    setBusy(true)
    setError('')
    try {
      const result = await api<{ access_token: string }>('/auth/2fa/verify', { method: 'POST', body: { mfa_token: mfaToken, code, remember } })
      onOpened(result.access_token)
    } catch (problem) {
      setError(failure(problem, 'Could not check the code.'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="tf-box">
      <p className="auth-note">{recovery ? 'Enter one of your recovery codes.' : 'Enter the 6-digit code from your authenticator app.'}</p>
      <input
        className="input tf-code" autoFocus inputMode={recovery ? 'text' : 'numeric'} autoComplete="one-time-code" placeholder={recovery ? 'XXXX-XXXX' : '000000'} value={code} maxLength={recovery ? 9 : 6}
        onChange={(event) => setCode(recovery ? event.target.value.toUpperCase() : digitsOnly(event.target.value))}
        onKeyDown={(event) => { if (event.key === 'Enter' && code.length >= 6 && !busy) { event.preventDefault(); void submit() } }}
      />
      {error ? <p className="auth-error">{error}</p> : null}
      <button type="button" className="btn" disabled={busy || code.length < 6} onClick={() => void submit()}>{busy ? 'CHECKING…' : 'VERIFY'}</button>
      <div className="auth-links">
        <button type="button" onClick={() => { setRecovery(!recovery); setCode(''); setError('') }}>{recovery ? 'Use the app code' : 'Use a recovery code'}</button>
        <button type="button" onClick={onBack}>Back to Sign-in</button>
      </div>
    </div>
  )
}

/** The user menu's Two-Factor Authentication window: the state, turn on (scan the QR code) and turn off. */
export function TwoFactorPanel({ onClose, notify }: { onClose: () => void; notify: (message: string, kind?: 'ok' | 'bad') => void }) {
  const [state, setState] = useState<{ on: boolean; required: boolean } | null>(null)
  const [mode, setMode] = useState<'view' | 'setup' | 'off'>('view')
  const [error, setError] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)

  const load = () => api<{ two_factor: boolean; two_factor_required: boolean }>('/auth/me').then((me) => setState({ on: me.two_factor, required: me.two_factor_required })).catch(() => setError('Could not load the state.'))
  useEffect(() => { void load() }, [])

  const turnOff = async () => {
    setBusy(true)
    setError('')
    try {
      await api('/auth/2fa/disable', { method: 'POST', body: { password, code } })
      notify('Two-factor sign-in is off.')
      setPassword('')
      setCode('')
      setMode('view')
      await load()
    } catch (problem) {
      setError(failure(problem, 'Could not turn it off.'))
    } finally {
      setBusy(false)
    }
  }

  if (!state) return <p className="auth-note">{error || 'Loading…'}</p>
  if (mode === 'setup') return <TwoFactorSetup onDone={() => { setMode('view'); void load(); notify('Two-factor sign-in is on.') }} />
  return (
    <div className="tf-box">
      <p className="auth-note">Status: <b>{state.on ? 'ON' : 'OFF'}</b>{state.required ? ' (required for your role)' : ''}</p>
      {mode === 'off' ? (
        <>
          <PasswordInput placeholder="Your password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" />
          <input className="input tf-code" inputMode="numeric" placeholder="Code from the app or a recovery code" value={code} onChange={(event) => setCode(event.target.value)} />
          {error ? <p className="auth-error">{error}</p> : null}
          <button type="button" className="btn" disabled={busy || !password || code.length < 6} onClick={() => void turnOff()}>{busy ? 'CHECKING…' : 'TURN OFF'}</button>
        </>
      ) : (
        <>
          {error ? <p className="auth-error">{error}</p> : null}
          {state.on ? (state.required ? null : <button type="button" className="btn" onClick={() => { setMode('off'); setError('') }}>TURN OFF</button>) : <button type="button" className="btn" onClick={() => setMode('setup')}>TURN ON WITH A QR CODE</button>}
          <button type="button" className="btn ghost" onClick={onClose}>Close</button>
        </>
      )}
    </div>
  )
}
