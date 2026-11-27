import { useEffect, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { Logo } from '../layout/Logo'
import { useApp } from '../../state/AppProvider'
import { PasswordInput } from '../ui/PasswordInput'
import { TwoFactorCodeStep, TwoFactorSetup } from '../ui/TwoFactor'

type Mode = 'sign' | 'forgot'

export function SignInPage() {
  const { login, completeLogin } = useApp()
  const [step, setStep] = useState<{ kind: 'code' | 'setup'; token: string; remember: boolean } | null>(null)
  const [mode, setMode] = useState<Mode>('sign')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    document.title = 'Sign In · InovioHCM'
  }, [])

  return (
    <div className="auth-screen">
      <form
        className="auth-card"
        onSubmit={async (event) => {
          event.preventDefault()
          if (step) return  // the second step has its own buttons
          const data = new FormData(event.currentTarget)
          const value = (name: string) => String(data.get(name) ?? '')
          setError('')
          if (mode === 'forgot') {
            if (!value('email').includes('@')) {
              setError('Enter a valid email.')
              return
            }
            setBusy(true)
            try {
              const result = await api<{ detail: string }>('/auth/forgot-password', { method: 'POST', body: { email: value('email').trim(), origin: window.location.origin } })
              setNotice(result.detail)
              setMode('sign')
            } catch (failure) {
              setError(failure instanceof ApiError ? failure.message : 'The reset link could not be sent.')
            } finally {
              setBusy(false)
            }
            return
          }
          setBusy(true)
          const remember = data.get('remember') === 'on'
          const message = await login(value('email'), value('password'), remember)
          setBusy(false)
          if (message && typeof message === 'object') setStep({ kind: message.mfa, token: message.token, remember })
          else if (message) setError(message)
        }}
      >
        <h1>{step ? (step.kind === 'setup' ? 'Set Up Two-Factor Sign-in' : 'Two-Factor Verification') : mode === 'sign' ? 'Sign In' : 'Forgot Your Password?'}</h1>
        {notice ? <p className="auth-note">{notice}</p> : null}
        {error ? <p className="auth-error">{error}</p> : null}

        {step ? (
          <>
            {step.kind === 'setup' ? <p className="auth-note">Your role must use two-factor sign-in. Set it up once; you will need the app each time you sign in.</p> : null}
            {step.kind === 'setup'
              ? <TwoFactorSetup mfaToken={step.token} remember={step.remember} onDone={async (token) => { const message = token ? await completeLogin(token, step.remember) : 'Sign in again.'; if (message) { setStep(null); setError(message) } }} />
              : <TwoFactorCodeStep mfaToken={step.token} remember={step.remember} onOpened={async (token) => { const message = await completeLogin(token, step.remember); if (message) { setStep(null); setError(message) } }} onBack={() => { setStep(null); setError('') }} />}
          </>
        ) : null}
        {step ? null : <label>Email<input className="input" name="email" type="email" autoComplete="username" required /></label>}
        {mode === 'sign' && !step ? (
          <label>Password<PasswordInput name="password" placeholder="e.g. ******" autoComplete="current-password" required /></label>
        ) : null}
        {mode === 'sign' && !step ? (
          <div className="auth-row">
            <label><input type="checkbox" name="remember" /> Remember me next time</label>
            <select name="language" defaultValue="English" aria-label="Language">
              <option>English</option>
              <option>اردو</option>
              <option>عربي</option>
            </select>
          </div>
        ) : null}

        {step ? null : <button className="btn" type="submit" disabled={busy}>{mode === 'sign' ? (busy ? 'LOGGING IN…' : 'LOG IN') : busy ? 'SENDING…' : 'Send Reset Link'}</button>}

        {step ? null : mode === 'sign' ? (
          <div className="auth-links">
            <button type="button" onClick={() => { setMode('forgot'); setError(''); setNotice('') }}>Forgot Your Password?</button>
            <button type="button">Log in with QR Code?</button>
          </div>
        ) : (
          <div className="auth-links">
            <button type="button" onClick={() => { setMode('sign'); setError(''); setNotice('') }}>Back to Sign-in</button>
          </div>
        )}
        <Logo />
      </form>
    </div>
  )
}
