import { useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { Logo } from '../layout/Logo'
import { PasswordInput } from '../ui/PasswordInput'

/** Opened from a password setup link (/setup-password?token=...). Works without being signed in. */
export function SetupPasswordPage() {
  const token = new URLSearchParams(window.location.search).get('token') ?? ''
  const [error, setError] = useState('')
  const [done, setDone] = useState(false)
  const [busy, setBusy] = useState(false)

  return (
    <div className="auth-screen">
      <form
        className="auth-card"
        onSubmit={async (event) => {
          event.preventDefault()
          const data = new FormData(event.currentTarget)
          const password = String(data.get('password') ?? '')
          if (password.length < 8) return setError('Use at least 8 characters.')
          if (password !== String(data.get('confirm') ?? '')) return setError('The two passwords do not match.')
          setBusy(true)
          setError('')
          try {
            await api('/auth/setup-password', { method: 'POST', body: { token, new_password: password } })
            setDone(true)
          } catch (failure) {
            setError(failure instanceof ApiError ? failure.message : 'Could not set the password.')
          } finally {
            setBusy(false)
          }
        }}
      >
        <h1>Set Your Password</h1>
        {done ? (
          <>
            <p className="auth-note">Password set. You can sign in now.</p>
            <a className="btn" href="/">GO TO SIGN IN</a>
          </>
        ) : !token ? (
          <p className="auth-error">This link is incomplete. Ask HR for a new one.</p>
        ) : (
          <>
            {error ? <p className="auth-error" role="alert">{error}</p> : null}
            <label>New password<PasswordInput name="password" autoComplete="new-password" required /></label>
            <label>Confirm password<PasswordInput name="confirm" autoComplete="new-password" required /></label>
            <button className="btn" type="submit" disabled={busy}>{busy ? 'SAVING…' : 'SET PASSWORD'}</button>
          </>
        )}
        <Logo />
      </form>
    </div>
  )
}
