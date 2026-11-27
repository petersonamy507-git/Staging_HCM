import { useCallback, useEffect, useMemo, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { MONTHS, type Details } from '../../lib/attendance'
import { displayDate } from '../../lib/dates'
import { listRequests, type RequestRow } from '../../lib/requests'
import { useApp } from '../../state/AppProvider'
import { DetailsCell, EmployeeCell, OrgFilters, orgQuery, Pager, type Extra, type Values } from '../attendance/Shared'
import { PayslipTable, PayslipView, usePayslips, type Payslip } from '../payroll/PayrollRuns'
import { MenuButton, RecordMenu } from '../lists/RecordMenu'
import { Button } from '../ui/Button'
import { FilterToggle, KeyValue, SelectedCount } from '../ui/Feedback'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'
import { Loading } from '../ui/Loading'

const fail = (failure: unknown, fallback: string) => (failure instanceof ApiError ? failure.message : fallback)
const money = (value: string | number) => Number(value || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const now = new Date()
const YEARS = Array.from({ length: 5 }, (_, at) => String(now.getFullYear() - 2 + at))

type FnfRow = { exit_id: number; employee_id: number; code: string; name: string; details: Details; exit_type: string; leaving_date: string; total: string; note: string; breakup: Record<string, string | null> }

/** "+ Run F.Settlement": preview the exited employees ready for settlement, then save the chosen ones. */
function RunSettlement({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const app = useApp()
  const [filters, setFilters] = useState<Values | null>(null)
  const [rows, setRows] = useState<FnfRow[] | null>(null)
  const [checked, setChecked] = useState<Record<number, boolean>>({})
  const [open, setOpen] = useState<Record<number, boolean>>({})
  const [busy, setBusy] = useState(false)
  const extras = useMemo<Extra[]>(() => [{ key: 'period', label: 'Payslip Period', type: 'select', options: ['Monthly Payslip'], initial: 'Monthly Payslip' }], [])
  const preview = async (values: Values) => {
    setBusy(true)
    setFilters(values)
    try {
      const list = await api<FnfRow[]>(`/separation/final-settlement/preview?${orgQuery(values)}`, { method: 'POST' })
      setRows(list)
      setChecked(Object.fromEntries(list.filter((row) => !row.note).map((row) => [row.exit_id, true])))
    } catch (failure) {
      app.notify(fail(failure, 'Could not preview the settlement.'), 'bad')
    } finally {
      setBusy(false)
    }
  }
  const save = async () => {
    const ids = Object.entries(checked).filter(([, on]) => on).map(([id]) => Number(id))
    if (!ids.length || !filters) { app.notify('Tick the employees to settle.', 'warn'); return }
    setBusy(true)
    try {
      const result = await api<{ settlements: number; skipped: string[] }>(`/separation/final-settlement/save?${orgQuery(filters)}`, { method: 'POST', body: { exit_ids: ids } })
      app.notify(`${result.settlements} final settlement(s) saved${result.skipped.length ? `, ${result.skipped.length} skipped (${result.skipped[0]})` : ''}.`, result.settlements ? 'ok' : 'bad')
      if (result.settlements) {
        void app.reloadEmployees()
        onDone()
      }
    } catch (failure) {
      app.notify(fail(failure, 'Could not save the settlement.'), 'bad')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Panel title="Final Settlement" extra={<button type="button" className="link-btn" onClick={onClose}>&laquo;Back</button>}>
      <OrgFilters extras={extras} onApply={(values) => void preview(values)}>
        <Button disabled={busy || !rows?.length} onClick={() => void save()}>Save</Button>
      </OrgFilters>
      <div className="log-section"><span>Employees FNF</span></div>
      <div className="table-wrap">
        <table className="wide">
          <thead><tr><th /><th>S#</th><th>Employee Name</th><th>Employee Details</th><th>Exit Details</th><th>Total Salary</th></tr></thead>
          <tbody>
            {(rows ?? []).map((row, index) => (
              <tr key={row.exit_id}>
                <td><input type="checkbox" aria-label="Select row" disabled={Boolean(row.note)} checked={Boolean(checked[row.exit_id])} onChange={(event) => setChecked({ ...checked, [row.exit_id]: event.target.checked })} /></td>
                <td>{index + 1}</td>
                <td><button type="button" className="log-name" onClick={() => setOpen({ ...open, [row.exit_id]: !open[row.exit_id] })}>{open[row.exit_id] ? '−' : '+'} ({row.code}) {row.name}</button>
                  {open[row.exit_id] && !row.note ? <KeyValue rows={[['Pro-rata days', String(row.breakup.proRata ?? '--')], ['Gross', money(row.breakup.gross ?? 0)], ['Additions', money(row.breakup.additions ?? 0)], ['Deductions', money(row.breakup.deductions ?? 0)], ['Income Tax', money(row.breakup.tax ?? 0)]]} /> : null}
                </td>
                <td><DetailsCell details={row.details} /></td>
                <td><KeyValue rows={[['Exit Type', row.exit_type], ['Leaving Date', displayDate(row.leaving_date)]]} /></td>
                <td>{row.note ? <span className="bad">0 · {row.note}</span> : money(row.total)}</td>
              </tr>
            ))}
            {rows?.length ? null : <tr><td colSpan={6} className="empty">{busy ? <Loading /> : rows ? 'No employees are ready for final settlement.' : 'Select Criteria and Press Preview Button'}</td></tr>}
          </tbody>
        </table>
      </div>
    </Panel>
  )
}

const settlementExtras = (): Extra[] => [
  { key: 'month', label: 'Disburse Month', type: 'select', options: MONTHS, all: '--ALL--' },
  { key: 'year', label: 'Disburse Year', type: 'select', options: YEARS, all: '--ALL--' },
  { key: 'status', label: 'Action', type: 'select', options: ['Pending', 'Approved', 'Rejected'], all: '--ALL--' },
  { key: 'disburse', label: 'Disburse', type: 'select', options: ['Yes', 'No'], all: '--ALL--' },
]

/** Final Settlement: FnF payslips, Run F.Settlement, disburse. Approval (or Auto Approved on save) inactivates when the exit says so. */
export function FinalSettlementPage() {
  const app = useApp()
  const data = usePayslips('FnF')
  const [open, setOpen] = useState(true)
  const [running, setRunning] = useState(false)
  const [checked, setChecked] = useState<Record<number, boolean>>({})
  const [view, setView] = useState<Payslip | null>(null)
  const extras = useMemo(settlementExtras, [])
  const ids = Object.entries(checked).filter(([, on]) => on).map(([id]) => Number(id))
  const disburse = async (list: number[]) => {
    try {
      const result = await api<{ changed: number }>('/payroll/payslips/disburse', { method: 'POST', body: { ids: list } })
      app.notify(result.changed ? `${result.changed} settlement(s) disbursed. Employees are now Inactive where their exit asks for it.` : 'Only approved settlements that are not on hold can be disbursed.', result.changed ? 'ok' : 'warn')
      setChecked({})
      data.reload()
      if (result.changed) void app.reloadEmployees()
    } catch (failure) { app.notify(fail(failure, 'Could not disburse.'), 'bad') }
  }
  const remove = async (slip: Payslip) => {
    app.patch({ rowMenu: null })
    if (!await app.confirm({ title: 'Delete settlement', message: `Delete the final settlement of ${slip.name}? The exit can then be settled again.`, confirmLabel: 'Delete' })) return
    try { await api(`/payroll/payslips/${slip.id}`, { method: 'DELETE' }); app.notify('Settlement deleted.'); data.reload() } catch (failure) { app.notify(fail(failure, 'Could not delete.'), 'bad') }
  }
  if (running) return <RunSettlement onClose={() => setRunning(false)} onDone={() => { setRunning(false); data.reload() }} />
  return (
    <Panel title="Final Settlement" extra={<FilterToggle onClick={() => setOpen(!open)} />}>
      {open ? <OrgFilters extras={extras} onApply={data.apply} /> : null}
      <div className="table-tools">
        <label className="show-rec">Show<select className="input mini" value={data.size} onChange={(event) => data.setSize(Number(event.target.value))}>{[10, 25, 50, 100].map((option) => <option key={option}>{option}</option>)}</select>Records</label>
        <SelectedCount count={ids.length} />
        <div className="toolbar-btns">
          <Button variant="ghost" disabled={!ids.length} onClick={() => void disburse(ids)}>Disburse</Button>
          <Button onClick={() => setRunning(true)}>+ Run F.Settlement</Button>
        </div>
      </div>
      <PayslipTable data={data} checked={checked} setChecked={setChecked} labels={{ dates: 'Settlement Date', details: 'Settlement Details', salary: 'Total Salary' }} actions={(slip) => (
        <RecordMenu token={`fnf:${slip.id}`}>
          <MenuButton onClick={() => { app.patch({ rowMenu: null }); setView(slip) }}>View Settlement</MenuButton>
          {slip.status === 'Approved' && !slip.disbursed ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); void disburse([slip.id]) }}>Disburse</MenuButton> : null}
          {slip.status !== 'Approved' ? <MenuButton onClick={() => void remove(slip)}>Delete</MenuButton> : null}
        </RecordMenu>
      )} />
      {view ? <PayslipView slip={view} onClose={() => setView(null)} /> : null}
    </Panel>
  )
}

type Template = { id: number; cells: (string | string[])[]; status: string }

/** Exit Interview: pending interviews raised by exits; Conduct Interview records the template answers and an evaluation. */
export function ExitInterviewPage() {
  const app = useApp()
  const [rows, setRows] = useState<RequestRow[] | null>(null)
  const [templates, setTemplates] = useState<Template[]>([])
  const [filters, setFilters] = useState<Values | null>(null)
  const [conduct, setConduct] = useState<RequestRow | null>(null)
  const [page, setPage] = useState(1)
  const [open, setOpen] = useState(true)
  const size = 10
  const reload = useCallback(() => {
    listRequests('exit-interview').then(setRows).catch((failure) => { setRows([]); app.notify(fail(failure, 'Could not load the exit interviews.'), 'bad') })
    api<{ items: Template[] }>('/records/catalog-exit-interview-template?size=200').then((result) => setTemplates(result.items)).catch(() => setTemplates([]))
  }, [app.notify])
  useEffect(() => { reload() }, [reload])
  const extras = useMemo<Extra[]>(() => [
    { key: 'code', label: 'Employee Code', type: 'text' }, { key: 'name', label: 'Employee Name', type: 'text' },
    { key: 'status', label: 'Status', type: 'select', options: ['Pending', 'Completed'], all: '--ALL--', initial: 'Pending' },
  ], [])
  const shown = (rows ?? []).filter((row) => {
    if (!filters) return row.status === 'Pending'
    const wanted = filters.status
    return (!wanted || wanted === '--ALL--' || row.status === wanted)
      && (!filters.code || (row.data.code ?? '').toLowerCase().includes(filters.code.toLowerCase()))
      && (!filters.name || (row.data.employee ?? '').toLowerCase().includes(filters.name.toLowerCase()))
  })
  const pageRows = shown.slice((page - 1) * size, page * size)
  return (
    <Panel title="Exit Interview" extra={<FilterToggle onClick={() => setOpen(!open)} />}>
      {open ? <OrgFilters extras={extras} onApply={(values) => { setFilters(values); setPage(1) }} /> : null}
      <div className="table-wrap">
        <table className="wide">
          <thead><tr><th>S#</th><th>Employee Name</th><th>Employee Details</th><th>Interview Details</th><th>Exit Details</th><th>Evaluation Details</th><th>Forwarded On</th><th>Action</th></tr></thead>
          <tbody>
            {pageRows.map((row, index) => {
              const d = row.data
              const snap = d.snap ?? {}
              return (
                <tr key={row.id}>
                  <td>{(page - 1) * size + index + 1}</td>
                  <td><EmployeeCell code={d.code ?? '--'} name={d.employee ?? '--'} /></td>
                  <td><DetailsCell details={{ country: snap.country ?? '', province: snap.province ?? '', city: snap.city ?? '', area: snap.area ?? '', vendor: snap.vendor ?? '', station: snap.station ?? '', department: snap.department ?? '', sub: snap.sub ?? '', group: snap.group ?? '' }} /></td>
                  <td><KeyValue rows={[['Status', row.status], ['Template', String(d.template || '--')], ['Date', displayDate(String(d.interviewDate ?? '')) || '--']]} /></td>
                  <td><KeyValue rows={[['Exit Type', d.values?.ExitType ?? '--'], ['Leaving Date', displayDate(d.values?.LeavingDate) || '--']]} /></td>
                  <td><KeyValue rows={[['Evaluation', String(d.evaluation || '--')], ['By', String(d.interviewedBy || '--')]]} /></td>
                  <td>{d.addedOn}</td>
                  <td>
                    <RecordMenu token={`interview:${row.id}`}>
                      <MenuButton onClick={() => { app.patch({ rowMenu: null }); setConduct(row) }}>{row.status === 'Pending' ? 'Conduct Interview' : 'View Interview'}</MenuButton>
                    </RecordMenu>
                  </td>
                </tr>
              )
            })}
            {pageRows.length ? null : <tr><td colSpan={8} className="empty">{rows === null ? <Loading /> : 'No Record Found'}</td></tr>}
          </tbody>
        </table>
      </div>
      <Pager page={page} size={size} total={shown.length} onPage={setPage} />
      {conduct ? <ConductInterview row={conduct} templates={templates} readOnly={conduct.status !== 'Pending'} onClose={() => setConduct(null)} onDone={() => { setConduct(null); reload() }} /> : null}
    </Panel>
  )
}

const EVALUATIONS = ['Excellent', 'Good', 'Satisfactory', 'Poor']

function ConductInterview({ row, templates, readOnly, onClose, onDone }: { row: RequestRow; templates: Template[]; readOnly: boolean; onClose: () => void; onDone: () => void }) {
  const app = useApp()
  const [template, setTemplate] = useState(String(row.data.template ?? ''))
  const saved = (row.data.answers ?? []) as { question: string; answer: string }[]
  const [answers, setAnswers] = useState<Record<string, string>>(Object.fromEntries(saved.map((item) => [item.question, item.answer])))
  const [evaluation, setEvaluation] = useState(String(row.data.evaluation ?? 'Satisfactory'))
  const [remarks, setRemarks] = useState(String(row.data.remarks ?? ''))
  const [busy, setBusy] = useState(false)
  const questions = (() => {
    const found = templates.find((item) => String(item.cells[0]) === template)
    const lines = found?.cells[2]
    return Array.isArray(lines) ? lines : saved.map((item) => item.question)
  })()
  const save = async () => {
    if (!template) { app.notify('Choose the interview template.', 'bad'); return }
    setBusy(true)
    try {
      await api(`/separation/interviews/${row.id}`, { method: 'PUT', body: { template, answers: questions.map((question) => ({ question, answer: answers[question] ?? '' })), evaluation, remarks } })
      app.notify('Exit interview saved.')
      onDone()
    } catch (failure) {
      app.notify(fail(failure, 'Could not save the interview.'), 'bad')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title={`Exit Interview: ${row.data.employee ?? ''}`} wide onClose={onClose}>
      <label className="field"><span>Exit Interview Template<b className="req"> *</b></span>
        <select className="input" disabled={readOnly} value={template} onChange={(event) => setTemplate(event.target.value)}>
          <option value="">Select One</option>
          {templates.map((item) => <option key={item.id}>{String(item.cells[0])}</option>)}
        </select>
      </label>
      {questions.map((question, index) => (
        <label key={question} className="field wide"><span>Question# {index + 1}: {question}</span>
          <textarea className="input" rows={3} readOnly={readOnly} value={answers[question] ?? ''} onChange={(event) => setAnswers({ ...answers, [question]: event.target.value })} />
        </label>
      ))}
      <div className="filters">
        <label className="field"><span>Evaluation</span>
          <select className="input" disabled={readOnly} value={evaluation} onChange={(event) => setEvaluation(event.target.value)}>{EVALUATIONS.map((item) => <option key={item}>{item}</option>)}</select>
        </label>
        <label className="field wide"><span>Remarks</span><textarea className="input" rows={3} readOnly={readOnly} value={remarks} onChange={(event) => setRemarks(event.target.value)} /></label>
      </div>
      {readOnly ? null : <div className="filter-actions"><Button disabled={busy} onClick={() => void save()}>{busy ? 'Saving…' : 'Save'}</Button></div>}
    </Modal>
  )
}
