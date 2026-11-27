import { useEffect, useMemo, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Panel } from '../ui/Panel'
import { LetterSheet, LetterView, type Letter } from './LetterView'

export type Kind = { kind: string; category: string; requestable: boolean; fields: string[] }
type Preview = { subject: string; body: string; missing: string[] }

const isDate = (label: string) => /date|^reply by$|^travel (from|to)$|working day$/i.test(label.trim())
const isLong = (label: string) => /details|incident|reason|purpose|improvement|description/i.test(label)

/** Letters > Issue Letter: pick the employee and the letter, fill in what it needs, check the preview, save it as a draft or issue it. */
export function IssueLetter() {
  const app = useApp()
  const [kinds, setKinds] = useState<Kind[]>([])
  const [query, setQuery] = useState('')
  const [employeeId, setEmployeeId] = useState('')
  const [kind, setKind] = useState('')
  const [fields, setFields] = useState<Record<string, string>>({})
  const [preview, setPreview] = useState<Preview | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [created, setCreated] = useState<Letter | null>(null)

  useEffect(() => { api<Kind[]>('/letters/kinds').then((list) => { setKinds(list); setKind((current) => current || list[0]?.kind || '') }).catch(() => setKinds([])) }, [])
  const chosen = kinds.find((item) => item.kind === kind)
  const matches = useMemo(() => {
    const term = query.trim().toLowerCase()
    return app.employees.filter((employee) => employee.accountStatus === 'Active' && (!term || `${employee.name} ${employee.code}`.toLowerCase().includes(term))).slice(0, 40)
  }, [app.employees, query])
  const person = app.employees.find((employee) => employee.id === employeeId)

  const body = () => ({ employee_id: Number(employeeId), kind, fields: Object.fromEntries((chosen?.fields ?? []).map((label) => [label, fields[label] ?? ''])) })
  const guard = () => {
    if (!employeeId) { setError('Choose the employee first.'); return false }
    if (!kind) { setError('Choose the letter.'); return false }
    setError('')
    return true
  }
  const run = async (action: 'preview' | 'draft' | 'issue') => {
    if (!guard()) return
    setBusy(true)
    try {
      if (action === 'preview') {
        setPreview(await api<Preview>('/letters/preview', { method: 'POST', body: body() }))
      } else {
        const letter = await api<Letter>('/letters', { method: 'POST', body: { ...body(), issue: action === 'issue' } })
        app.notify(action === 'issue' ? `${letter.kind} issued to ${letter.employee_name}.` : `Draft ${letter.ref_no} saved.`)
        setCreated(letter)
        setPreview(null)
        setFields({})
      }
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not complete that.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel title="Issue Letter">
      <div className="letter-grid">
        <div className="letter-form">
          <label className="field"><span>Employee<b className="req"> *</b></span>
            <input className="input" value={query} placeholder="Search by name or code" onChange={(event) => { setQuery(event.target.value); setPreview(null) }} aria-label="Search employee" />
          </label>
          <select className="input" size={6} value={employeeId} aria-label="Employee" onChange={(event) => { setEmployeeId(event.target.value); setPreview(null) }}>
            {matches.map((employee) => <option key={employee.id} value={employee.id}>{employee.name} ({employee.code}){employee.designation && employee.designation !== '--' ? ` · ${employee.designation}` : ''}</option>)}
          </select>
          {person ? <p className="muted">Selected: <b>{person.name}</b> ({person.code})</p> : null}
          <label className="field"><span>Letter<b className="req"> *</b></span>
            <select className="input" value={kind} onChange={(event) => { setKind(event.target.value); setFields({}); setPreview(null) }}>
              {kinds.map((item) => <option key={item.kind} value={item.kind}>{item.kind}</option>)}
            </select>
          </label>
          {(chosen?.fields ?? []).map((label) => (
            <label className="field" key={label}><span>{label}</span>
              {isLong(label)
                ? <textarea className="input" rows={3} value={fields[label] ?? ''} onChange={(event) => { setFields({ ...fields, [label]: event.target.value }); setPreview(null) }} />
                : <input className="input" type={isDate(label) ? 'date' : 'text'} value={fields[label] ?? ''} onChange={(event) => { setFields({ ...fields, [label]: event.target.value }); setPreview(null) }} />}
            </label>
          ))}
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <div className="filter-actions" style={{ paddingLeft: 0 }}>
            <Button variant="ghost" disabled={busy} onClick={() => void run('preview')}>Preview</Button>
            <Button variant="ghost" disabled={busy} onClick={() => void run('draft')}>Save as Draft</Button>
            <Button disabled={busy} onClick={() => void run('issue')}>Issue Letter</Button>
          </div>
        </div>
        <div className="letter-preview">
          {preview ? (
            <>
              {preview.missing.length ? <p className="form-error" role="status">Not filled in yet: {preview.missing.join(', ')}.</p> : null}
              <LetterSheet subject={preview.subject} body={preview.body} />
            </>
          ) : <p className="muted">Press Preview to see the letter with the employee&apos;s details filled in. Nothing is saved until you save a draft or issue it.</p>}
        </div>
      </div>
      {created ? <LetterView letter={created} onClose={() => setCreated(null)} /> : null}
    </Panel>
  )
}
