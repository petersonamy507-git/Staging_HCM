import { useEffect, useRef, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Loading } from '../ui/Loading'

const SCREEN = 'org-company'
const MAX_LOGO_CHARS = 250_000
const FIELDS: [string, string, 'text' | 'number' | 'date'][] = [
  ['companyName', 'Company Name', 'text'], ['accountManager', 'Account Manager Name', 'text'], ['accountManagerNumber', 'Account Manager Number', 'text'], ['employeeLimit', 'Employee Limit', 'number'],
  ['companyUrl', 'Company URL', 'text'], ['establishmentDate', 'Establishment Date', 'date'], ['expiryDate', 'Expiry Date', 'date'],
]

/** Organization Settings > Company Settings: the company's basic information and its logo. */
export function CompanySettingsPage() {
  const app = useApp()
  const [values, setValues] = useState<Record<string, string> | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const file = useRef<HTMLInputElement>(null)

  useEffect(() => {
    api<Record<string, string>>(`/settings/${SCREEN}`).then((saved) => setValues({ companyUrl: window.location.origin, ...saved })).catch((failure) => { setValues({ companyUrl: window.location.origin }); setError(failure instanceof ApiError ? failure.message : 'Could not load the settings.') })
  }, [])

  const save = async (next: Record<string, string>) => {
    setBusy(true)
    setError('')
    try {
      setValues(await api<Record<string, string>>(`/settings/${SCREEN}`, { method: 'PUT', body: { values: next } }))
      app.notify('Company settings saved.')
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not save.')
    } finally {
      setBusy(false)
    }
  }

  const choose = (chosen: File | undefined) => {
    if (!chosen) return
    if (!chosen.type.startsWith('image/')) { setError('Choose a picture (PNG or JPEG).'); return }
    const reader = new FileReader()
    reader.onload = () => {
      const url = String(reader.result)
      if (url.length > MAX_LOGO_CHARS) { setError('The logo must be under about 180 KB.'); return }
      void save({ logo: url })
    }
    reader.readAsDataURL(chosen)
  }

  if (!values) return <Loading />
  return (
    <div className="company-settings">
      <div className="log-section"><span>Company Basic Information</span></div>
      <div className="form-grid company-grid">
        {FIELDS.map(([key, label, type]) => (
          <label className="field" key={key}><span>{label}</span>
            <input className="input company-input" type={type} value={values[key] ?? ''} onChange={(event) => setValues({ ...values, [key]: event.target.value })} />
          </label>
        ))}
      </div>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="filter-actions"><Button disabled={busy} onClick={() => void save(Object.fromEntries(FIELDS.map(([key]) => [key, values[key] ?? ''])))}>{busy ? 'Saving…' : 'Save'}</Button></div>
      <div className="log-section"><span>Company Logo</span></div>
      <div className="company-logo">
        <span className="muted">Logo</span>
        <div className="logo-box">{values.logo ? <img src={values.logo} alt="Company logo" /> : <span className="muted">No logo</span>}</div>
        <div className="filter-actions" style={{ paddingLeft: 0 }}>
          <Button variant="ghost" onClick={() => file.current?.click()}>{values.logo ? 'Change Logo' : 'Upload Logo'}</Button>
          {values.logo ? <Button variant="ghost" onClick={() => void save({ logo: '' })}>Remove</Button> : null}
          <input ref={file} type="file" hidden accept="image/*" onChange={(event) => { choose(event.target.files?.[0]); event.target.value = '' }} />
        </div>
      </div>
    </div>
  )
}
