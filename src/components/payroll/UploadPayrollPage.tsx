import { useState } from 'react'
import { ApiError, downloadFile, uploadFile } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Panel } from '../ui/Panel'

type Result = { kind: string; summary: Record<string, number | string | string[]> }

/** Payroll > Upload Payroll: load payslips (or salaries and salary changes) from a workbook when payroll was run elsewhere. */
export function UploadPayrollPage() {
  const app = useApp()
  const [file, setFile] = useState<File | null>(null)
  const [pending, setPending] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<Result | null>(null)

  const upload = async () => {
    if (!file) { setError('Choose the payroll workbook first.'); return }
    setBusy(true)
    setError('')
    setResult(null)
    try {
      const done = await uploadFile<Result>(`/payroll/upload?pending=${pending}`, file)
      setResult(done)
      app.notify(`${done.kind} uploaded.`)
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : 'Could not upload the file.')
    } finally {
      setBusy(false)
    }
  }
  const counts = Object.entries(result?.summary ?? {}).filter(([, value]) => typeof value === 'number' || typeof value === 'string')
  const problems = (result?.summary.problems as string[] | undefined) ?? []

  return (
    <Panel title="Upload Payroll" padded>
      <p className="muted">Use this when payroll was run outside the system. Upload a <b>Payroll Summary</b> (one payslip per employee and month), a <b>Payroll Summary (final disbursement)</b> (marks payslips as paid and loads bank details and the processing entity), a <b>Salary Sheet</b> (salaries, bank details and attendance days) or a <b>Salary Change</b> report. Employees are matched by employee code; payslips made by a payroll run here are never replaced.</p>
      <div className="filter-actions" style={{ paddingLeft: 0 }}>
        <Button variant="ghost" onClick={() => void downloadFile('/payroll/upload/template', 'PayrollUploadTemplate.xlsx').catch((failure) => app.notify(failure instanceof ApiError ? failure.message : 'Could not download.', 'bad'))}>Download Sample Template</Button>
      </div>
      <label className="field"><span>Payroll workbook (.xlsx)</span><input className="input" type="file" accept=".xlsx" onChange={(event) => { setFile(event.target.files?.[0] ?? null); setResult(null); setError('') }} /></label>
      <label className="check-row"><input type="checkbox" checked={pending} onChange={(event) => setPending(event.target.checked)} /> Load payslips as pending, so they go through Payslip Approvals (otherwise they load as approved and paid)</label>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="filter-actions" style={{ paddingLeft: 0 }}><Button onClick={() => void upload()} disabled={busy}>{busy ? 'Uploading…' : 'Upload'}</Button></div>
      {result ? (
        <div role="status">
          <h4>{result.kind}</h4>
          <ul className="kv">{counts.filter(([key]) => key !== 'problems').map(([key, value]) => <li key={key}><b>{key}:</b> {String(value)}</li>)}</ul>
          {problems.length ? <ul className="upload-report">{problems.map((line) => <li key={line}>{line}</li>)}</ul> : null}
        </div>
      ) : null}
    </Panel>
  )
}
